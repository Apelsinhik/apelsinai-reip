"""Local research datasets, provenance and statistics over committed versions."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Literal
from uuid import UUID

import duckdb
import psycopg
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from . import db
from .csv_ingest import AREA_RANGE, PRICE_RANGE
from .storage import ArtifactStore, DatasetUnavailable, StorageError

router = APIRouter(prefix="/api/v1/research", tags=["Research datasets"])

Disposition = Literal["accepted", "quarantined", "excluded"]
SortField = Literal["source_row", "price", "area", "rooms", "category", "disposition"]
Direction = Literal["asc", "desc"]


class QualityResult(BaseModel):
    input_count: int
    accepted: int
    quarantined: int
    excluded: int
    warning_rows: int
    duplicate_rows: int
    issues: dict[str, int]


class DatasetSummary(BaseModel):
    dataset_id: UUID
    dataset_version_id: UUID
    name: str
    version: int
    status: str
    source_name: str
    dataset_class: str
    created_at: datetime
    committed_at: datetime | None
    quality: QualityResult | None


class DatasetDetails(DatasetSummary):
    source_sha256: str
    columns: list[str]
    mapping: dict[str, str]
    encoding: str | None
    delimiter: str | None


class DatasetList(BaseModel):
    items: list[DatasetSummary]


class RecordIssue(BaseModel):
    code: str
    field: str | None
    severity: Literal["warning", "error"]


class Record(BaseModel):
    source_row: int
    price: float | None
    area: float | None
    rooms: int | None
    category: str | None
    disposition: Disposition
    issues: list[RecordIssue]
    record_kind: str
    source_listing_id: str | None


class RecordPage(BaseModel):
    items: list[Record]
    total: int
    page: int
    page_size: int


class Provenance(BaseModel):
    source_name: str
    source_sha256: str
    source_row: int
    attributes: dict[str, str]


class SourceValues(BaseModel):
    columns: dict[str, str | None]
    extra: list[str]


class RecordDetails(Record):
    description: str | None
    latitude: float | None
    longitude: float | None
    published_at: str | None
    historical: dict[str, str | int | float | None] | None = None
    raw: SourceValues
    provenance: Provenance


class DistributionBucket(BaseModel):
    label: str
    count: int


class Analytics(BaseModel):
    count: int
    mean_price: float | None
    median_price: float | None
    mean_price_per_m2: float | None
    price_distribution: list[DistributionBucket]
    area_distribution: list[DistributionBucket]
    rooms_distribution: list[DistributionBucket]
    population: str


def _problem(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


@contextmanager
def _metadata(request: Request) -> Iterator[db.Connection]:
    url = request.app.state.settings.database_url
    try:
        if url is not None:
            with db.connect(url.get_secret_value()) as conn:
                conn.execute("SET LOCAL statement_timeout = '3s'")
                yield conn
            return
    except psycopg.Error:
        pass
    raise _problem(503, "database_unavailable", "The research database is unavailable.")


def _version(conn: db.Connection, version_id: UUID) -> db.Row:
    row = db.get_dataset_version(conn, version_id)
    if row is None:
        raise _problem(
            404, "version_not_found", "No dataset version has this identifier."
        )
    return row


@contextmanager
def _records(
    request: Request, version_id: UUID
) -> Iterator[tuple[duckdb.DuckDBPyConnection, db.Row]]:
    try:
        with _metadata(request) as conn:
            version = _version(conn, version_id)
            if version["status"] != "committed":
                raise _problem(
                    409,
                    "version_not_committed",
                    "The dataset version has not been committed.",
                )
            with ArtifactStore(request.app.state.settings.data_dir).open_version(
                conn, version_id
            ) as reader:
                yield reader, version
    except DatasetUnavailable:
        raise _problem(
            403,
            "dataset_access_unavailable",
            "No readable dataset is available for this version.",
        ) from None
    except (StorageError, OSError, duckdb.Error):
        raise _problem(
            503,
            "analytical_storage_unavailable",
            "The analytical store could not verify or read the version.",
        ) from None


def _quality(result: dict) -> QualityResult:
    return QualityResult(
        input_count=result["processed"],
        accepted=result["accepted"],
        quarantined=result["quarantined"],
        excluded=result["excluded"],
        warning_rows=result["warnings"],
        duplicate_rows=result["duplicates"],
        issues=result["issue_counts"],
    )


def _summary(row: db.Row) -> DatasetSummary:
    return DatasetSummary(
        dataset_id=row["dataset_id"],
        dataset_version_id=row["id"],
        name=row["name"],
        version=row["version_number"],
        status=row["status"],
        source_name=row["source_name"],
        dataset_class=row["dataset_class"],
        created_at=row["created_at"],
        committed_at=row["committed_at"],
        quality=_quality(row["quality"]) if row["quality"] is not None else None,
    )


@router.get("/datasets")
def datasets(request: Request) -> DatasetList:
    with _metadata(request) as conn:
        return DatasetList(items=[_summary(row) for row in db.list_datasets(conn)])


@router.get("/datasets/{version_id}")
def dataset(request: Request, version_id: UUID) -> DatasetDetails:
    with _metadata(request) as conn:
        row = _version(conn, version_id)
        profile = row["profile"]
        return DatasetDetails(
            **_summary(row).model_dump(),
            source_sha256=row["source_sha256"],
            columns=profile.get("columns", []),
            mapping=profile.get("mapping", {}),
            encoding=profile.get("encoding"),
            delimiter=profile.get("delimiter"),
        )


@router.get("/datasets/{version_id}/quality")
def data_quality(request: Request, version_id: UUID) -> QualityResult:
    with _records(request, version_id) as (_, version):
        if version["quality"] is None:
            raise _problem(
                403,
                "dataset_access_unavailable",
                "No quality result is readable for this version.",
            )
        return _quality(version["quality"])


_RECORD_FIELDS = """
    source_row, price, area, rooms, category, disposition, issues_json, record_kind, source_listing_id
"""


@router.get("/datasets/{version_id}/records")
def records(
    request: Request,
    version_id: UUID,
    page: int = Query(1, ge=1, le=1_000_000),
    page_size: int = Query(25, ge=1, le=100),
    sort: SortField = "source_row",
    direction: Direction = "asc",
    disposition: Disposition | None = None,
) -> RecordPage:
    condition, params = (
        ("", []) if disposition is None else (" WHERE disposition = ?", [disposition])
    )
    with _records(request, version_id) as (reader, _):
        total = reader.execute(
            "SELECT count(*) FROM records" + condition, params
        ).fetchone()[0]
        offset = (page - 1) * page_size
        if offset >= total:
            return RecordPage(items=[], total=total, page=page, page_size=page_size)
        # The identifiers and direction are closed Literal sets. Data is bound separately.
        items = reader.execute(
            f"SELECT {_RECORD_FIELDS} FROM records{condition} "
            f"ORDER BY {sort} {direction} NULLS LAST, source_row ASC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        return RecordPage(
            items=[_record(row) for row in items],
            total=total,
            page=page,
            page_size=page_size,
        )


def _record(row: tuple) -> Record:
    return Record(
        source_row=row[0],
        price=row[1],
        area=row[2],
        rooms=row[3],
        category=row[4],
        disposition=row[5],
        issues=json.loads(row[6]),
        record_kind=row[7],
        source_listing_id=row[8],
    )


@router.get("/datasets/{version_id}/records/{source_row}")
def record(request: Request, version_id: UUID, source_row: int) -> RecordDetails:
    with _records(request, version_id) as (reader, version):
        historical = (
            "historical_json"
            if version["profile"].get("adapter") == "itmo_2021_v1"
            else "NULL"
        )
        row = reader.execute(
            f"SELECT {_RECORD_FIELDS}, description, latitude, longitude, published_at, raw_json, {historical} "
            "FROM records WHERE source_row = ?",
            [source_row],
        ).fetchone()
        if row is None:
            raise _problem(
                404, "record_not_found", "No record has this source row in the version."
            )
        return RecordDetails(
            **_record(row).model_dump(),
            description=row[9],
            latitude=row[10],
            longitude=row[11],
            published_at=row[12],
            raw=json.loads(row[13]),
            historical=json.loads(row[14]) if row[14] is not None else None,
            provenance=Provenance(
                source_name=version["source_name"],
                source_sha256=version["source_sha256"],
                source_row=source_row,
                attributes=version["profile"].get("mapping", {}),
            ),
        )


_PRICE_BUCKETS = (3_000_000, 6_000_000, 10_000_000, 20_000_000)
_PRICE_LABELS = ("< 3 млн", "3–<6 млн", "6–<10 млн", "10–<20 млн", "≥ 20 млн")
_AREA_BUCKETS = (30, 50, 75, 100)
_AREA_LABELS = ("< 30", "30–<50", "50–<75", "75–<100", "≥ 100")
_POPULATION = (
    "Записи со статусом «Принята» и допустимыми ценой и площадью. "
    "Карантин и исключённые точные повторы не участвуют. "
    "Принятые записи с предупреждениями входят в расчёт. "
    "Цена за м² — среднее по значениям цена / площадь для отдельных записей. "
    "Пропуск комнатности учитывается в категории «Не указано»."
)


def _distribution(
    reader: duckdb.DuckDBPyConnection,
    column: Literal["price", "area"],
    bounds: tuple[int, ...],
    labels: tuple[str, ...],
) -> list[DistributionBucket]:
    cases = " ".join(f"WHEN {column} < ? THEN {index}" for index in range(len(bounds)))
    counts = dict(
        reader.execute(
            f"SELECT CASE {cases} ELSE {len(bounds)} END AS bucket, count(*) "
            "FROM population GROUP BY bucket",
            list(bounds),
        ).fetchall()
    )
    return [
        DistributionBucket(label=label, count=counts.get(index, 0))
        for index, label in enumerate(labels)
    ]


@router.get("/datasets/{version_id}/analytics")
def analytics(request: Request, version_id: UUID) -> Analytics:
    with _records(request, version_id) as (reader, _):
        reader.execute(f"""
            CREATE TEMP VIEW population AS SELECT price, area, rooms FROM records
            WHERE disposition = 'accepted'
              AND price BETWEEN {PRICE_RANGE[0]} AND {PRICE_RANGE[1]}
              AND area BETWEEN {AREA_RANGE[0]} AND {AREA_RANGE[1]}
        """)
        stats = reader.execute("""
            SELECT count(*), avg(price), median(price), avg(price / area) FROM population
        """).fetchone()
        rooms = reader.execute("""
            SELECT rooms, count(*) FROM population GROUP BY rooms ORDER BY rooms NULLS LAST
        """).fetchall()
        return Analytics(
            count=stats[0],
            mean_price=stats[1],
            median_price=stats[2],
            mean_price_per_m2=stats[3],
            price_distribution=_distribution(
                reader, "price", _PRICE_BUCKETS, _PRICE_LABELS
            ),
            area_distribution=_distribution(
                reader, "area", _AREA_BUCKETS, _AREA_LABELS
            ),
            rooms_distribution=[
                DistributionBucket(
                    label="Не указано"
                    if value is None
                    else "Студия"
                    if value == 0
                    else str(value),
                    count=count,
                )
                for value, count in rooms
            ],
            population=_POPULATION,
        )
