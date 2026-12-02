"""Local research datasets, provenance and statistics over committed versions."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Literal
from uuid import UUID

import duckdb
import psycopg
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import db
from .csv_ingest import AREA_RANGE, PRICE_RANGE
from .property_catalogue import cadastral_number
from .property_model import PropertyType, document_ids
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
    property_counts: dict[str, dict[str, int]] = {}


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
    property_profile: dict | None = None
    source_admission: dict | None = None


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
    property_type: PropertyType = "unknown"
    currency: str | None = None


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
    listing_id: UUID
    listing_version_id: UUID
    property_data: dict | None = None
    relationships: list[dict] = []
    cadastral_reviews: list[dict] = []


class RelationshipCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    building_row: int = Field(gt=0)
    parcel_row: int = Field(gt=0)
    reference: str = Field(min_length=3, max_length=500)
    evidence: str = Field(min_length=10, max_length=1200)
    status: Literal["candidate", "externally_verified", "rejected"]
    checked_on: date | None = None


class CadastralReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    number: str = Field(min_length=12, max_length=64)
    object_type: PropertyType
    status: Literal["externally_verified", "object_matched"]
    source_reference: str = Field(min_length=3, max_length=500)
    evidence: str = Field(min_length=10, max_length=1200)
    checked_on: date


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
    property_type: PropertyType | None = None
    property_counts: dict[str, int] = {}
    currency: str | None = None
    mean_price_per_sotka: float | None = None
    median_price_per_sotka: float | None = None
    attributes: dict[str, list[DistributionBucket]] = {}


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
                columns = ""
                if "property_profile" in version["profile"]:
                    classification = "json_extract_string(property_json, '$.type')"
                else:
                    columns = ", NULL::VARCHAR AS property_json"
                    classification = """CASE lower(category)
                        WHEN 'apartment' THEN 'apartment' WHEN 'flat' THEN 'apartment'
                        WHEN 'studio' THEN 'apartment' WHEN 'house' THEN 'residential_house'
                        WHEN 'residential_house' THEN 'residential_house' WHEN 'land_parcel' THEN 'land_parcel'
                        ELSE 'unknown' END"""
                reader.execute(
                    f"CREATE TEMP VIEW property_records AS SELECT *, {classification} AS property_type{columns} FROM records"
                )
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
        property_counts=result.get("property_counts", {}),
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
        admission = (
            conn.execute(
                """
            SELECT a.source_name,a.acquired_on,a.provenance,a.usage_basis,a.external_ai,a.public_distribution
            FROM reip.source_admission a JOIN reip.dataset_version v ON v.permission_id=a.id
            WHERE v.id=%s
        """,
                (version_id,),
            ).fetchone()
            if row["dataset_class"] == "user_local" and row["quality"] is not None
            else None
        )
        return DatasetDetails(
            **_summary(row).model_dump(),
            source_sha256=row["source_sha256"],
            columns=profile.get("columns", []),
            mapping=profile.get("mapping", {}),
            encoding=profile.get("encoding"),
            delimiter=profile.get("delimiter"),
            property_profile=profile.get("property_profile"),
            source_admission=admission,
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
    source_row, price, area, rooms, category, disposition, issues_json, record_kind, source_listing_id,
    property_type, json_extract_string(property_json, '$.common.currency')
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
    property_type: PropertyType | None = None,
) -> RecordPage:
    filters = {"disposition": disposition, "property_type": property_type}
    fields = [field for field, value in filters.items() if value is not None]
    params = [filters[field] for field in fields]
    condition = (
        " WHERE " + " AND ".join(f"{field} = ?" for field in fields) if fields else ""
    )
    with _records(request, version_id) as (reader, _):
        total = reader.execute(
            "SELECT count(*) FROM property_records" + condition, params
        ).fetchone()[0]
        offset = (page - 1) * page_size
        if offset >= total:
            return RecordPage(items=[], total=total, page=page, page_size=page_size)
        # The identifiers and direction are closed Literal sets. Data is bound separately.
        items = reader.execute(
            f"SELECT {_RECORD_FIELDS} FROM property_records{condition} "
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
        property_type=row[9],
        currency=row[10],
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
            f"SELECT {_RECORD_FIELDS}, description, latitude, longitude, published_at, raw_json, {historical}, property_json "
            "FROM property_records WHERE source_row = ?",
            [source_row],
        ).fetchone()
        if row is None:
            raise _problem(
                404, "record_not_found", "No record has this source row in the version."
            )
        listing_id, listing_version_id = document_ids(version_id, source_row)
        with _metadata(request) as conn:
            relationships = (
                conn.execute(
                    """
                SELECT id,relationship_type,source_reference,evidence,status,checked_on,
                       building_listing_version_id,parcel_listing_version_id
                FROM reip.property_relationship WHERE %s IN (building_listing_version_id,parcel_listing_version_id)
                ORDER BY id
            """,
                    (listing_version_id,),
                ).fetchall()
                if row[17]
                else []
            )
            cadastral_reviews = (
                conn.execute(
                    """
                SELECT id,cadastral_number,object_type,source_reference,status,checked_on,evidence
                FROM reip.cadastral_reference WHERE listing_version_id=%s
                AND status IN ('externally_verified','object_matched') ORDER BY checked_on,id
            """,
                    (listing_version_id,),
                ).fetchall()
                if row[17]
                else []
            )
        return RecordDetails(
            **_record(row).model_dump(),
            description=row[11],
            latitude=row[12],
            longitude=row[13],
            published_at=row[14],
            raw=json.loads(row[15]),
            historical=json.loads(row[16]) if row[16] is not None else None,
            property_data=json.loads(row[17]) if row[17] is not None else None,
            listing_id=listing_id,
            listing_version_id=listing_version_id,
            relationships=relationships,
            cadastral_reviews=cadastral_reviews,
            provenance=Provenance(
                source_name=version["source_name"],
                source_sha256=version["source_sha256"],
                source_row=source_row,
                attributes=version["profile"].get("mapping", {}),
            ),
        )


@router.post(
    "/datasets/{version_id}/records/{source_row}/cadastral-reviews", status_code=201
)
def review_cadastral_reference(
    request: Request, version_id: UUID, source_row: int, body: CadastralReview
) -> dict:
    number = cadastral_number(body.number)
    if not number or body.object_type == "unknown" or body.checked_on > date.today():
        raise _problem(
            422,
            "invalid_cadastral_review",
            "Supply a valid number, known object type and an actual verification date.",
        )
    with _metadata(request) as conn:
        version = _version(conn, version_id)
        if version["status"] != "committed" or version["quality"] is None:
            raise _problem(
                403, "dataset_access_unavailable", "The version is not readable."
            )
        _, identifier = document_ids(version_id, source_row)
        related = conn.execute(
            """
            SELECT status,checked_on FROM reip.cadastral_reference WHERE listing_version_id=%s AND cadastral_number=%s
            AND object_type IN (%s,'unknown')
        """,
            (identifier, number, body.object_type),
        ).fetchall()
        if (
            not related
            or body.status == "object_matched"
            and not any(
                row["status"] == "externally_verified"
                and row["checked_on"] <= body.checked_on
                for row in related
            )
        ):
            raise _problem(
                409,
                "cadastral_evidence_required",
                "Reference an existing mention and verify it before matching the object.",
            )
        return conn.execute(
            """
            INSERT INTO reip.cadastral_reference(listing_version_id,cadastral_number,object_type,raw_value,
                source_reference,evidence,status,checked_on)
            VALUES (%s,%s,%s,%s,%s,jsonb_build_object('quote',%s::text),%s,%s)
            RETURNING id,cadastral_number,object_type,source_reference,status,checked_on,evidence
        """,
            (
                identifier,
                number,
                body.object_type,
                body.number,
                body.source_reference,
                body.evidence,
                body.status,
                body.checked_on,
            ),
        ).fetchone()


@router.post("/datasets/{version_id}/property-relationships", status_code=201)
def create_relationship(
    request: Request, version_id: UUID, body: RelationshipCommand
) -> dict:
    if (
        body.status == "externally_verified"
        and body.checked_on is None
        or body.checked_on
        and body.checked_on > date.today()
    ):
        raise _problem(
            422, "verification_date_required", "Supply the actual verification date."
        )
    with _metadata(request) as conn:
        version = _version(conn, version_id)
        if version["status"] != "committed" or version["quality"] is None:
            raise _problem(
                403, "dataset_access_unavailable", "The version is not readable."
            )
        rows = conn.execute(
            """
            SELECT id,source_row,property_type FROM reip.listing_version
            WHERE dataset_version_id=%s AND source_row=ANY(%s)
        """,
            (version_id, [body.building_row, body.parcel_row]),
        ).fetchall()
        records_by_row = {row["source_row"]: row for row in rows}
        house, land = (
            records_by_row.get(body.building_row),
            records_by_row.get(body.parcel_row),
        )
        if (
            not house
            or not land
            or house["property_type"] != "residential_house"
            or land["property_type"] != "land_parcel"
        ):
            raise _problem(
                422,
                "incompatible_relationship",
                "Choose a house and a land parcel in the same version.",
            )
        return conn.execute(
            """
            INSERT INTO reip.property_relationship(building_listing_version_id,parcel_listing_version_id,
                relationship_type,source_reference,evidence,status,checked_on)
            VALUES (%s,%s,'located_on',%s,%s,%s,%s) RETURNING *
        """,
            (
                house["id"],
                land["id"],
                body.reference,
                body.evidence,
                body.status,
                body.checked_on,
            ),
        ).fetchone()


@router.post("/datasets/{version_id}/revoke-local-admission")
def revoke_local_admission(request: Request, version_id: UUID) -> dict:
    with _metadata(request) as conn:
        identifier = conn.execute(
            """
            UPDATE reip.source_permission p SET revoked_at=coalesce(p.revoked_at,now())
            FROM reip.dataset_version v JOIN reip.dataset d ON d.id=v.dataset_id
            WHERE v.id=%s AND p.id=v.permission_id AND d.dataset_class='user_local'
            RETURNING p.id
        """,
            (version_id,),
        ).fetchone()
        if not identifier:
            raise _problem(
                404, "admission_not_found", "No user admission exists for this version."
            )
        return {"status": "revoked"}


_PRICE_BUCKETS = (3_000_000, 6_000_000, 10_000_000, 20_000_000)
_PRICE_LABELS = ("< 3 млн", "3–<6 млн", "6–<10 млн", "10–<20 млн", "≥ 20 млн")
_AREA_BUCKETS = (30, 50, 75, 100)
_AREA_LABELS = ("< 30", "30–<50", "50–<75", "75–<100", "≥ 100")
_POPULATION = (
    "Записи со статусом «Принята» и допустимыми ценой и площадью. "
    "Карантин и исключённые точные повторы не участвуют. "
    "Принятые записи с предупреждениями входят в расчёт."
)


def _distribution(
    reader: duckdb.DuckDBPyConnection,
    column: Literal["price", "area", "land_area"],
    bounds: tuple[int, ...],
    labels: tuple[str, ...],
) -> list[DistributionBucket]:
    cases = " ".join(f"WHEN {column} < ? THEN {index}" for index in range(len(bounds)))
    counts = dict(
        reader.execute(
            f"SELECT CASE {cases} ELSE {len(bounds)} END AS bucket, count(*) "
            f"FROM population WHERE {column} IS NOT NULL GROUP BY bucket",
            list(bounds),
        ).fetchall()
    )
    return [
        DistributionBucket(label=label, count=counts.get(index, 0))
        for index, label in enumerate(labels)
    ]


@router.get("/datasets/{version_id}/analytics")
def analytics(
    request: Request,
    version_id: UUID,
    property_type: PropertyType | None = None,
    currency: str | None = Query(None, pattern=r"^[A-Z]{3}$"),
) -> Analytics:
    with _records(request, version_id) as (reader, version):
        universal = "property_profile" in version["profile"]
        types = dict(
            reader.execute(
                "SELECT property_type,count(*) FROM property_records WHERE disposition='accepted' GROUP BY property_type"
            ).fetchall()
        )
        if universal and property_type is None:
            if len(types) > 1:
                return Analytics(
                    count=sum(types.values()),
                    mean_price=None,
                    median_price=None,
                    mean_price_per_m2=None,
                    price_distribution=[],
                    area_distribution=[],
                    rooms_distribution=[],
                    population="Выберите тип недвижимости для сравнения цен и площадей.",
                    property_counts=types,
                )
            property_type = next(iter(types), None)
        # Session-local variables bind user input into the temporary view.
        reader.execute("SET VARIABLE selected_type = ?", [property_type or ""])
        reader.execute("SET VARIABLE selected_currency = ?", [currency or ""])
        unit_text = (
            "json_extract_string(property_json, '$.common.currency')"
            if universal
            else "'RUB'"
        )
        reader.execute(f"""
            CREATE TEMP VIEW population AS SELECT price, area, rooms, property_json,
                {unit_text} AS currency,
                try_cast(json_extract(property_json,'$.attributes.land_area.value') AS DOUBLE) AS land_area
            FROM property_records
            WHERE disposition = 'accepted'
              AND price BETWEEN {PRICE_RANGE[0]} AND {PRICE_RANGE[1]}
              AND area >= {AREA_RANGE[0]}
              AND (getvariable('selected_type')='' OR property_type=getvariable('selected_type'))
              AND (getvariable('selected_currency')='' OR {unit_text}=getvariable('selected_currency'))
        """)
        currencies = reader.execute(
            "SELECT DISTINCT currency FROM population"
        ).fetchall()
        comparable = len(currencies) < 2 and (
            not universal or property_type != "unknown"
        )
        stats = reader.execute("""
            SELECT count(*), avg(price), median(price), avg(price / area), median(price * 100 / area) FROM population
        """).fetchone()
        rooms = reader.execute("""
            SELECT rooms, count(*) FROM population GROUP BY rooms ORDER BY rooms NULLS LAST
        """).fetchall()
        is_land = property_type == "land_parcel"
        is_house = property_type == "residential_house"
        adjusted = (
            " Показатель за м² рассчитывается от полной цены предложения и площади здания. В цену может входить участок."
            if is_house
            else " Цена за сотку рассчитана от полной цены предложения, включая строения при их наличии."
            if is_land
            else " Цена за м² — среднее по отношениям цены к площади отдельных предложений. Пропуск комнатности учитывается в категории «Не указано»."
        )
        buckets = (
            (400, 800, 1500, 3000)
            if is_land
            else (60, 100, 150, 250)
            if is_house
            else _AREA_BUCKETS
        )
        labels = (
            ("< 4", "4–<8", "8–<15", "15–<30", "≥ 30")
            if is_land
            else ("< 60", "60–<100", "100–<150", "150–<250", "≥ 250")
            if is_house
            else _AREA_LABELS
        )
        attributes = {}
        if is_house or is_land:
            fields = ["electricity", "gas", "water", "sewer"]
            fields.extend(
                ["floors", "wall_material"]
                if is_house
                else ["land_category", "permitted_use"]
            )
            for field in fields:
                grouped = reader.execute(
                    "SELECT coalesce(json_extract_string(property_json, ?),'unknown') AS value,count(*) FROM population GROUP BY value ORDER BY value",
                    [f"$.attributes.{field}.value"],
                ).fetchall()
                attributes[field] = [
                    DistributionBucket(label=value, count=count)
                    for value, count in grouped
                ]
        if is_house:
            attributes["land_area"] = _distribution(
                reader,
                "land_area",
                (400, 800, 1500, 3000),
                ("< 4", "4–<8", "8–<15", "15–<30", "≥ 30"),
            )
        return Analytics(
            count=stats[0],
            mean_price=stats[1] if comparable else None,
            median_price=stats[2] if comparable else None,
            mean_price_per_m2=stats[3] if comparable and not is_land else None,
            mean_price_per_sotka=stats[3] * 100
            if comparable and is_land and stats[0]
            else None,
            median_price_per_sotka=stats[4] if comparable and is_land else None,
            price_distribution=_distribution(
                reader, "price", _PRICE_BUCKETS, _PRICE_LABELS
            )
            if comparable
            else [],
            area_distribution=_distribution(reader, "area", buckets, labels),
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
            population=_POPULATION
            + adjusted
            + (
                " Сводная цена недоступна для нескольких валют или неизвестного типа."
                if not comparable
                else ""
            ),
            property_type=property_type,
            property_counts=types,
            currency=currencies[0][0] if len(currencies) == 1 else None,
            attributes=attributes,
        )
