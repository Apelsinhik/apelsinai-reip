"""Local, exact cosine retrieval over a bounded admitted dataset version."""

import hashlib
import json
import math
import struct
from dataclasses import asdict, dataclass
from time import perf_counter
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import db
from .embeddings import (
    DIMENSIONS,
    MAX_ROWS,
    MAX_TEXT,
    PROFILE,
    E5Provider,
    EmbeddingError,
    model_health,
)
from .property_model import UNITS, AreaUnit, PropertyType
from .research import _metadata, _problem, _records, _version
from .storage import ArtifactStore, StorageBusy, StorageError

router = APIRouter(prefix="/api/v1/research", tags=["Semantic Search"])
_VECTOR = struct.Struct(f"<{DIMENSIONS}f")
_REGION_FIELDS = {"region", "region_name", "регион", "субъект рф"}


@dataclass(frozen=True)
class Listing:
    source_row: int
    description: str
    price: float | None
    area: float | None
    rooms: int | None
    category: str | None
    region: str | None
    property_type: PropertyType = "unknown"
    currency: str | None = None

    @property
    def text_hash(self) -> str:
        return hashlib.sha256(self.description.encode("utf-8")).hexdigest()


class Filters(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )
    min_price: float | None = Field(default=None, ge=0)
    max_price: float | None = Field(default=None, ge=0)
    min_area: float | None = Field(default=None, ge=0)
    max_area: float | None = Field(default=None, ge=0)
    rooms: int | None = Field(default=None, ge=0, le=100)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    region: str | None = Field(default=None, min_length=1, max_length=120)
    property_type: PropertyType | None = None
    area_unit: AreaUnit = "m2"
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")

    @model_validator(mode="after")
    def ordered_ranges(self):
        if self.area_unit != "m2" and self.property_type != "land_parcel":
            raise ValueError("Land units require the land parcel filter.")
        for low, high in (
            (self.min_price, self.max_price),
            (self.min_area, self.max_area),
        ):
            if low is not None and high is not None and low > high:
                raise ValueError("Minimum must not exceed maximum.")
        return self

    def matches(self, listing: Listing) -> bool:
        area = (
            listing.area / UNITS[self.area_unit] if listing.area is not None else None
        )
        for value, low, high in (
            (listing.price, self.min_price, self.max_price),
            (area, self.min_area, self.max_area),
        ):
            if low is not None and (value is None or value < low):
                return False
            if high is not None and (value is None or value > high):
                return False
        return (
            (self.rooms is None or listing.rooms == self.rooms)
            and (
                self.property_type is None
                or self.property_type == listing.property_type
            )
            and (self.currency is None or self.currency == listing.currency)
            and (
                self.category is None
                or (listing.category or "").casefold() == self.category.casefold()
            )
            and (
                self.region is None
                or (listing.region or "").casefold() == self.region.casefold()
            )
        )


class SearchCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["search", "similar", "analogs"] = "search"
    query: str | None = Field(default=None, min_length=1, max_length=1000)
    source_row: int | None = Field(default=None, strict=True, gt=0, le=2**63 - 1)
    filters: Filters = Field(default_factory=Filters)
    limit: int = Field(default=8, strict=True, ge=1, le=20)

    @model_validator(mode="after")
    def exactly_one_query(self):
        if self.mode == "search":
            valid = self.query is not None and self.source_row is None
        else:
            valid = self.source_row is not None and self.query is None
        if not valid:
            raise ValueError(
                "Provide query text or one anchor row for the selected mode."
            )
        return self


def _admitted(conn: db.Connection, version_id: UUID) -> db.Row:
    version = _version(conn, version_id)
    if (
        version["dataset_class"] not in {"synthetic", "user_local"}
        or version["status"] != "committed"
        or version["quality"] is None
    ):
        raise _problem(
            403,
            "semantic_source_not_permitted",
            "Semantic search requires a version admitted for local processing.",
        )
    return version


def _region(raw: str) -> str | None:
    choices = {
        value.strip()
        for name, value in json.loads(raw)["columns"].items()
        if name.strip().casefold() in _REGION_FIELDS and value and value.strip()
    }
    return choices.pop() if len(choices) == 1 else None


def _listings(request: Request, version_id: UUID) -> tuple[dict[int, Listing], str]:
    with _metadata(request) as conn:
        _admitted(conn, version_id)
    with _records(request, version_id) as (reader, version):
        rows = reader.execute(
            """
            SELECT source_row, description, price, area, rooms, category, raw_json,property_type,
            json_extract_string(property_json,'$.common.region'),
            json_extract_string(property_json,'$.common.currency')
            FROM property_records WHERE disposition = 'accepted'
              AND length(trim(description)) > 0 AND length(description) <= ?
            ORDER BY source_row LIMIT ?
            """,
            (MAX_TEXT, MAX_ROWS),
        ).fetchall()
    return {
        row[0]: Listing(*row[:6], row[8] or _region(row[6]), row[7], row[9])
        for row in rows
        if row[1].strip()
    }, version["source_sha256"]


def _snapshot(conn: db.Connection, version_id: UUID, source_hash: str) -> dict:
    return {
        row["source_row"]: row
        for row in conn.execute(
            """
            SELECT v.source_row,v.text_sha256,v.vector
            FROM reip.semantic_index i JOIN reip.semantic_vector v USING(dataset_version_id)
            WHERE i.dataset_version_id=%s AND i.profile=%s AND i.source_sha256=%s AND i.dimensions=%s
            """,
            (version_id, PROFILE, source_hash, DIMENSIONS),
        )
    }


def _encode(
    request: Request, texts: list[str], prefix: Literal["passage", "query"]
) -> dict:
    settings = request.app.state.settings
    try:
        with ArtifactStore(settings.data_dir).inference_slot():
            return E5Provider(settings.embedding_dir, settings.data_dir).encode(
                texts, prefix
            )
    except StorageBusy:
        raise _problem(
            409, "embedding_busy", "The local workload slot is occupied."
        ) from None
    except EmbeddingError as exc:
        raise _problem(
            503, exc.code, "The local embedding request could not finish."
        ) from None
    except (StorageError, OSError):
        raise _problem(
            503,
            "embedding_runtime_error",
            "The local embedding runtime is unavailable.",
        ) from None


def cosine(a, b) -> float:
    """Dot product of unit vectors, clipped only for float rounding."""
    return max(-1.0, min(1.0, math.fsum(x * y for x, y in zip(a, b, strict=True))))


def _pack(vector) -> bytes:
    if len(vector) != DIMENSIONS or not math.isclose(
        math.fsum(x * x for x in vector), 1.0, abs_tol=1e-4
    ):
        raise _problem(
            503,
            "embedding_runtime_error",
            "The provider returned an invalid unit vector.",
        )
    return _VECTOR.pack(*vector)


@router.get("/semantic/model")
def semantic_model(request: Request) -> dict:
    return model_health(request.app.state.settings.embedding_dir)


@router.get("/datasets/{version_id}/semantic/index")
def index_status(request: Request, version_id: UUID) -> dict:
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        entry = conn.execute(
            "SELECT * FROM reip.semantic_index WHERE dataset_version_id=%s",
            (version_id,),
        ).fetchone()
    if entry is None:
        return {
            "status": "missing",
            "records": 0,
            "limit": MAX_ROWS,
            "regions": [],
            "categories": [],
            "property_types": [],
        }
    current = (
        entry["profile"] == PROFILE
        and entry["source_sha256"] == version["source_sha256"]
    )
    return {
        **entry,
        "status": "ready" if current else "stale",
        "limit": MAX_ROWS,
        "regions": entry["measurements"].get("regions", []),
        "categories": entry["measurements"].get("categories", []),
        "property_types": entry["measurements"].get("property_types", []),
    }


@router.post("/datasets/{version_id}/semantic/index")
def build_index(request: Request, version_id: UUID) -> dict:
    start = perf_counter()
    records, source_hash = _listings(request, version_id)
    if not records:
        raise _problem(
            422,
            "semantic_no_descriptions",
            "No admitted records with descriptions were found.",
        )
    with _metadata(request) as conn:
        previous = _snapshot(conn, version_id, source_hash)
    vectors = {
        row: old["vector"]
        for row, old in previous.items()
        if row in records and old["text_sha256"] == records[row].text_hash
    }
    missing = [item for row, item in records.items() if row not in vectors]
    measurements = {}
    if missing:
        result = _encode(request, [item.description for item in missing], "passage")
        for item, vector in zip(missing, result.pop("vectors"), strict=True):
            vectors[item.source_row] = _pack(vector)
        measurements = result
    measurements.update(
        indexed=len(records),
        encoded=len(missing),
        reused=len(records) - len(missing),
        vector_bytes=len(records) * _VECTOR.size,
        build_ms=round((perf_counter() - start) * 1000, 2),
        regions=sorted({item.region for item in records.values() if item.region}),
        categories=sorted(
            {item.category for item in records.values() if item.category}
        ),
        property_types=sorted({item.property_type for item in records.values()}),
    )
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        if version["source_sha256"] != source_hash:
            raise _problem(
                409, "semantic_index_stale", "The source changed during indexing."
            )
        conn.execute(
            """
            INSERT INTO reip.semantic_index(dataset_version_id,source_sha256,profile,dimensions,records,measurements)
            VALUES(%s,%s,%s,%s,%s,%s)
            ON CONFLICT (dataset_version_id) DO UPDATE SET source_sha256=excluded.source_sha256,
                profile=excluded.profile,dimensions=excluded.dimensions,records=excluded.records,
                measurements=excluded.measurements,built_at=now()
            """,
            (
                version_id,
                source_hash,
                PROFILE,
                DIMENSIONS,
                len(records),
                Jsonb(measurements),
            ),
        )
        conn.execute(
            "DELETE FROM reip.semantic_vector WHERE dataset_version_id=%s",
            (version_id,),
        )
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO reip.semantic_vector VALUES(%s,%s,%s,%s)",
                [
                    (version_id, row, records[row].text_hash, blob)
                    for row, blob in vectors.items()
                ],
            )
    return index_status(request, version_id)


def _analog_matches(item: Listing, anchor: Listing, universal: bool) -> bool:
    comparable_type = (
        item.property_type == anchor.property_type and anchor.property_type != "unknown"
        if universal
        else anchor.category is None or item.category == anchor.category
    )
    return (
        comparable_type
        and item.currency == anchor.currency
        and (anchor.rooms is None or item.rooms == anchor.rooms)
        and (
            anchor.region is None
            or (item.region or "").casefold() == anchor.region.casefold()
        )
        and (
            anchor.area is None
            or (
                item.area is not None
                and 0.8 * anchor.area <= item.area <= 1.2 * anchor.area
            )
        )
    )


@router.post("/datasets/{version_id}/semantic/search")
def search(request: Request, version_id: UUID, body: SearchCommand) -> dict:
    started = perf_counter()
    records, source_hash = _listings(request, version_id)
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        index = _snapshot(conn, version_id, source_hash)
    if (
        "property_profile" in version["profile"]
        and body.filters.property_type is None
        and (body.filters.min_area is not None or body.filters.max_area is not None)
    ):
        raise _problem(
            422,
            "semantic_area_type_required",
            "Select a property type before filtering by area.",
        )
    if not index:
        raise _problem(
            409, "semantic_index_required", "Build the current dataset index first."
        )
    current = {
        row: data["vector"]
        for row, data in index.items()
        if row in records and records[row].text_hash == data["text_sha256"]
    }
    if not current:
        raise _problem(
            409, "semantic_index_stale", "Rebuild the index for these descriptions."
        )
    anchor = None
    if body.source_row is not None:
        if body.source_row not in current:
            raise _problem(
                404,
                "semantic_anchor_not_indexed",
                "The record does not have a current vector in this index.",
            )
        anchor = records[body.source_row]
    eligible = [
        row
        for row in current
        if row != body.source_row
        and body.filters.matches(records[row])
        and (
            body.mode != "analogs"
            or _analog_matches(
                records[row], anchor, "property_profile" in version["profile"]
            )
        )
    ]
    results = []
    measurements = {}
    if eligible:
        if anchor is None:
            encoded = _encode(request, [body.query], "query")
            vector = _VECTOR.unpack(_pack(encoded.pop("vectors")[0]))
            measurements = encoded
        else:
            vector = _VECTOR.unpack(current[anchor.source_row])
        ordered = sorted(
            ((cosine(vector, _VECTOR.unpack(current[row])), row) for row in eligible),
            key=lambda item: (-item[0], item[1]),
        )
        results = [
            {**asdict(records[row]), "score": round(score, 6)}
            for score, row in ordered[: body.limit]
        ]
    return {
        "items": results,
        "profile": PROFILE,
        "mode": body.mode,
        "eligible": len(eligible),
        "stale_excluded": len(index) - len(current),
        "search_ms": round((perf_counter() - started) * 1000, 2),
        "measurements": measurements,
    }
