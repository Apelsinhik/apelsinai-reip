"""Local snapshot registration and temporal analytics over admitted dataset versions."""

import json
from collections import defaultdict
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import db
from .gis import _bbox
from .market_observation import (
    METHOD,
    aggregates,
    comparable_index,
    histories,
    listing_key,
    periods,
    price_history,
    summary,
    timestamp,
)
from .property_model import KnownType, document_ids
from .research import _metadata, _problem, _records, _version

router = APIRouter(prefix="/api/v1/research/monitoring", tags=["Market monitoring"])
MAX_POPULATION = 10_000
MAX_SNAPSHOTS = 60


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    coverage_key: str = Field(min_length=1, max_length=160)
    region: str | None = Field(None, max_length=160)
    locality: str | None = Field(None, max_length=160)
    property_type: KnownType | None = None
    operation: str = Field("sale", min_length=1, max_length=40)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    dataset_version_id: UUID
    series: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,59}$")
    observed_at: datetime | None = None
    retrieved_at: datetime | None = None
    coverage: Literal["complete", "partial", "unavailable"] = "partial"
    scope: Scope
    removal_evidence: dict[str, str] = Field(default_factory=dict, max_length=40)
    correction_evidence: str | None = Field(None, min_length=8, max_length=1000)

    @model_validator(mode="after")
    def check_evidence(self):
        if (
            self.observed_at
            and self.retrieved_at
            and timestamp(self.retrieved_at) < timestamp(self.observed_at)
        ):
            raise ValueError("Retrieved date must be on or after observation")
        if any(
            not k.strip() or len(k) > 160 or not 8 <= len(v.strip()) <= 1000
            for k, v in self.removal_evidence.items()
        ):
            raise ValueError("An explicit removal requires evidence and a source ID")
        if self.removal_evidence and not self.observed_at:
            raise ValueError("Removal evidence requires a dated snapshot")
        if self.correction_evidence and not self.observed_at:
            raise ValueError("A source correction requires a dated snapshot")
        return self


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    series: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,59}$")
    dataset_class: Literal["synthetic", "user_local"] = "synthetic"
    property_type: KnownType
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    operation: str = Field("sale", min_length=1, max_length=40)
    region: str | None = Field(None, max_length=160)
    locality: str | None = Field(None, max_length=160)
    from_date: date
    to_date: date
    unit: Literal["day", "week", "month", "quarter"] = "month"
    base_period: date | None = None
    min_price: float | None = Field(None, ge=0, allow_inf_nan=False)
    max_price: float | None = Field(None, ge=0, allow_inf_nan=False)
    min_area: float | None = Field(None, gt=0, allow_inf_nan=False)
    max_area: float | None = Field(None, gt=0, allow_inf_nan=False)
    quality: Literal["all", "clean", "warning"] = "all"
    bbox: str | None = Field(None, max_length=110)

    @model_validator(mode="after")
    def check_bounds(self):
        if (
            self.from_date.year < 1900
            or self.to_date.year > 2200
            or not 0 <= (self.to_date - self.from_date).days <= 1096
            or (self.unit == "day" and (self.to_date - self.from_date).days > 365)
        ):
            raise ValueError("Use a bounded chronological period")
        if any(
            left is not None and right is not None and left > right
            for left, right in (
                (self.min_price, self.max_price),
                (self.min_area, self.max_area),
            )
        ):
            raise ValueError("Numeric filters must be chronological")
        return self


class SpatialSelection(Selection):
    base_period: date
    comparison_period: date
    cell_m: int = Field(1000, ge=100, le=100_000)


def permission(conn, version_id):
    version = _version(conn, version_id)
    facts = conn.execute(
        """SELECT a.source_name AS admitted_name, a.public_distribution, p.allow_export
           FROM reip.dataset_version v JOIN reip.source_permission p ON p.id=v.permission_id
           LEFT JOIN reip.source_admission a ON a.id=p.id
           WHERE v.id=%s AND p.allow_analytics AND p.granted_at<=now()
             AND p.revoked_at IS NULL AND (p.expires_at IS NULL OR p.expires_at>now())
           FOR SHARE OF p""",
        (version_id,),
    ).fetchone()
    if (
        not facts
        or version["status"] != "committed"
        or version["dataset_class"] not in {"synthetic", "user_local"}
        or (version["dataset_class"] == "user_local" and not facts["admitted_name"])
    ):
        raise _problem(
            403, "monitoring_not_admitted", "The source does not permit this operation."
        )
    return version, facts


@router.post("/snapshots", status_code=201)
def register(request: Request, body: Snapshot):
    with _metadata(request) as conn:
        version, facts = permission(conn, body.dataset_version_id)
        if (
            not version["profile"].get("property_profile")
            and "property_profile" not in version["profile"]
        ):
            raise _problem(
                422,
                "monitoring_property_profile",
                "Use a version with the universal property profile.",
            )
        if version["dataset_class"] == "user_local":
            # No operator-defined alias may join two different admitted sources.
            if body.scope.coverage_key.startswith("synthetic-"):
                raise _problem(
                    422,
                    "monitoring_class",
                    "The coverage key does not belong to a local source.",
                )
            owner = conn.execute(
                """SELECT DISTINCT a.source_name FROM reip.market_snapshot s
                   JOIN reip.dataset_version v ON v.id=s.dataset_version_id
                   JOIN reip.source_admission a ON a.id=v.permission_id
                   WHERE s.dataset_class='user_local' AND s.series=%s""",
                (body.series,),
            ).fetchall()
            if any(item["source_name"] != facts["admitted_name"] for item in owner):
                raise _problem(
                    409,
                    "monitoring_source_conflict",
                    "A series belongs to one admitted source.",
                )
        # Serialize registration per series, including concurrent attempts for a new alias.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (body.series,)
        )
        if version["dataset_class"] == "user_local":
            other = conn.execute(
                """SELECT 1 FROM reip.market_snapshot s
                   JOIN reip.dataset_version v ON v.id=s.dataset_version_id
                   JOIN reip.source_admission a ON a.id=v.permission_id
                   WHERE s.dataset_class='user_local' AND s.series=%s AND a.source_name<>%s LIMIT 1""",
                (body.series, facts["admitted_name"]),
            ).fetchone()
            if other:
                raise _problem(
                    409,
                    "monitoring_source_conflict",
                    "A series belongs to one admitted source.",
                )
        scope = body.scope.model_dump()
        if body.correction_evidence:
            scope["_correction_evidence"] = body.correction_evidence
        when, acquired = timestamp(body.observed_at), timestamp(body.retrieved_at)
        existing = conn.execute(
            "SELECT * FROM reip.market_snapshot WHERE dataset_version_id=%s FOR UPDATE",
            (body.dataset_version_id,),
        ).fetchone()
        if existing:
            supplied = (
                body.series,
                when,
                acquired,
                body.coverage,
                scope,
                body.removal_evidence,
            )
            if supplied != tuple(
                existing[key]
                for key in (
                    "series",
                    "observed_at",
                    "retrieved_at",
                    "coverage",
                    "scope",
                    "removal_evidence",
                )
            ):
                raise _problem(
                    409,
                    "snapshot_conflict",
                    "The dataset version already has an immutable snapshot.",
                )
            return {**existing, "reused": True}
        return (
            conn.execute(
                """INSERT INTO reip.market_snapshot
               (dataset_version_id,series,dataset_class,observed_at,retrieved_at,coverage,scope,removal_evidence)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT DO NOTHING RETURNING *""",
                (
                    body.dataset_version_id,
                    body.series,
                    version["dataset_class"],
                    when,
                    acquired,
                    body.coverage,
                    Jsonb(scope),
                    Jsonb(body.removal_evidence),
                ),
            ).fetchone()
            or _concurrent_registration()
        )


def _concurrent_registration():
    raise _problem(
        409, "snapshot_conflict", "Retry registration against the saved snapshot."
    )


@router.get("/snapshots")
def snapshots(request: Request):
    with _metadata(request) as conn:
        return {
            "items": conn.execute(
                """SELECT s.id, s.dataset_version_id,s.series,s.dataset_class,s.observed_at,
                      s.retrieved_at,s.coverage,s.scope,s.registered_at,d.name
               FROM reip.market_snapshot s JOIN reip.dataset_version v ON v.id=s.dataset_version_id
               JOIN reip.dataset d ON d.id=v.dataset_id
               JOIN reip.source_permission p ON p.id=v.permission_id
               WHERE p.allow_analytics AND p.granted_at<=now() AND p.revoked_at IS NULL
                 AND (p.expires_at IS NULL OR p.expires_at>now())
               ORDER BY s.observed_at DESC NULLS LAST,s.id LIMIT 200"""
            ).fetchall()
        }


def _fits_scope(row, scope):
    return all(
        scope[key] is None or row[key] == scope[key]
        for key in ("property_type", "operation", "region", "locality")
    )


def _observe(snapshot, version, row):
    source_row, external, kind, price, area, rooms, text, published, doc, issues = row
    data = json.loads(doc)
    common = data["common"]
    position = (data.get("spatial") or {}).get("geometry", {}).get("coordinates")
    listing, observation = document_ids(version["id"], source_row)
    observed = timestamp(common.get("observed_at")) or snapshot["observed_at"]
    fields = {
        "price": price,
        "area_m2": area,
        "rooms": rooms,
        "description": text,
        "property_type": kind,
        "coordinates": position,
        "cadastral_mentions": sorted({item["number"] for item in data["cadastral"]}),
    }
    fields.update({key: value["value"] for key, value in data["attributes"].items()})
    return {
        "listing_id": listing_key(
            snapshot["series"], snapshot["dataset_class"], external, observation
        ),
        "registry_listing_id": listing,
        "observation_id": observation,
        "source_row": source_row,
        "external_id": external,
        "series": snapshot["series"],
        "dataset_version_id": version["id"],
        "snapshot_id": snapshot["id"],
        "scope": {
            key: value
            for key, value in snapshot["scope"].items()
            if not key.startswith("_")
        },
        "observed_at": observed,
        "observed_at_basis": "row"
        if common.get("observed_at")
        else "snapshot"
        if observed
        else "unknown",
        "published_at": published,
        "retrieved_at": timestamp(common.get("acquired_at"))
        or snapshot["retrieved_at"],
        "imported_at": version["committed_at"],
        "updated_at": timestamp(common.get("updated_at")),
        "correction_evidence": snapshot["scope"].get("_correction_evidence"),
        "currency": common.get("currency"),
        "operation": common.get("operation") or snapshot["scope"]["operation"],
        "region": common.get("region"),
        "locality": common.get("locality"),
        "quality": "warning" if issues and json.loads(issues) else "clean",
        "fields": fields,
    }


def corpus(request, conn, series, source_class, until=None):
    entries = conn.execute(
        """SELECT * FROM reip.market_snapshot
           WHERE series=%s AND dataset_class=%s AND (%s::date IS NULL OR observed_at IS NULL
             OR (observed_at AT TIME ZONE 'UTC')::date<=%s::date)
           ORDER BY observed_at,id LIMIT %s""",
        (series, source_class, until, until, MAX_SNAPSHOTS + 1),
    ).fetchall()
    if len(entries) > MAX_SNAPSHOTS:
        raise _problem(
            422,
            "monitoring_snapshot_limit",
            "The series has too many snapshots for one calculation.",
        )
    observations = []
    remaining = MAX_POPULATION
    dependencies = []
    for snapshot in entries:
        identity = snapshot["dataset_version_id"]
        version, facts = permission(conn, identity)
        dependencies.append(
            {
                "dataset_version": identity,
                "source": version["source_name"],
                "source_sha256": version["source_sha256"],
                "snapshot": snapshot["id"],
                "observed_at": snapshot["observed_at"],
                "coverage": snapshot["coverage"],
                "scope": snapshot["scope"],
                "local_export": source_class == "synthetic"
                or facts["public_distribution"] == "attested",
            }
        )
        snapshot["uncertain"] = bool(snapshot["scope"].get("_correction_evidence"))
        if snapshot["coverage"] == "unavailable":
            continue
        with _records(request, identity) as (reader, _):
            source = reader.execute(
                """SELECT source_row,source_listing_id,property_type,price,area,rooms,
                          description,published_at,property_json,CAST(issues_json AS VARCHAR)
                   FROM property_records WHERE disposition='accepted' AND NOT is_duplicate
                   ORDER BY source_row LIMIT ?""",
                (remaining + 1,),
            ).fetchall()
        remaining -= len(source)
        if remaining < 0:
            raise _problem(
                422,
                "monitoring_row_limit",
                "The series exceeds the 10,000-row projection limit.",
            )
        for raw in source:
            row = _observe(snapshot, version, raw)
            scope_values = {**row, "property_type": row["fields"]["property_type"]}
            if not _fits_scope(scope_values, snapshot["scope"]):
                snapshot["uncertain"] = True
                continue
            if not row["external_id"] or row["observed_at"] != snapshot["observed_at"]:
                snapshot["uncertain"] = True
            if (
                until is None
                or row["observed_at"] is None
                or row["observed_at"].date() <= until
            ):
                observations.append(row)
        if version["quarantined"] or version["excluded"]:
            # Excluded and quarantined offers could include the alleged missing listing.
            snapshot["uncertain"] = True
    return entries, observations, dependencies


def listing_history(request, conn, series, source_class, identity, until=None):
    snapshots_found, obs, dependencies = corpus(
        request, conn, series, source_class, until
    )
    result = histories(snapshots_found, obs).get(str(identity))
    if result is None:
        raise _problem(
            404,
            "monitoring_listing_not_found",
            "The listing observation is unavailable.",
        )
    dated = [r["observed_at"] for r in result["observations"] if r["observed_at"]]
    return {
        **result,
        "price_history": price_history(result["observations"], until),
        "duration_days": (max(dated) - min(dated)).total_seconds() / 86400
        if dated
        else None,
        "dependencies": dependencies,
        "method": METHOD,
    }


@router.get("/series/{series}/listings")
def listing_list(
    request: Request,
    series: str,
    dataset_class: Literal["synthetic", "user_local"] = "synthetic",
):
    with _metadata(request) as conn:
        entries, obs, _ = corpus(request, conn, series, dataset_class)
        return {
            "items": [
                {
                    "listing_id": item["listing_id"],
                    "external_id": obs["external_id"],
                    "property_type": obs["fields"]["property_type"],
                    "status": item["status"],
                    "dataset_version_id": obs["dataset_version_id"],
                    "source_row": obs["source_row"],
                }
                for item in histories(entries, obs).values()
                for obs in item["observations"][-1:]
            ]
        }


@router.get("/series/{series}/listings/{identity}")
def history(
    request: Request,
    series: str,
    identity: UUID,
    dataset_class: Literal["synthetic", "user_local"] = "synthetic",
    until: date | None = None,
):
    with _metadata(request) as conn:
        return listing_history(request, conn, series, dataset_class, identity, until)


def _include(row, body, bounds):
    fields = row["fields"]
    if row["quality"] == "conflicting" or fields["property_type"] != body.property_type:
        return False
    if row["currency"] != body.currency or row["operation"] != body.operation:
        return False
    if any(
        getattr(body, key) is not None and getattr(body, key) != row[key]
        for key in ("region", "locality")
    ):
        return False
    if body.quality != "all" and row["quality"] != body.quality:
        return False
    if any(
        limit is not None and (val is None or (val < limit if lower else val > limit))
        for limit, val, lower in (
            (body.min_area, fields["area_m2"], True),
            (body.max_area, fields["area_m2"], False),
            (body.min_price, fields["price"], True),
            (body.max_price, fields["price"], False),
        )
    ):
        return False
    loc = fields["coordinates"]
    return not bounds or bool(
        loc and bounds[0] <= loc[0] <= bounds[2] and bounds[1] <= loc[1] <= bounds[3]
    )


def _scope_key(scope):
    return json.dumps(
        {key: value for key, value in scope.items() if not key.startswith("_")},
        sort_keys=True,
        ensure_ascii=False,
    )


def temporal(request, conn, body):
    snapshots_found, obs, deps = corpus(
        request, conn, body.series, body.dataset_class, body.to_date
    )
    bounds = _bbox(body.bbox) if body.bbox else None
    all_histories = histories(snapshots_found, obs)
    counts = defaultdict(list)
    chosen = defaultdict(dict)
    result = []
    for start, end in periods(body.from_date, body.to_date, body.unit):
        start_at, end_at = max(start, body.from_date), min(end, body.to_date)
        snapshots_in_period = [
            s
            for s in snapshots_found
            if s["observed_at"]
            and start_at <= s["observed_at"].date() <= end_at
            and (
                not s["scope"]["property_type"]
                or s["scope"]["property_type"] == body.property_type
            )
            and (not body.region or s["scope"]["region"] in (None, body.region))
            and (not body.locality or s["scope"]["locality"] in (None, body.locality))
            and s["scope"]["operation"] == body.operation
        ]
        for identity, item in all_histories.items():
            eligible = [
                r
                for r in item["observations"]
                if r["observed_at"] and _include(r, body, bounds)
            ]
            within = [
                r for r in eligible if start_at <= r["observed_at"].date() <= end_at
            ]
            if not within:
                continue
            last = within[-1]
            prior = any(r["observed_at"].date() < start_at for r in eligible)
            changed = any(
                e["attribute"] == "price"
                and e["type"] == "changed"
                and e["currency"] == body.currency
                and start_at <= e["observed_at"].date() <= end_at
                for e in item["events"]
            )
            later_absence = any(
                e["type"] in ("not_observed", "explicitly_removed")
                and last["observed_at"] < e["observed_at"]
                and e["observed_at"].date() <= end_at
                for e in item["events"]
            )
            counts[start].append((len(within), prior, changed))
            if not later_absence:
                chosen[start][identity] = last
        complete = bool(snapshots_in_period) and all(
            s["coverage"] == "complete" and not s["uncertain"]
            for s in snapshots_in_period
        )
        items = counts[start]
        result.append(
            {
                "period": start,
                "from": start_at,
                "through": end_at,
                "observations": sum(item[0] for item in items),
                "listings_observed": len(items),
                "listings": len(chosen[start]),
                "first_observed": sum(not item[1] for item in items),
                "observed_again": sum(item[1] for item in items),
                "price_changed": sum(item[2] for item in items),
                "complete": complete,
                "coverage": {
                    key: sum(s["coverage"] == key for s in snapshots_in_period)
                    for key in ("complete", "partial", "unavailable")
                },
                "scopes": sorted({_scope_key(s["scope"]) for s in snapshots_in_period}),
                **aggregates(chosen[start].values()),
            }
        )
    if body.base_period:
        base = next((r for r in result if r["period"] == body.base_period), None)
        if not base:
            raise _problem(
                422,
                "monitoring_base_period",
                "Choose a displayed interval as the base period.",
            )
        for current in result:
            current["index"] = comparable_index(
                base, current, chosen[base["period"]], chosen[current["period"]]
            )
    payload = {
        "method": METHOD,
        "parameters": body.model_dump(),
        "items": result,
        "dependencies": deps,
        "unit": "per_sotka" if body.property_type == "land_parcel" else "per_m2",
        "unknown_date_rows": sum(r["observed_at"] is None for r in obs),
        "conflicting_observations": sum(
            r["quality"] == "conflicting"
            for item in all_histories.values()
            for r in item["observations"]
        ),
        "limitations": [
            "observed_offers_only",
            "base_median_not_constant_quality",
            "building_ratio_includes_offer_scope",
            "latest_eligible_per_listing_in_period",
        ],
    }
    return payload, chosen


@router.post("/time-series")
def series(request: Request, body: Selection):
    with _metadata(request) as conn:
        result, _ = temporal(request, conn, body)
        return result


@router.post("/spatial-comparison")
def spatial(request: Request, body: SpatialSelection):
    with _metadata(request) as conn:
        return spatial_result(request, conn, body)


def spatial_result(request, conn, body):
    if not db.spatial_ready(conn):
        raise _problem(503, "postgis_required", "The spatial schema is unavailable.")
    result, selected = temporal(request, conn, body)
    if body.comparison_period not in {p["period"] for p in result["items"]}:
        raise _problem(
            422,
            "comparison_period_unknown",
            "Choose an interval from the displayed series.",
        )
    labels = {"base": body.base_period, "current": body.comparison_period}
    points = [
        {
            "identity": str(identity),
            "period": label,
            "longitude": loc[0],
            "latitude": loc[1],
        }
        for label, time in labels.items()
        for identity, row in selected[time].items()
        if (loc := row["fields"]["coordinates"]) and abs(loc[1]) < 85.99
    ]
    groups = defaultdict(lambda: {"base": [], "current": []})
    for item in conn.execute(
        """WITH points AS (
             SELECT *, public.ST_Transform(public.ST_SetSRID(
                 public.ST_MakePoint(longitude,latitude),4326),6933) AS geom
             FROM jsonb_to_recordset(%s) AS r(identity text,period text,longitude float8,latitude float8)
           ), cells AS (
             SELECT identity,period, floor(public.ST_X(geom)/%s)::int AS x,
                    floor(public.ST_Y(geom)/%s)::int AS y FROM points
           )
           SELECT identity,period,x,y, public.ST_AsGeoJSON(public.ST_Transform(
                public.ST_MakeEnvelope(x*%s,y*%s,(x+1)*%s,(y+1)*%s,6933),4326))::jsonb AS geometry
           FROM cells ORDER BY x,y,period,identity""",
        (Jsonb(points), *([body.cell_m] * 6)),
    ):
        groups[(item["x"], item["y"])]["geometry"] = item["geometry"]
        groups[(item["x"], item["y"])][item["period"]].append(
            selected[labels[item["period"]]][item["identity"]]
        )
    if len(groups) > 400:
        raise _problem(
            422,
            "monitoring_grid_limit",
            "Choose a wider grid or a smaller geographic extent.",
        )
    period_records = {r["period"]: r for r in result["items"]}
    left = period_records[body.base_period]
    right = period_records[body.comparison_period]
    compatible = (
        left["complete"] and right["complete"] and left["scopes"] == right["scopes"]
    )
    cells = []
    for (x, y), rows in groups.items():
        cell = {"x": x, "y": y, "geometry": rows["geometry"]}
        for label in labels:
            stats = summary(r["fields"]["price"] for r in rows[label])
            cell[label] = {
                "listings": len(rows[label]),
                "priced": stats["valid"],
                "median": stats["median"] if stats["valid"] >= 5 else None,
                "members": [
                    {
                        "listing_id": r["listing_id"],
                        "version": r["dataset_version_id"],
                        "source_row": r["source_row"],
                    }
                    for r in rows[label]
                ],
            }
        base, current = cell["base"], cell["current"]
        cell.update(
            listing_delta=current["listings"] - base["listings"]
            if compatible
            else None,
            median_delta=current["median"] - base["median"]
            if compatible
            and base["median"] is not None
            and current["median"] is not None
            else None,
            comparable=compatible and min(base["priced"], current["priced"]) >= 5,
        )
        cells.append(cell)
    return {
        "cells": cells,
        "parameters": body.model_dump(),
        "method": METHOD,
        "projection": 6933,
        "minimum_priced_sample": 5,
        "compatible_coverage": compatible,
        "observation_scope": {
            label: {
                "selected": len(selected[period]),
                "mapped": sum(point["period"] == label for point in points),
            }
            for label, period in labels.items()
        },
        "dependencies": result["dependencies"],
    }
