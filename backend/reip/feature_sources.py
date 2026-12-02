"""Verified source observations, duplicate groups and optional feature evidence."""

import hashlib
import json
import math
import re
from collections import Counter

from .feature_catalogue import BUILTINS, UTILITIES, valid_date
from .gis_spatial import _layers
from .research import _problem, _records, _version

MAX_ROWS = 10_000


def canonical(data) -> bytes:
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def admit(conn, identity):
    version = _version(conn, identity)
    permitted = conn.execute(
        """
        SELECT p.allow_export FROM reip.dataset_version d JOIN reip.source_permission p ON p.id=d.permission_id
        WHERE d.id=%s AND p.allow_analytics AND p.revoked_at IS NULL AND p.granted_at<=now()
          AND (p.expires_at IS NULL OR p.expires_at>now()) FOR SHARE OF p
        """,
        (identity,),
    ).fetchone()
    if (
        not permitted
        or version["status"] != "committed"
        or version["dataset_class"] not in {"synthetic", "user_local"}
    ):
        raise _problem(
            403, "feature_source_not_permitted", "Use an admitted local source version."
        )
    return version, permitted["allow_export"] or version["dataset_class"] == "synthetic"


def finite(value, low, high):
    if type(value) in (int, float) and low <= value <= high and math.isfinite(value):
        return float(value)
    return None


def structured(record):
    attrs = record["property"].get("attributes", {})
    common = record["property"].get("common", {})
    raw = record["raw"]

    def attr(key):
        return attrs.get(key, {}).get("value")

    def fallback(*keys):
        return next((raw[k] for k in keys if raw.get(k)), None)

    def num(value, low, high):
        if isinstance(value, str) and re.fullmatch(
            r"\d{1,8}(?:[.,]\d{1,6})?", value.strip()
        ):
            value = float(value.strip().replace(",", "."))
        return finite(value, low, high)

    area = finite(record["area"], 0.01, 10**9)
    values = {
        "offer_price": finite(record["price"], 1, 10**13),
        "source_area_text": fallback("area", "house_area", "land_area", "площадь"),
        "area_m2": area,
        "land_area_m2": area
        if record["kind"] == "land_parcel"
        else finite(attr("land_area"), 0.01, 10**9),
        "living_area_m2": num(
            attr("living_area") or fallback("living_area", "жилая_площадь"), 0.01, 10**6
        ),
        "built_year": num(
            attr("built_year") or fallback("built_year", "year_built", "год_постройки"),
            1700,
            2100,
        ),
        "observation_date": record["observed"],
        "rooms": finite(record["rooms"], 0, 99),
        "floor": num(fallback("floor", "этаж"), 0, 100),
        "floors": num(attr("floors") or fallback("floors", "этажность"), 1, 100),
        "region": common.get("region") or fallback("region", "регион"),
        "heating": attr("heating"),
        "land_category": attr("land_category"),
        "permitted_use": attr("permitted_use"),
    }
    values.update({field: attr(field) for field in UTILITIES})
    return values


def observations(request, conn, body):
    links = conn.execute(
        """
        SELECT v.source_row,l.property_id FROM reip.listing_version v JOIN reip.listing l ON l.id=v.listing_id
        WHERE v.dataset_version_id=%s AND l.property_id IS NOT NULL
        """,
        (body.dataset_version_id,),
    ).fetchall()
    linked = {row["source_row"]: row["property_id"] for row in links}
    with _records(request, body.dataset_version_id) as (reader, _):
        rows = reader.execute(
            """
            SELECT source_row,price,area,rooms,latitude,longitude,source_listing_id,published_at,
            disposition,is_duplicate,raw_json,property_json FROM property_records WHERE property_type=?
               ORDER BY source_row LIMIT ?
            """,
            (body.property_type, MAX_ROWS + 1),
        ).fetchall()
    if len(rows) > MAX_ROWS:
        raise _problem(
            409,
            "feature_row_limit",
            "The selected source exceeds the local feature study limit.",
        )
    excluded = Counter()
    output = []
    for (
        row,
        price,
        area,
        rooms,
        lat,
        lon,
        listing,
        published,
        quality,
        duplicate,
        raw_json,
        property_json,
    ) in rows:
        if duplicate or quality != "accepted" and body.anomaly == "exclude":
            excluded["exact_duplicate" if duplicate else quality] += 1
            continue
        prop = json.loads(property_json) if property_json else {}
        folded = {
            name.strip().casefold().replace(" ", "_"): value
            for name, value in json.loads(raw_json)["columns"].items()
        }
        common = prop.get("common", {})
        date = valid_date(common.get("observed_at") or published)
        if (
            body.region
            and (common.get("region") or folded.get("region")) != body.region
            or body.from_date
            and (not date or date < body.from_date)
            or body.to_date
            and (not date or date > body.to_date)
            or body.min_area
            and (area is None or area < body.min_area)
            or body.max_area
            and (area is None or area > body.max_area)
        ):
            excluded["filter"] += 1
            continue
        keys = []
        if property_id := linked.get(row):
            keys.append("property:" + str(property_id))
        if listing:
            keys.append("listing:" + str(listing).strip().casefold())
        address = common.get("address") or folded.get("address")
        if address:
            keys.append("address:" + " ".join(address.casefold().split()))
        elif lat is not None and lon is not None and area is not None:
            keys.append(f"approx:{lat:.5f}:{lon:.5f}:{area:.0f}:{rooms}")
        output.append(
            {
                "source_row": row,
                "kind": body.property_type,
                "price": price,
                "area": area,
                "rooms": rooms,
                "latitude": lat,
                "longitude": lon,
                "property": prop,
                "raw": folded,
                "observed": date.isoformat() if date else None,
                "currency": common.get("currency")
                or (None if property_json else "RUB"),
                "quality": quality,
                "keys": keys,
            }
        )
    return output, dict(excluded)


def groups(rows):
    parents = {item["source_row"]: item["source_row"] for item in rows}
    first = {}

    def find(key):
        while parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    for row in rows:
        for key in row["keys"]:
            root = find(row["source_row"])
            other = find(first.setdefault(key, root))
            parents[max(root, other)] = min(root, other)
    return {key: find(key) for key in parents}


def ai_signals(conn, body):
    if body.ai_policy == "structured":
        return {}, []
    runs = conn.execute(
        "SELECT status FROM reip.ai_run WHERE id=ANY(%s) AND dataset_version_id=%s",
        (body.ai_run_ids, body.dataset_version_id),
    ).fetchall()
    if len(runs) != len(body.ai_run_ids) or any(
        run["status"] != "completed" for run in runs
    ):
        raise _problem(
            409, "feature_ai_incomplete", "Select a completed AI run of this version."
        )
    rows = conn.execute(
        """
        SELECT c.id,c.source_row,c.attribute,c.normalized_value,c.validation_status,r.id AS review_id,
               r.decision,r.reviewed_value,r.external_source
        FROM reip.ai_candidate c LEFT JOIN LATERAL (
            SELECT id,decision,reviewed_value,external_source FROM reip.ai_review
            WHERE candidate_id=c.id ORDER BY created_at DESC,id DESC LIMIT 1
        ) r ON true
        WHERE c.run_id=ANY(%s) AND EXISTS(SELECT 1 FROM reip.ai_evidence e WHERE e.candidate_id=c.id)
        ORDER BY c.source_row,c.attribute,c.id
        """,
        (body.ai_run_ids,),
    ).fetchall()
    candidates = {}
    references = []
    for row in rows:
        decision = row["decision"]
        if decision == "verify":
            category = "verified"
        elif body.ai_policy in {"reviewed", "experimental"} and decision in {
            "accept",
            "correct",
        }:
            category = "review"
        elif (
            body.ai_policy == "experimental"
            and decision is None
            and row["validation_status"] == "reviewable"
        ):
            category = "ai"
        else:
            continue
        name = category + "_" + row["attribute"]
        if name not in BUILTINS:
            continue
        value = (
            row["reviewed_value"]
            if row["reviewed_value"] is not None
            else row["normalized_value"]
        )
        candidates.setdefault((row["source_row"], name), []).append(
            (value, row["external_source"])
        )
        references.append(
            [
                str(row["id"]),
                str(row["review_id"]) if row["review_id"] else None,
                digest(value),
            ]
        )
    signals = {}
    for (row, name), items in candidates.items():
        if len({canonical(value) for value, _ in items}) == 1:
            signals.setdefault(row, {})[name] = items[0]
    return signals, references


def spatial_runs(conn, body):
    if not body.spatial_run_ids:
        return {}, [], [], {}
    if not conn.execute(
        "SELECT to_regclass('reip.gis_spatial_run') AS relation"
    ).fetchone()["relation"]:
        raise _problem(
            409,
            "feature_spatial_unavailable",
            "Local spatial projection is unavailable.",
        )
    rows = conn.execute(
        """
        SELECT id,source_row,layer_ids,result FROM reip.gis_spatial_run WHERE id=ANY(%s)
          AND dataset_version_id=%s AND source_row IS NOT NULL ORDER BY id
        """,
        (body.spatial_run_ids, body.dataset_version_id),
    ).fetchall()
    if len(rows) != len(body.spatial_run_ids) or len(
        {row["source_row"] for row in rows}
    ) != len(rows):
        raise _problem(
            409,
            "feature_spatial_mismatch",
            "Select one saved spatial run per row of this source version.",
        )
    ids = list({identity for row in rows for identity in row["layer_ids"]})
    sources = {
        str(layer["id"]): layer for layer in _layers(conn, body.dataset_version_id, ids)
    }
    accuracy = {
        row["source_row"]: row["accuracy"]
        for row in conn.execute(
            "SELECT source_row,accuracy FROM reip.gis_listing WHERE dataset_version_id=%s AND source_row=ANY(%s)",
            (body.dataset_version_id, [row["source_row"] for row in rows]),
        ).fetchall()
    }
    for row in rows:
        result = row["result"]
        if result.get("method_version") != "spatial-v1" or result.get(
            "dataset_version"
        ) != str(body.dataset_version_id):
            raise _problem(
                409, "feature_spatial_mismatch", "Spatial source method differs."
            )
        for item in result["features"]:
            name = item["name"]
            if (
                name not in BUILTINS
                or BUILTINS[name].category != "spatial"
                or (
                    item.get("unit") != BUILTINS[name].unit
                    and name != "local_median_offer_price"
                )
            ):
                raise _problem(
                    409,
                    "feature_spatial_mismatch",
                    "Spatial identifier or unit differs.",
                )
            for origin in item["sources"]:
                if str(body.dataset_version_id) == origin["id"]:
                    continue
                live = sources.get(origin["id"])
                if (
                    not live
                    or str(live["version"]) != str(origin["version"])
                    or live["source_sha256"] != origin["source_sha256"]
                ):
                    raise _problem(
                        409,
                        "feature_spatial_mismatch",
                        "Spatial layer version or digest differs.",
                    )
    return (
        {row["source_row"]: row["result"] for row in rows},
        [
            {
                "id": str(row["id"]),
                "source_row": row["source_row"],
                "digest": digest(row["result"]),
            }
            for row in rows
        ],
        sorted(map(str, ids)),
        accuracy,
    )


def spatial_values(observed, accuracy, result, descriptive, warnings):
    values = {}
    for feature in result.get("features", []):
        name, value = feature["name"], feature["value"]
        if value is None:
            continue
        dates = [valid_date(item.get("observed_on")) for item in feature["sources"]]
        if name in {"local_median_offer_price", "listings_within_1000m"}:
            reason = "whole_snapshot_aggregate"
        elif not accuracy or accuracy.casefold().strip() in {
            "unspecified",
            "unknown",
            "approximate",
            "неизвестно",
            "приблизительно",
        }:
            reason = "coordinate_accuracy_unknown"
        elif not observed or not dates or not all(dates):
            reason = "spatial_date_unknown"
        elif any(day > observed for day in dates):
            reason = "spatial_after_observation"
        elif any((observed - day).days > 366 for day in dates):
            reason = "spatial_stale"
        elif feature["quality"] not in {
            "covered",
            "observed",
            "observed_in_available_layer",
        }:
            reason = "spatial_quality"
        else:
            reason = None
        if reason:
            warnings[reason] += 1
        if descriptive or not reason:
            values[name] = value
    return values
