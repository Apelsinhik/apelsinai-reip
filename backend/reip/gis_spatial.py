"""Local spatial selection, infrastructure coverage and feature provenance."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .gis import _admitted, _bbox, _criteria, _project
from .gis_geometry import GeometryError, validate_feature_collection, validate_position
from .research import _metadata, _problem

router = APIRouter(prefix="/api/v1/research/gis/v1", tags=["Spatial analytics"])
PATH = "/datasets/{version_id}/spatial"
KNOWN_KINDS = (
    "metro",
    "rail",
    "stop",
    "school",
    "kindergarten",
    "healthcare",
    "shop",
    "road",
    "park",
    "water",
)
POSITION = tuple[float, float]
RING = Annotated[list[POSITION], Field(min_length=4, max_length=1000)]


class LocalSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    layer_ids: list[UUID] = Field(default_factory=list, max_length=12)


class Anchor(LocalSelection):
    center: POSITION | None = None
    source_row: int | None = Field(default=None, ge=1, le=10_000)
    radius_m: int = Field(default=1000, ge=25, le=10_000)


class Selection(Anchor):
    mode: Literal["rectangle", "polygon", "circle", "administrative"]
    bbox: str | None = Field(default=None, max_length=110)
    rings: list[RING] | None = Field(default=None, max_length=12)
    admin_layer_id: UUID | None = None
    admin_ordinal: int | None = Field(default=None, ge=1, le=250)
    after_row: int = Field(default=0, ge=0, le=10_000)


def _point(conn, version_id, body):
    if (body.center is None) == (body.source_row is None):
        raise _problem(
            422, "spatial_anchor_required", "Select one map position or listing."
        )
    if body.source_row is not None:
        source = conn.execute(
            """
            SELECT source_row,property_type,currency,public.ST_AsGeoJSON(geom)::jsonb AS geo
            FROM reip.gis_listing WHERE dataset_version_id=%s AND source_row=%s
            """,
            (version_id, body.source_row),
        ).fetchone()
        if not source:
            raise _problem(
                404,
                "spatial_listing_not_found",
                "The listing does not exist in this dataset version.",
            )
        return source
    try:
        validate_position(list(body.center))
    except GeometryError as error:
        raise _problem(
            422, error.code, "Use longitude and latitude in WGS84."
        ) from None
    return {
        "source_row": None,
        "property_type": None,
        "currency": None,
        "geo": {"type": "Point", "coordinates": body.center},
    }


def _layers(conn, version_id, identities):
    ids = list(dict.fromkeys(identities))
    if not ids:
        return []
    rows = conn.execute(
        """
        SELECT id,name,category,version,source_reference,observed_on,source_sha256,synthetic,
            coverage_bounds,complete_coverage,infrastructure_types
        FROM reip.gis_layer WHERE dataset_version_id=%s AND id=ANY(%s)
           AND allow_local AND revoked_at IS NULL ORDER BY id FOR SHARE
        """,
        (version_id, ids),
    ).fetchall()
    if len(rows) != len(ids):
        raise _problem(
            403,
            "spatial_layer_not_permitted",
            "Use active local layers of the current version.",
        )
    return rows


def _export_allowed(conn, version, layers):
    if any(not layer["synthetic"] for layer in layers):
        return False
    if version["dataset_class"] == "synthetic":
        return True
    allowed = conn.execute(
        "SELECT allow_export FROM reip.source_permission WHERE id=%s",
        (version["permission_id"],),
    ).fetchone()
    return bool(allowed and allowed["allow_export"])


def _metadata_layer(key, layers):
    return {
        k: str(layers[key][k]) if layers[key][k] is not None else None
        for k in (
            "id",
            "name",
            "version",
            "source_reference",
            "observed_on",
            "source_sha256",
        )
    }


def _polygon(conn, version_id, body):
    if body.mode == "administrative":
        if not body.admin_layer_id or not body.admin_ordinal:
            raise _problem(
                422,
                "spatial_admin_required",
                "Select a geometry from an administrative layer.",
            )
        layer = _layers(conn, version_id, [body.admin_layer_id])[0]
        if layer["category"] != "administrative":
            raise _problem(
                422,
                "spatial_admin_required",
                "The selected layer is not administrative.",
            )
        data = conn.execute(
            """SELECT public.ST_AsGeoJSON(geom,9,0)::jsonb AS geo FROM reip.gis_feature
               WHERE layer_id=%s AND ordinal=%s AND geometry_kind IN ('Polygon','MultiPolygon')""",
            (body.admin_layer_id, body.admin_ordinal),
        ).fetchone()
        if data:
            return data["geo"]
        raise _problem(
            404, "spatial_admin_required", "The administrative boundary is unavailable."
        )
    if body.mode == "rectangle" and body.bbox:
        w, s, e, n = _bbox(body.bbox)
        return {
            "type": "Polygon",
            "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
        }
    if body.mode != "polygon" or not body.rings:
        raise _problem(
            422, "spatial_geometry_required", "Supply the selected boundary."
        )
    document = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[list(p) for p in ring] for ring in body.rings],
                },
            }
        ],
    }
    try:
        geo = validate_feature_collection(document)[0]["geometry"]
    except GeometryError as error:
        raise _problem(422, error.code, "The selection polygon is invalid.") from None
    check = conn.execute(
        "SELECT public.ST_IsValid(public.ST_GeomFromGeoJSON(%s),0) AS valid",
        (Jsonb(geo),),
    ).fetchone()
    if not check["valid"]:
        raise _problem(422, "gis_invalid_topology", "The selection polygon is invalid.")
    return geo


@router.post(PATH + "/selection")
def selection(
    request: Request,
    version_id: UUID,
    body: Selection,
    filters: Annotated[tuple[str, list], Depends(_criteria)],
) -> dict:
    condition, params = filters
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        _project(conn, request, version)
        layer_ids = list(body.layer_ids)
        if body.mode == "administrative" and body.admin_layer_id:
            layer_ids.append(body.admin_layer_id)
        sources = _layers(conn, version_id, layer_ids)
        if body.mode == "circle":
            center = _point(conn, version_id, body)
            if not center["geo"]:
                raise _problem(
                    422,
                    "spatial_anchor_unmapped",
                    "The chosen listing has no usable coordinates.",
                )
            shape = conn.execute(
                "SELECT public.ST_AsGeoJSON(public.ST_Buffer(public.ST_GeomFromGeoJSON(%s)::public.geography,%s)::public.geometry,8,0)::jsonb AS geo",
                (Jsonb(center["geo"]), body.radius_m),
            ).fetchone()["geo"]
            predicate = "public.ST_DWithin(g.geom::public.geography,public.ST_GeomFromGeoJSON(%s)::public.geography,%s)"
            arguments = [Jsonb(center["geo"]), body.radius_m]
        else:
            shape = _polygon(conn, version_id, body)
            predicate = "public.ST_Covers(public.ST_GeomFromGeoJSON(%s),g.geom)"
            arguments = [Jsonb(shape)]
        base = f"""
          WITH filtered AS (SELECT * FROM reip.gis_listing WHERE dataset_version_id=%s AND {condition}),
          selected AS (SELECT * FROM filtered g WHERE g.geom IS NOT NULL AND {predicate})
        """
        values = (version_id, *params, *arguments)
        export_allowed = _export_allowed(conn, version, sources)
        quality = conn.execute(
            base
            + """
            SELECT (SELECT count(*) FROM filtered) AS filtered,
                   (SELECT count(*) FROM filtered WHERE geom IS NULL) AS unmapped,
                   count(*) AS selected, count(*) FILTER(WHERE NOT is_duplicate AND quality='accepted') AS valid,
                   count(*) FILTER(WHERE is_duplicate) AS duplicates
            FROM selected
        """,
            values,
        ).fetchone()
        segments = conn.execute(
            base
            + """
            , comparable AS (
              SELECT *, CASE property_type WHEN 'apartment' THEN price/nullif(area_m2,0)
                 WHEN 'residential_house' THEN price/nullif(building_area_m2,0)
                 WHEN 'land_parcel' THEN 100*price/nullif(land_area_m2,0) END AS unit_price
              FROM selected WHERE NOT is_duplicate AND quality='accepted' AND price>0
                AND currency IS NOT NULL AND property_type<>'unknown'
            )
            SELECT s.property_type,s.currency,count(*) AS selected,count(*) FILTER(WHERE NOT is_duplicate AND quality='accepted') AS valid,
                (SELECT count(*) FROM comparable c WHERE c.property_type=s.property_type AND c.currency=s.currency) AS priced,
                (SELECT count(unit_price) FROM comparable c WHERE c.property_type=s.property_type AND c.currency=s.currency) AS priced_per_unit,
                (SELECT jsonb_build_object('mean',avg(price),'median',percentile_cont(0.5) WITHIN GROUP(ORDER BY price),
                    'min',min(price),'max',max(price),'mean_per_unit',avg(unit_price),
                    'median_per_unit',percentile_cont(0.5) WITHIN GROUP(ORDER BY unit_price))
                 FROM comparable c WHERE c.property_type=s.property_type AND c.currency=s.currency) AS price
            FROM selected s GROUP BY s.property_type,s.currency ORDER BY s.property_type,s.currency
        """,
            values,
        ).fetchall()
        if version["dataset_class"] == "user_local":
            for segment in segments:
                if segment["priced"] < 5:
                    segment["price"] = None
                elif segment["priced_per_unit"] < 5:
                    segment["price"]["mean_per_unit"] = None
                    segment["price"]["median_per_unit"] = None
        rows = conn.execute(
            base
            + """
            SELECT source_row,property_type,currency,price,area_m2,quality FROM selected
            WHERE source_row>%s ORDER BY source_row LIMIT 101
        """,
            (*values, body.after_row),
        ).fetchall()
        intersections = (
            conn.execute(
                """
            SELECT f.layer_id,f.infrastructure_type,count(*) AS intersecting FROM reip.gis_feature f
            WHERE f.layer_id=ANY(%s) AND f.infrastructure_type IS NOT NULL
                 AND public.ST_Intersects(f.geom,public.ST_GeomFromGeoJSON(%s))
            GROUP BY f.layer_id,f.infrastructure_type ORDER BY f.layer_id,f.infrastructure_type
            """,
                (body.layer_ids, Jsonb(shape)),
            ).fetchall()
            if sources
            else []
        )
    return {
        "geometry": shape,
        "mode": body.mode,
        "radius_m": body.radius_m if body.mode == "circle" else None,
        "method": "geography-spheroid" if body.mode == "circle" else "covers-wgs84",
        "counts": quality,
        "segments": segments,
        "items": rows[:100],
        "next_after_row": rows[99]["source_row"] if len(rows) > 100 else None,
        "infrastructure_intersections": intersections,
        "layer_sources": sources,
        "dataset_version": version_id,
        "projection_complete": True,
        "export_allowed": export_allowed,
    }


def _infrastructure(conn, center, layers, radius):
    if not center or not layers:
        return []
    return conn.execute(
        """
        WITH anchor AS (SELECT public.ST_GeomFromGeoJSON(%s) AS p)
        SELECT f.layer_id,f.infrastructure_type,f.label,f.ordinal,
             public.ST_Distance(f.geom::public.geography,a.p::public.geography) AS distance_m,
             public.ST_Covers(f.geom,a.p) AS contains,
             public.ST_DWithin(f.geom::public.geography,a.p::public.geography,%s) AS inside,
             public.ST_DWithin(f.geom::public.geography,a.p::public.geography,500) AS inside_500,
             public.ST_DWithin(f.geom::public.geography,a.p::public.geography,1000) AS inside_1000
        FROM reip.gis_feature f CROSS JOIN anchor a
        WHERE f.layer_id=ANY(%s) AND f.infrastructure_type IS NOT NULL
        ORDER BY distance_m,f.layer_id,f.ordinal
        """,
        (Jsonb(center), radius, [layer["id"] for layer in layers]),
    ).fetchall()


def _covers_buffer(conn, center, layer, radius):
    if not center or not layer["complete_coverage"]:
        return False
    return conn.execute(
        """
        SELECT public.ST_Covers(public.ST_MakeEnvelope(%s,%s,%s,%s,4326),
           public.ST_Buffer(public.ST_GeomFromGeoJSON(%s)::public.geography,%s)::public.geometry) AS covered
        """,
        (*layer["coverage_bounds"], Jsonb(center), radius),
    ).fetchone()["covered"]


def _catalogue(conn, version, source, layers, world, radius):
    now = datetime.now(UTC).isoformat()
    source_meta = {item["id"]: item for item in layers}
    geo = source["geo"]
    lookup = {}
    for kind in KNOWN_KINDS:
        candidates = [item for item in world if item["infrastructure_type"] == kind]
        declared = [layer for layer in layers if kind in layer["infrastructure_types"]]
        coverage = any(_covers_buffer(conn, geo, layer, radius) for layer in declared)
        nearest = candidates[0] if candidates else None
        count = sum(item["inside"] for item in candidates)
        lookup[kind] = {
            "nearest": nearest,
            "count": count if count or coverage else None,
            "status": "missing_anchor"
            if not geo
            else "covered"
            if coverage
            else "partial"
            if declared
            else "unknown_source",
            "layers": [_metadata_layer(layer["id"], source_meta) for layer in declared],
        }

    def feature(name, value, unit, method, provenance, status, parameters, limitations):
        return {
            "name": name,
            "value": value,
            "unit": unit,
            "method": method,
            "sources": provenance,
            "dataset_version": str(version["id"]),
            "calculated_at": now,
            "parameters": parameters,
            "quality": status,
            "limitations": limitations,
        }

    result = []
    for kind in ("metro", "school", "water"):
        item = lookup[kind]
        nearest = item["nearest"]
        result.append(
            feature(
                f"distance_to_{kind}_m",
                round(nearest["distance_m"], 2) if nearest else None,
                "m",
                "geography_spheroid_nearest_geometry",
                item["layers"],
                "observed_in_available_layer" if nearest else item["status"],
                {"infrastructure_type": kind},
                "Прямая до ближайшей точки геометрии среди подключённых объектов",
            )
        )
    for kind, key, size, label in (
        ("school", "inside_1000", 1000, "schools_within_1000m"),
        ("shop", "inside_500", 500, "shops_within_500m"),
    ):
        candidates = [item for item in world if item["infrastructure_type"] == kind]
        current = [layer for layer in layers if kind in layer["infrastructure_types"]]
        covered = any(_covers_buffer(conn, geo, layer, size) for layer in current)
        count = sum(item[key] for item in candidates)
        result.append(
            feature(
                label,
                count if count or covered else None,
                "objects",
                "geography_spheroid_within",
                lookup[kind]["layers"],
                "covered"
                if covered
                else "partial"
                if geo and current
                else lookup[kind]["status"],
                {"radius_m": size, "overlapping_layers": "count_occurrences"},
                "Пересекающиеся источники могут содержать повторные наблюдения",
            )
        )
    local = {"count": None, "priced": 0, "median": None}
    area = []
    if geo:
        local = conn.execute(
            """
            WITH local AS (SELECT property_type,currency,price FROM reip.gis_listing
              WHERE dataset_version_id=%s AND geom IS NOT NULL AND NOT is_duplicate AND quality='accepted'
                 AND (%s::bigint IS NULL OR source_row<>%s)
                 AND public.ST_DWithin(geom::public.geography,public.ST_GeomFromGeoJSON(%s)::public.geography,1000))
            SELECT count(*) AS count,
                count(*) FILTER(WHERE property_type=%s AND currency=%s AND price>0) AS priced,
                percentile_cont(0.5) WITHIN GROUP(ORDER BY price)
                  FILTER(WHERE property_type=%s AND currency=%s AND price>0) AS median FROM local
            """,
            (
                version["id"],
                source["source_row"],
                source["source_row"],
                Jsonb(geo),
                source["property_type"],
                source["currency"],
                source["property_type"],
                source["currency"],
            ),
        ).fetchone()
        area = (
            conn.execute(
                """
            SELECT f.layer_id,f.label FROM reip.gis_feature f JOIN reip.gis_layer l ON f.layer_id=l.id
            WHERE f.layer_id=ANY(%s) AND l.category='administrative' AND f.geometry_kind IN ('Polygon','MultiPolygon')
              AND f.label IS NOT NULL AND public.ST_Covers(f.geom,public.ST_GeomFromGeoJSON(%s))
            ORDER BY f.layer_id,f.ordinal
            """,
                ([layer["id"] for layer in layers], Jsonb(geo)),
            ).fetchall()
            if layers
            else []
        )
    provenance = [
        {
            "id": str(version["id"]),
            "source": version["source_name"],
            "sha256": version["source_sha256"],
        }
    ]
    result.append(
        feature(
            "listings_within_1000m",
            local["count"],
            "observations",
            "geography_spheroid_within",
            provenance,
            "available_projection" if geo else "missing_anchor",
            {"radius_m": 1000},
            "Допущенные наблюдения текущей версии без точных дублей и исходной строки",
        )
    )
    names = sorted({item["label"] for item in area})
    result.append(
        feature(
            "administrative_area",
            names[0] if len(names) == 1 else None,
            None,
            "covers_wgs84",
            [_metadata_layer(item["layer_id"], source_meta) for item in area],
            "observed"
            if len(names) == 1
            else "ambiguous"
            if names
            else "unknown_source"
            if geo
            else "missing_anchor",
            {},
            "Требуется датированная административная граница",
        )
    )
    enough = local["priced"] >= 5
    result.append(
        feature(
            "local_median_offer_price",
            local["median"] if enough else None,
            source["currency"],
            "median_same_type_currency_within_1000m",
            provenance,
            "observed"
            if enough
            else "missing_anchor"
            if not geo
            else "segment_required"
            if not source["property_type"]
            else "insufficient_sample",
            {
                "radius_m": 1000,
                "property_type": source["property_type"],
                "price_observations": local["priced"],
                "min_sample": 5,
            },
            "Медиана предложений, включая комплектацию объявления",
        )
    )
    return {
        "calculated_at": now,
        "features": result,
        "infrastructure": lookup,
        "source_row": source["source_row"],
        "anchor_wgs84": geo,
        "dataset_version": str(version["id"]),
        "method_version": "spatial-v1",
        "radius_m": radius,
    }


@router.post(PATH + "/features", status_code=201)
def derive(request: Request, version_id: UUID, body: Anchor) -> dict:
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        _project(conn, request, version)
        layers = _layers(conn, version_id, body.layer_ids)
        source = _point(conn, version_id, body)
        world = _infrastructure(conn, source["geo"], layers, body.radius_m)
        result = _catalogue(conn, version, source, layers, world, body.radius_m)
        result["export_allowed"] = _export_allowed(conn, version, layers)

        # Feature payload contains no database UUID or date objects.
        def stable(item):
            if isinstance(item, UUID):
                return str(item)
            raise TypeError(type(item).__name__)

        import json

        payload = json.loads(json.dumps(result, default=stable))
        saved = conn.execute(
            """
            INSERT INTO reip.gis_spatial_run(dataset_version_id,source_row,layer_ids,result)
            VALUES (%s,%s,%s,%s) RETURNING id
            """,
            (version_id, source["source_row"], body.layer_ids, Jsonb(payload)),
        ).fetchone()
    return {**payload, "run_id": str(saved["id"])}


@router.get(PATH + "/features/{run_id}")
def saved_features(request: Request, version_id: UUID, run_id: UUID) -> dict:
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        row = conn.execute(
            "SELECT layer_ids,result FROM reip.gis_spatial_run WHERE id=%s AND dataset_version_id=%s",
            (run_id, version_id),
        ).fetchone()
        if not row:
            raise _problem(
                404, "spatial_run_not_found", "This feature run is unavailable."
            )
        layers = _layers(conn, version_id, row["layer_ids"])
        export_allowed = _export_allowed(conn, version, layers)
    return {**row["result"], "run_id": str(run_id), "export_allowed": export_allowed}
