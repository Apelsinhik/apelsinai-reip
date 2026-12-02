"""Versioned equal-area aggregation of the entire admitted listing population."""

from datetime import date
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from .gis import _admitted, _bbox, _criteria, _project
from .research import _metadata, _problem

CELLS_LIMIT = 400
router = APIRouter(prefix="/api/v1/research/gis/v1", tags=["GIS v1"])
PATH = "/datasets/{version_id}/heatmap"
METRICS = {
    "total_price": "price",
    "apartment_m2": "price / nullif(area_m2,0)",
    "building_m2": "price / nullif(building_area_m2,0)",
    "land_sotka": "100 * price / nullif(land_area_m2,0)",
}
PER_UNIT = {
    "apartment_m2": "apartment",
    "building_m2": "residential_house",
    "land_sotka": "land_parcel",
}


def _metric(mode, metric, segment, currency):
    if mode == "density":
        return "NULL::double precision"
    if not segment or segment == "unknown" or not currency:
        raise _problem(
            422,
            "heatmap_price_segment",
            "Price mode requires one property segment and currency.",
        )
    if metric in PER_UNIT and PER_UNIT[metric] != segment:
        raise _problem(
            422,
            "heatmap_price_metric",
            "The selected denominator does not belong to this segment.",
        )
    return f"CASE WHEN price>0 THEN {METRICS[metric]} END"


@router.get(PATH)
def heatmap(
    request: Request,
    version_id: UUID,
    filters: Annotated[tuple[str, list], Depends(_criteria)],
    bbox: Annotated[str, Query(max_length=110)] = "-180,-90,180,90",
    mode: Literal["density", "price"] = "density",
    metric: Literal[
        "total_price", "apartment_m2", "building_m2", "land_sotka"
    ] = "total_price",
    property_type: Literal["apartment", "residential_house", "land_parcel", "unknown"]
    | None = None,
    currency: Annotated[str | None, Query(pattern=r"^[A-Z]{3}$")] = None,
    cell_m: Annotated[int, Query(ge=100, le=100000)] = 1000,
    min_sample: Annotated[int, Query(ge=2, le=100)] = 5,
    from_date: date | None = None,
    to_date: date | None = None,
    cell_x: Annotated[int | None, Query(ge=-180000, le=180000)] = None,
    cell_y: Annotated[int | None, Query(ge=-90000, le=90000)] = None,
    after_row: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict:
    started = perf_counter()
    bounds = _bbox(bbox)
    value = _metric(mode, metric, property_type, currency)
    if from_date and to_date and from_date > to_date:
        raise _problem(422, "heatmap_invalid_period", "Use a chronological date range.")
    if (cell_x is None) != (cell_y is None):
        raise _problem(422, "heatmap_cell_required", "Supply both grid indices.")
    condition, params = filters
    # _criteria uses a fixed vocabulary and bound values. The denominator comes from METRICS.
    base = f"""
        WITH selected AS (
           SELECT *, ({value}) AS value FROM reip.gis_listing
           WHERE dataset_version_id=%s AND {condition}
              AND (%s::date IS NULL OR observation_date>=%s::date)
              AND (%s::date IS NULL OR observation_date<=%s::date)
        ), eligible AS (
           SELECT *, public.ST_Transform(geom,6933) AS projected FROM selected
           WHERE NOT is_duplicate AND geom IS NOT NULL AND abs(public.ST_Y(geom))<85.99
        ), indexed AS (
           SELECT *, floor(public.ST_X(projected)/%s)::integer AS x,
                     floor(public.ST_Y(projected)/%s)::integer AS y FROM eligible
        )
    """
    arguments = (
        version_id,
        *params,
        from_date,
        from_date,
        to_date,
        to_date,
        cell_m,
        cell_m,
    )
    with _metadata(request) as conn:
        version = _admitted(conn, version_id)
        if (
            mode == "price"
            and version["dataset_class"] == "user_local"
            and min_sample < 5
        ):
            raise _problem(
                422,
                "heatmap_private_minimum",
                "Local user data requires at least five priced observations per cell.",
            )
        _project(conn, request, version)
        if cell_x is not None:
            return _cell_rows(
                conn,
                base,
                arguments,
                cell_x,
                cell_y,
                after_row,
                mode,
                min_sample,
                cell_m,
            )
        summary = conn.execute(
            base
            + """
            SELECT (SELECT count(*) FROM reip.gis_listing WHERE dataset_version_id=%s) AS source_rows,
              (SELECT count(*) FROM selected) AS filtered_rows,
              (SELECT count(*) FROM selected WHERE is_duplicate) AS duplicate_rows,
              count(*) AS mapped, count(DISTINCT source_listing_id) AS identified_listings,
              count(*) FILTER(WHERE source_listing_id IS NULL) AS without_listing_id,
              min(observation_date) AS period_from,max(observation_date) AS period_to,
              count(*) FILTER(WHERE value IS NOT NULL) AS valid_values
            FROM indexed
            """,
            (*arguments, version_id),
        ).fetchone()
        cells = conn.execute(
            base
            + """
            , cells AS (
              SELECT x,y,count(*) AS observations,count(value) AS valid_values,
                count(DISTINCT source_listing_id) AS identified_listings,
                count(*) FILTER(WHERE source_listing_id IS NULL) AS without_listing_id,
                min(observation_date) AS period_from,max(observation_date) AS period_to,
                avg(value) AS mean,min(value) AS minimum,max(value) AS maximum,
                percentile_cont(0.5) WITHIN GROUP(ORDER BY value) AS median,
                percentile_cont(0.25) WITHIN GROUP(ORDER BY value) AS q1,
                percentile_cont(0.75) WITHIN GROUP(ORDER BY value) AS q3
              FROM indexed GROUP BY x,y
            ), extent AS (
              SELECT public.ST_Transform(public.ST_SetSRID(public.ST_MakeEnvelope(
                -179.999999999,-85.99,179.999999999,85.99),4326),6933) AS geom
            ), squares AS (
              SELECT c.*,public.ST_Intersection(e.geom,public.ST_MakeEnvelope(
                 x*%s::double precision,y*%s::double precision,
                 (x+1)*%s::double precision,(y+1)*%s::double precision,6933)) AS square
              FROM cells c CROSS JOIN extent e
            ), shapes AS (
              SELECT *,public.ST_Transform(square,4326) AS geom,public.ST_Area(square) AS area_m2
              FROM squares
            )
            SELECT x,y,area_m2,observations,valid_values,identified_listings,without_listing_id,period_from,period_to,
              CASE WHEN valid_values>=%s THEN mean END AS mean,
              CASE WHEN valid_values>=%s THEN minimum END AS minimum,
              CASE WHEN valid_values>=%s THEN maximum END AS maximum,
              CASE WHEN valid_values>=%s THEN median END AS median,
              CASE WHEN valid_values>=greatest(%s,4) THEN q1 END AS q1,
              CASE WHEN valid_values>=greatest(%s,4) THEN q3 END AS q3,
              public.ST_AsGeoJSON(geom,8,0)::jsonb AS geometry,count(*) OVER() AS in_view
            FROM shapes WHERE geom && public.ST_MakeEnvelope(%s,%s,%s,%s,4326)
            ORDER BY y,x LIMIT %s
            """,
            (*arguments, *(cell_m,) * 4, *(min_sample,) * 6, *bounds, CELLS_LIMIT),
        ).fetchall()
    features = []
    for row in cells:
        geom = row.pop("geometry")
        total_cells = row.pop("in_view")
        row["cell_id"] = f"{row['x']}:{row['y']}"
        row["observations_per_km2"] = row["observations"] * 1_000_000 / row["area_m2"]
        row["sample_status"] = (
            "insufficient"
            if mode == "price" and row["valid_values"] < min_sample
            else "complete"
        )
        features.append({"type": "Feature", "geometry": geom, "properties": row})
    in_view = total_cells if features else 0
    summary["excluded_by_spatial_validation"] = (
        summary["filtered_rows"] - summary["mapped"] - summary["duplicate_rows"]
    )
    return {
        "type": "FeatureCollection",
        "features": features,
        "summary": summary,
        "source": version["source_name"],
        "source_sha256": version["source_sha256"],
        "parameters": {
            "method": "equal-area-square-v1",
            "crs": "EPSG:6933",
            "cell_m": cell_m,
            "min_sample": min_sample,
            "mode": mode,
            "metric": metric,
            "currency": currency,
            "property_type": property_type,
            "bbox": bbox,
            "from_date": from_date,
            "to_date": to_date,
        },
        "cells_in_view": in_view,
        "cells_displayed": len(features),
        "map_truncated": in_view > len(features),
        "projection_complete": True,
        "elapsed_ms": round((perf_counter() - started) * 1000, 2),
    }


def _cell_rows(conn, base, arguments, x, y, after, mode, minimum, size):
    where = "x=%s AND y=%s"
    stats = conn.execute(
        base
        + f"SELECT count(*) AS total,count(value) AS valid_values FROM indexed WHERE {where}",
        (*arguments, x, y),
    ).fetchone()
    if mode == "price" and stats["valid_values"] < minimum:
        return {
            **stats,
            "sample_status": "insufficient",
            "items": [],
            "next_after_row": None,
        }
    rows = conn.execute(
        base
        + f"""
       SELECT source_row,source_listing_id,property_type,observation_date FROM indexed
       WHERE {where} AND source_row>%s ORDER BY source_row LIMIT 101
       """,
        (*arguments, x, y, after),
    ).fetchall()
    return {
        **stats,
        "sample_status": "complete",
        "items": rows[:100],
        "next_after_row": rows[99]["source_row"] if len(rows) > 100 else None,
        "cell_m": size,
    }
