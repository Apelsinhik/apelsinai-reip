"""Versioned local GeoJSON queries and controlled synthetic layer imports."""

import hashlib
import json
from collections import Counter
from datetime import date
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import db
from .gis_geometry import (
    INFRASTRUCTURE_TYPES,
    GeometryError,
    coordinate_status,
    validate_feature_collection,
)
from .property_catalogue import cadastral_number
from .property_model import PropertyType
from .research import Disposition, _metadata, _problem, _records, _version

router = APIRouter(prefix="/api/v1/research/gis/v1", tags=["GIS v1"])
MAX_UPLOAD = 1024**2
MAX_ROWS = 10_000
PROJECTION_VERSION = 2
MAX_RESULTS = 500
MAX_LAYERS = 32
GeometryKind = Literal[
    "Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"
]
LayerCategory = Literal[
    "base",
    "administrative",
    "parcels",
    "buildings",
    "roads",
    "transport",
    "social",
    "water",
    "forest",
    "restrictions",
    "analytical",
    "cadastral",
]


class LayerCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=120)
    source_reference: str = Field(min_length=5, max_length=400)
    license_note: str = Field(min_length=5, max_length=400)
    accuracy: str = Field(min_length=2, max_length=80)
    observed_on: date | None = None
    category: LayerCategory = "analytical"
    coverage_bounds: tuple[float, float, float, float] | None = None
    complete_coverage: bool = False
    infrastructure_types: list[str] = Field(default_factory=list, max_length=10)
    synthetic: bool
    allow_local: Literal[True]
    document: dict


class CadastralAttributes(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    number: str = Field(min_length=10, max_length=60)
    object_type: Literal["apartment", "residential_house", "land_parcel"]
    address: str | None = Field(default=None, max_length=350)
    area_m2: float | None = Field(default=None, gt=0, le=10**9)
    land_category: str | None = Field(default=None, max_length=160)
    permitted_use: str | None = Field(default=None, max_length=250)
    cadastral_value: float | None = Field(default=None, ge=0, le=10**14)


def _admitted(conn: db.Connection, version_id: UUID, *, importing=False) -> db.Row:
    if not db.spatial_ready(conn):
        raise _problem(
            503, "postgis_required", "The dedicated spatial schema is unavailable."
        )
    version = _version(conn, version_id)
    if version["status"] != "committed" or version["dataset_class"] not in {
        "synthetic",
        "user_local",
    }:
        raise _problem(
            403,
            "gis_source_not_permitted",
            "An admitted local dataset version is required.",
        )
    permission = conn.execute(
        """
        SELECT p.allow_import FROM reip.dataset_version v JOIN reip.source_permission p ON p.id=v.permission_id
        WHERE v.id=%s AND p.allow_analytics AND p.granted_at<=now() AND p.revoked_at IS NULL
          AND (p.expires_at IS NULL OR p.expires_at>now()) FOR SHARE OF p
    """,
        (version_id,),
    ).fetchone()
    if not permission or (importing and not permission["allow_import"]):
        raise _problem(
            403,
            "gis_source_not_permitted",
            "The source does not permit this spatial operation.",
        )
    return version


def _listing_facts(request: Request, identity: UUID) -> list[dict]:
    with _records(request, identity) as (reader, version):
        mapping = version["profile"].get("mapping", {})
        rows = reader.execute(
            """
           SELECT source_row,property_type,disposition,price,area,latitude,longitude,raw_json,property_json,source_listing_id,is_duplicate
           FROM property_records ORDER BY source_row LIMIT ?
        """,
            (MAX_ROWS + 1,),
        ).fetchall()
    if len(rows) > MAX_ROWS:
        raise _problem(
            409,
            "gis_source_row_limit",
            "This GIS preview covers at most 10,000 source rows.",
        )
    output = []
    for (
        source_row,
        kind,
        quality,
        price,
        area,
        latitude,
        longitude,
        raw,
        profile,
        source_listing_id,
        is_duplicate,
    ) in rows:
        columns = json.loads(raw)["columns"]
        folded = {
            key.strip().casefold().replace(" ", "_"): value
            for key, value in columns.items()
        }
        details = json.loads(profile) if profile else {}
        common = details.get("common", {})
        raw_lat = columns.get(
            mapping.get("latitude"), folded.get("latitude", folded.get("lat"))
        )
        raw_lon = columns.get(
            mapping.get("longitude"),
            folded.get("longitude", folded.get("lon", folded.get("lng"))),
        )
        status = coordinate_status(
            latitude,
            longitude,
            raw_lat,
            raw_lon,
            columns.get(mapping.get("coordinate_crs"))
            or folded.get("coordinate_crs")
            or folded.get("crs"),
            columns.get(mapping.get("coordinate_order"))
            or folded.get("coordinate_order"),
        )
        accurate = (details.get("spatial") or {}).get("accuracy") or folded.get(
            "spatial_accuracy"
        )
        try:
            observed = date.fromisoformat(
                (common.get("observed_at") or "")[:10]
            ).isoformat()
        except ValueError:
            observed = None
        output.append(
            {
                "source_row": source_row,
                "property_type": kind,
                "quality": quality,
                "price": price,
                "area_m2": area,
                "currency": common.get("currency")
                or ("RUB" if profile is None else None),
                "building_area_m2": area if kind == "residential_house" else None,
                "land_area_m2": details.get("attributes", {})
                .get("land_area", {})
                .get("value")
                if kind != "land_parcel"
                else area,
                "latitude": latitude,
                "longitude": longitude,
                "spatial_status": status,
                "accuracy": accurate.strip()[:80]
                if accurate and accurate.strip()
                else "unspecified",
                "region": common.get("region") or folded.get("region"),
                "address": common.get("address"),
                "observed_at": common.get("observed_at"),
                "observation_date": observed,
                "source_listing_id": source_listing_id,
                "is_duplicate": bool(is_duplicate),
                "source_reference": version["source_name"],
            }
        )
    return output


def _project(conn: db.Connection, request: Request, version: db.Row) -> None:
    identity = version["id"]
    existing = conn.execute(
        "SELECT source_sha256,geometry_version FROM reip.gis_projection WHERE dataset_version_id=%s",
        (identity,),
    ).fetchone()
    if existing and (existing["source_sha256"], existing["geometry_version"]) == (
        version["source_sha256"],
        PROJECTION_VERSION,
    ):
        return
    # This lock also makes a failed build retryable without exposing partial rows.
    conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,82450701))", (str(identity),)
    )
    existing = conn.execute(
        "SELECT source_sha256,geometry_version FROM reip.gis_projection WHERE dataset_version_id=%s",
        (identity,),
    ).fetchone()
    if existing and (existing["source_sha256"], existing["geometry_version"]) == (
        version["source_sha256"],
        PROJECTION_VERSION,
    ):
        return
    listings = _listing_facts(request, identity)
    conn.execute(
        "DELETE FROM reip.gis_projection WHERE dataset_version_id=%s", (identity,)
    )
    conn.execute(
        "INSERT INTO reip.gis_projection(dataset_version_id,source_sha256,geometry_version) VALUES (%s,%s,%s)",
        (identity, version["source_sha256"], PROJECTION_VERSION),
    )
    conn.execute(
        """
        INSERT INTO reip.gis_listing(dataset_version_id,source_row,property_type,quality,price,currency,area_m2,
           building_area_m2,land_area_m2,region,address,observed_at,accuracy,spatial_status,source_reference,geometry_version,observation_date,source_listing_id,is_duplicate,geom)
        SELECT %s,r.source_row,r.property_type,r.quality,r.price,r.currency,r.area_m2,r.building_area_m2,r.land_area_m2,
           r.region,r.address,r.observed_at,r.accuracy,r.spatial_status,r.source_reference,%s,r.observation_date,r.source_listing_id,r.is_duplicate,
           CASE WHEN r.spatial_status='listing_reported' THEN public.ST_SetSRID(public.ST_MakePoint(r.longitude,r.latitude),4326) END
        FROM jsonb_to_recordset(%s) r(source_row bigint,property_type text,quality text,price float8,currency text,
           area_m2 float8,building_area_m2 float8,land_area_m2 float8,region text,address text,observed_at text,accuracy text,
           spatial_status text,source_reference text,longitude float8,latitude float8,observation_date date,source_listing_id text,is_duplicate boolean)
    """,
        (identity, PROJECTION_VERSION, Jsonb(listings)),
    )


def _bbox(value: str) -> tuple[float, float, float, float]:
    try:
        west, south, east, north = map(float, value.split(","))
    except ValueError:
        raise _problem(
            422, "invalid_bbox", "Use west,south,east,north in degrees."
        ) from None
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise _problem(422, "invalid_bbox", "Use an ordered WGS84 bounding box.")
    return west, south, east, north


@router.get("/status")
def status(request: Request) -> dict:
    with _metadata(request) as conn:
        ready = db.spatial_ready(conn)
        version = conn.execute(
            "SELECT extversion FROM pg_extension WHERE extname='postgis'"
        ).fetchone()
        return {
            "status": "ready" if ready else "postgis_required",
            "postgis_version": version["extversion"] if version else None,
            "feature_limit": MAX_RESULTS,
        }


def _criteria(
    property_type: PropertyType | None = None,
    quality: Disposition | Literal["all"] = "accepted",
    accuracy: Annotated[str | None, Query(max_length=80)] = None,
    region: Annotated[str | None, Query(max_length=160)] = None,
    currency: Annotated[str | None, Query(pattern=r"^[A-Z]{3}$")] = None,
    min_price: Annotated[float | None, Query(ge=0, le=10**12)] = None,
    max_price: Annotated[float | None, Query(ge=0, le=10**12)] = None,
    min_area: Annotated[float | None, Query(ge=0, le=10**9)] = None,
    max_area: Annotated[float | None, Query(ge=0, le=10**9)] = None,
    min_building_area: Annotated[float | None, Query(ge=0, le=10**9)] = None,
    max_building_area: Annotated[float | None, Query(ge=0, le=10**9)] = None,
    min_land_area: Annotated[float | None, Query(ge=0, le=10**9)] = None,
    max_land_area: Annotated[float | None, Query(ge=0, le=10**9)] = None,
) -> tuple[str, list]:
    clauses = []
    values = []
    for column, value in (
        ("property_type", property_type),
        ("quality", None if quality == "all" else quality),
        ("accuracy", accuracy),
        ("region", region),
        ("currency", currency),
    ):
        if value is not None:
            clauses.append(f"{column}=%s")
            values.append(value)
    for column, low, high in (
        ("price", min_price, max_price),
        ("area_m2", min_area, max_area),
        ("building_area_m2", min_building_area, max_building_area),
        ("land_area_m2", min_land_area, max_land_area),
    ):
        if low is not None and high is not None and low > high:
            raise _problem(
                422,
                "invalid_filter_range",
                "The lower bound must not exceed the upper bound.",
            )
        for operator, value in ((">=", low), ("<=", high)):
            if value is not None:
                clauses.append(f"{column}{operator}%s")
                values.append(value)
    if (min_area is not None or max_area is not None) and property_type is None:
        raise _problem(
            422,
            "gis_area_type_required",
            "Select a segment to filter its primary area.",
        )
    return " AND ".join(clauses) or "true", values


@router.get("/datasets/{version_id}/features")
def features(
    request: Request,
    version_id: UUID,
    filters: Annotated[tuple[str, list], Depends(_criteria)],
    bbox: Annotated[str, Query(max_length=110)] = "-180,-90,180,90",
    geometry_type: GeometryKind | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_RESULTS)] = MAX_RESULTS,
    after_row: Annotated[int, Query(ge=0, le=MAX_ROWS)] = 0,
) -> dict:
    bounds = _bbox(bbox)
    condition, values = filters
    started = perf_counter()
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        _project(conn, request, version)
        condition = f"dataset_version_id=%s AND {condition}"
        params = [version_id, *values]
        breakdown = {
            row["spatial_status"]: row["count"]
            for row in conn.execute(
                f"SELECT spatial_status,count(*) FROM reip.gis_listing WHERE {condition} GROUP BY spatial_status",
                params,
            )
        }
        matches = 0
        rows = []
        if geometry_type in (None, "Point"):
            condition += " AND geom IS NOT NULL AND geom && public.ST_MakeEnvelope(%s,%s,%s,%s,4326)"
            params.extend(bounds)
            matches = conn.execute(
                f"SELECT count(*) AS count FROM reip.gis_listing WHERE {condition}",
                params,
            ).fetchone()["count"]
            rows = conn.execute(
                f"""SELECT source_row,property_type,quality,price,currency,area_m2,building_area_m2,land_area_m2,
                    region,address,observed_at,accuracy,spatial_status,source_reference,geometry_version,
                    public.ST_AsGeoJSON(geom,9,0)::jsonb AS geometry
                FROM reip.gis_listing WHERE {condition} AND source_row>%s ORDER BY source_row LIMIT %s""",
                [*params, after_row, limit + 1],
            ).fetchall()
        options = conn.execute(
            """SELECT array_agg(DISTINCT region ORDER BY region) FILTER(WHERE region IS NOT NULL) AS regions,
            array_agg(DISTINCT accuracy ORDER BY accuracy) AS accuracies FROM reip.gis_listing WHERE dataset_version_id=%s""",
            (version_id,),
        ).fetchone()
    return {
        "type": "FeatureCollection",
        "features": [_feature(row) for row in rows[:limit]],
        "matching": sum(breakdown.values()),
        "in_view": matches,
        "displayed": min(limit, len(rows)),
        "unmapped": sum(v for k, v in breakdown.items() if k != "listing_reported"),
        "validation": breakdown,
        "next_after_row": rows[limit - 1]["source_row"] if len(rows) > limit else None,
        "regions": options["regions"] or [],
        "accuracies": options["accuracies"] or [],
        "elapsed_ms": round((perf_counter() - started) * 1000, 2),
    }


def _feature(row: dict) -> dict:
    properties = dict(row)
    geometry = properties.pop("geometry")
    return {"type": "Feature", "geometry": geometry, "properties": properties}


@router.get("/datasets/{version_id}/layers")
def layers(request: Request, version_id: UUID) -> dict:
    with _metadata(request) as conn:
        _admitted(conn, version_id)
        rows = conn.execute(
            """
            SELECT l.id,l.name,l.version,l.category,l.source_reference,l.observed_on,l.accuracy,
                   l.license_note,l.synthetic,l.verification_status,l.revoked_at,l.source_sha256,
                   l.coverage_bounds,l.complete_coverage,l.infrastructure_types,
                   'EPSG:4326' AS crs,
                   CASE WHEN l.revoked_at IS NULL THEN 'admitted' ELSE 'revoked' END AS permission_status,
                   CASE WHEN l.revoked_at IS NULL THEN x.bounds END AS bounds,
                   x.object_count,x.geometry_types
            FROM reip.gis_layer l CROSS JOIN LATERAL (
                SELECT count(*) AS object_count,
                       array_agg(DISTINCT geometry_kind ORDER BY geometry_kind) AS geometry_types,
                       ARRAY[public.ST_XMin(public.ST_Extent(geom)),public.ST_YMin(public.ST_Extent(geom)),
                             public.ST_XMax(public.ST_Extent(geom)),public.ST_YMax(public.ST_Extent(geom))] AS bounds
                FROM reip.gis_feature WHERE layer_id=l.id
            ) x
            WHERE l.dataset_version_id=%s AND l.allow_local ORDER BY l.name,l.version DESC
        """,
            (version_id,),
        ).fetchall()
    return {"items": rows}


@router.post("/datasets/{version_id}/layers/{layer_id}/revoke")
def revoke_layer(request: Request, version_id: UUID, layer_id: UUID) -> dict:
    with _metadata(request) as conn:
        _admitted(conn, version_id)
        result = conn.execute(
            """
            UPDATE reip.gis_layer SET revoked_at=coalesce(revoked_at,now())
            WHERE dataset_version_id=%s AND id=%s RETURNING id,revoked_at
            """,
            (version_id, layer_id),
        ).fetchone()
        if not result:
            raise _problem(404, "gis_layer_not_found", "The layer is unavailable.")
    return result


def _write_layer(request: Request, version_id: UUID, body: LayerCommand) -> dict:
    if body.observed_on and body.observed_on > date.today():
        raise _problem(422, "gis_invalid_layer_date", "Use an actual observation date.")
    try:
        entries = validate_feature_collection(
            body.document, cadastral=body.category == "cadastral"
        )
        declared = set(body.infrastructure_types)
        inferred = {
            entry["infrastructure_type"]
            for entry in entries
            if entry["infrastructure_type"]
        }
        if (
            declared - set(INFRASTRUCTURE_TYPES)
            or body.complete_coverage
            and (not body.coverage_bounds or not (declared or inferred))
            or body.category == "cadastral"
            and (declared or inferred)
        ):
            raise GeometryError("invalid_infrastructure_coverage")
        if body.coverage_bounds:
            _bbox(",".join(map(str, body.coverage_bounds)))
        if body.category == "cadastral":
            if not body.observed_on:
                raise GeometryError("cadastral_observation_date_required")
            numbers = set()
            for entry in entries:
                try:
                    attrs = CadastralAttributes.model_validate(entry["cadastral"])
                except ValidationError:
                    raise GeometryError(
                        "invalid_cadastral_metadata", entry["ordinal"]
                    ) from None
                number = cadastral_number(attrs.number)
                if (
                    not number
                    or number in numbers
                    or any(
                        isinstance(value, str) and "\0" in value
                        for value in attrs.model_dump().values()
                    )
                ):
                    raise GeometryError(
                        "invalid_or_duplicate_cadastral_number", entry["ordinal"]
                    )
                numbers.add(number)
                entry["cadastral"] = {**attrs.model_dump(), "number": number}
        if any(
            "\0" in text
            for text in (
                body.name,
                body.source_reference,
                body.license_note,
                body.accuracy,
            )
        ):
            raise GeometryError("invalid_feature_metadata")
    except GeometryError as exc:
        raise _problem(
            422,
            exc.code,
            f"Layer validation failed at feature {exc.ordinal or 'collection'}.",
        ) from None
    digest_fields = {"name"}
    if body.category == "analytical":
        digest_fields.add("category")
    if not (
        body.coverage_bounds or body.complete_coverage or body.infrastructure_types
    ):
        digest_fields.update(
            {"coverage_bounds", "complete_coverage", "infrastructure_types"}
        )
    digest = hashlib.sha256(
        body.model_dump_json(exclude=digest_fields).encode()
    ).hexdigest()
    with _metadata(request) as conn:
        version = _admitted(conn, version_id, importing=True)
        synthetic_dataset = version["dataset_class"] == "synthetic"
        if body.synthetic != synthetic_dataset or (
            not body.synthetic and not body.observed_on
        ):
            raise _problem(
                403,
                "gis_layer_admission",
                "Confirm a matching local data class and actual observation date.",
            )
        _project(conn, request, version)
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,82450702))",
            (str(version_id),),
        )
        existing = conn.execute(
            "SELECT id,version,revoked_at FROM reip.gis_layer WHERE dataset_version_id=%s AND name=%s AND source_sha256=%s",
            (version_id, body.name, digest),
        ).fetchone()
        if existing:
            if existing["revoked_at"]:
                raise _problem(
                    409, "gis_layer_revoked", "This source version was revoked."
                )
            return {
                "id": existing["id"],
                "version": existing["version"],
                "reused": True,
                "count": len(entries),
            }
        count = conn.execute(
            "SELECT count(*) AS total FROM reip.gis_layer WHERE dataset_version_id=%s",
            (version_id,),
        ).fetchone()["total"]
        if count >= MAX_LAYERS:
            raise _problem(
                409,
                "gis_layer_limit",
                "The layer limit for this version has been reached.",
            )
        source_rows = {x["source_row"] for x in entries if x["source_row"] is not None}
        kinds = {
            x["source_row"]: x["property_type"]
            for x in conn.execute(
                "SELECT source_row,property_type FROM reip.gis_listing WHERE dataset_version_id=%s AND source_row=ANY(%s)",
                (version_id, list(source_rows)),
            )
        }
        if source_rows != set(kinds) or any(
            x["source_row"] is not None
            and x["role"] in {"parcel", "building"}
            and kinds.get(x["source_row"])
            != ("land_parcel" if x["role"] == "parcel" else "residential_house")
            for x in entries
        ):
            raise _problem(
                422,
                "gis_invalid_listing_reference",
                "A feature refers to an incompatible record in this version.",
            )
        validation = conn.execute(
            """
            WITH shapes AS (SELECT ordinal,public.ST_SetSRID(public.ST_GeomFromGeoJSON(geometry),4326) AS geom
                FROM jsonb_to_recordset(%s) r(ordinal integer,geometry jsonb))
            SELECT ordinal,NOT public.ST_IsEmpty(geom) AND public.ST_IsValid(geom,0) AS valid,
                public.ST_AsEWKB(public.ST_Normalize(geom)) AS fingerprint FROM shapes
        """,
            (Jsonb(entries),),
        ).fetchall()
        if any(not row["valid"] for row in validation):
            raise _problem(
                422,
                "gis_invalid_topology",
                "A geometry is empty, self-intersecting or otherwise invalid.",
            )
        fingerprints = Counter(bytes(row["fingerprint"]) for row in validation)
        if any(count > 1 for count in fingerprints.values()):
            raise _problem(
                422,
                "gis_duplicate_geometry",
                "A layer repeats the same normalized geometry.",
            )
        layer = conn.execute(
            """
            INSERT INTO reip.gis_layer(dataset_version_id,name,version,source_reference,source_sha256,observed_on,accuracy,license_note,allow_local,synthetic,category,verification_status,coverage_bounds,complete_coverage,infrastructure_types)
            SELECT %s,%s,coalesce(max(version),0)+1,%s,%s,%s,%s,%s,true,%s,%s,%s,%s,%s,%s FROM reip.gis_layer WHERE dataset_version_id=%s AND name=%s
            RETURNING id,version
        """,
            (
                version_id,
                body.name,
                body.source_reference,
                digest,
                body.observed_on,
                body.accuracy,
                body.license_note,
                body.synthetic,
                body.category,
                "geometry_validated" if body.synthetic else "requires_external_review",
                list(body.coverage_bounds) if body.coverage_bounds else None,
                body.complete_coverage,
                sorted(declared | inferred),
                version_id,
                body.name,
            ),
        ).fetchone()
        conn.execute(
            """
            INSERT INTO reip.gis_feature(layer_id,ordinal,label,source_row,geometry_kind,geometry_role,spatial_status,geometry_version,geom,original_geometry,cadastral_attributes,infrastructure_type)
            SELECT %s,ordinal,label,source_row,kind,role,CASE WHEN role='cadastral' THEN 'requires_verification' ELSE 'source_supplied' END,%s,
              public.ST_SetSRID(public.ST_GeomFromGeoJSON(geometry),4326),geometry,cadastral,infrastructure_type
            FROM jsonb_to_recordset(%s) r(ordinal integer,label text,source_row bigint,kind text,role text,geometry jsonb,cadastral jsonb,infrastructure_type text)
        """,
            (layer["id"], layer["version"], Jsonb(entries)),
        )
    return {**layer, "reused": False, "count": len(entries)}


@router.post("/datasets/{version_id}/layers", status_code=201)
async def import_layer(request: Request, version_id: UUID) -> dict:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip()
        != "application/json"
    ):
        raise _problem(
            415, "gis_json_required", "Upload a local GeoJSON document as JSON."
        )
    buffer = bytearray()
    async for chunk in request.stream():
        if len(buffer) + len(chunk) > MAX_UPLOAD:
            raise _problem(
                413, "gis_layer_too_large", "Layer and metadata must fit within 1 MiB."
            )
        buffer.extend(chunk)
    try:
        body = LayerCommand.model_validate_json(buffer)
    except ValidationError:
        raise _problem(
            422, "gis_invalid_layer", "Review the local layer metadata and permissions."
        ) from None
    return await run_in_threadpool(_write_layer, request, version_id, body)


@router.get("/datasets/{version_id}/layers/{layer_id}/features")
def layer_features(
    request: Request,
    version_id: UUID,
    layer_id: UUID,
    filters: Annotated[tuple[str, list], Depends(_criteria)],
    bbox: Annotated[str, Query(max_length=110)] = "-180,-90,180,90",
    geometry_type: GeometryKind | None = None,
) -> dict:
    bounds = _bbox(bbox)
    condition, values = filters
    with _metadata(request) as conn:
        _admitted(conn, version_id)
        layer = conn.execute(
            """
            SELECT id,source_reference,accuracy,observed_on FROM reip.gis_layer WHERE dataset_version_id=%s AND id=%s AND allow_local AND revoked_at IS NULL FOR SHARE
        """,
            (version_id, layer_id),
        ).fetchone()
        if not layer:
            raise _problem(
                404,
                "gis_layer_not_found",
                "The layer is unavailable for this dataset version.",
            )
        rows = conn.execute(
            f"""
            WITH listing AS (SELECT * FROM reip.gis_listing WHERE dataset_version_id=%s AND {condition})
            SELECT f.ordinal,f.label,f.source_row,f.geometry_kind,f.geometry_role,f.spatial_status,f.geometry_version,f.cadastral_attributes,f.infrastructure_type,
                p.property_type,p.price,p.currency,p.area_m2,p.building_area_m2,p.land_area_m2,p.address,p.region,p.quality,
                public.ST_AsGeoJSON(f.geom,9,0)::jsonb AS geometry,
                CASE WHEN f.geometry_kind IN ('Polygon','MultiPolygon') THEN public.ST_Area(f.geom::public.geography) END AS geometry_area_m2
            FROM reip.gis_feature f LEFT JOIN listing p ON p.source_row=f.source_row
            WHERE f.layer_id=%s AND (f.source_row IS NULL OR p.source_row IS NOT NULL) AND (%s::text IS NULL OR f.geometry_kind=%s)
                AND f.geom && public.ST_MakeEnvelope(%s,%s,%s,%s,4326) AND public.ST_Intersects(f.geom,public.ST_MakeEnvelope(%s,%s,%s,%s,4326))
            ORDER BY ordinal LIMIT %s
        """,
            (
                version_id,
                *values,
                layer_id,
                geometry_type,
                geometry_type,
                *bounds,
                *bounds,
                MAX_FEATURES_FOR_LAYER,
            ),
        ).fetchall()
    return {
        "type": "FeatureCollection",
        "features": [
            _feature(
                {
                    **row,
                    "layer_id": str(layer_id),
                    "source_reference": layer["source_reference"],
                    "accuracy": layer["accuracy"],
                    "observed_at": layer["observed_on"],
                }
            )
            for row in rows
        ],
    }


MAX_FEATURES_FOR_LAYER = 250
