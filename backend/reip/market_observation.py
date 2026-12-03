"""Derive dated market state from immutable, scoped listing observations."""

import itertools
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import mean, median, quantiles
from uuid import NAMESPACE_URL, uuid5

METHOD = "reip-market-observations-v1"
MONTHS = {"month": 1, "quarter": 3}


def timestamp(value):
    if value is None:
        return None
    point = datetime.fromisoformat(value) if isinstance(value, str) else value
    return point.replace(tzinfo=point.tzinfo or UTC).astimezone(UTC)


def listing_key(series, source_class, external_id, observation_id):
    namespace = uuid5(NAMESPACE_URL, f"urn:reip:market:{source_class}:{series}")
    return str(uuid5(namespace, external_id)) if external_id else str(observation_id)


def _fingerprint(row):
    return (row["currency"], row["operation"], row["fields"])


def histories(snapshots, observations):
    """Group by explicit ID. A same-time conflict is never silently resolved."""
    groups = defaultdict(list)
    present = defaultdict(set)
    for row in observations:
        groups[row["listing_id"]].append(row)
        present[row["snapshot_id"]].add(row["listing_id"])
    output = {}
    for identity, group in groups.items():
        by_time = defaultdict(list)
        for row in sorted(group, key=lambda r: (r["snapshot_id"], r["source_row"])):
            by_time[row["observed_at"]].append(row)
        ordered = []
        for when in sorted(t for t in by_time if t is not None):
            rows = by_time[when]
            newest = rows[0].copy()
            if any(_fingerprint(r) != _fingerprint(newest) for r in rows[1:]):
                newest["quality"] = "conflicting"
                newest["conflicting_observation_ids"] = [
                    r["observation_id"] for r in rows
                ]
            newest["equivalent_observations"] = len(rows)
            ordered.append(newest)
        numbered = [r for r in ordered if r["quality"] != "conflicting"]
        events = _events(numbered, snapshots, present, identity)
        output[identity] = {
            "listing_id": identity,
            "identified": group[0]["external_id"] is not None,
            "observations": ordered + by_time.get(None, []),
            "events": events,
            "status": events[-1]["type"] if events else "status_unknown",
        }
    return output


def _event(kind, row, previous=None, attribute=None, **fields):
    observed = row["observed_at"]
    parts = (kind, row["listing_id"], row["snapshot_id"], observed, attribute)
    return {
        "id": str(uuid5(NAMESPACE_URL, "|".join(map(str, parts)))),
        "type": kind,
        "listing_id": row["listing_id"],
        "previous_observation_id": previous and previous["observation_id"],
        "current_observation_id": row["observation_id"],
        "observed_at": observed,
        "snapshot_id": row["snapshot_id"],
        "dataset_version_id": row["dataset_version_id"],
        "source": row["series"],
        "quality": row["quality"],
        "attribute": attribute,
        **fields,
    }


def _changes(previous, current):
    old, new = previous["fields"], current["fields"]
    for attribute in sorted(old.keys() | new.keys()):
        left, right = old.get(attribute), new.get(attribute)
        currency_changed = attribute == "price" and (
            previous["currency"] != current["currency"]
            or previous["operation"] != current["operation"]
        )
        segment_changed = attribute == "area_m2" and (
            old["property_type"] != new["property_type"]
        )
        if left == right and not currency_changed and not segment_changed:
            continue
        numeric = (
            attribute in {"price", "area_m2", "rooms"}
            and isinstance(left, (int, float))
            and isinstance(right, (int, float))
            and not currency_changed
            and not segment_changed
        )
        yield _event(
            "incompatible"
            if currency_changed or segment_changed
            else "corrected"
            if current.get("correction_evidence")
            else "changed",
            current,
            previous,
            attribute,
            previous_value=left,
            current_value=right,
            absolute_change=right - left if numeric else None,
            relative_change=(right - left) / left if numeric and left else None,
            previous_currency=previous["currency"],
            currency=current["currency"],
            evidence=current.get("correction_evidence"),
        )


def _events(rows, snapshots, present, identity):
    events = []
    if not rows:
        return events
    timeline = [(r["observed_at"], 1, r["snapshot_id"], r) for r in rows]
    known = rows[0]["external_id"]
    if known:
        for snapshot in snapshots:
            when = snapshot["observed_at"]
            if (
                when is not None
                and when > rows[0]["observed_at"]
                and identity not in present[snapshot["id"]]
            ):
                timeline.append((when, 0, snapshot["id"], snapshot))
    previous = None
    absent = False
    for when, found, identity_or_snapshot, item in sorted(
        timeline, key=lambda value: value[:3]
    ):
        if found:
            changed = list(_changes(previous, item)) if previous else []
            state = (
                "reappeared"
                if absent
                else "changed"
                if changed
                else "observed_again"
                if previous
                else "first_observed"
            )
            events.extend(changed)
            events.append(_event(state, item, previous))
            previous = item
            absent = False
        elif (
            previous is not None
            and previous["observed_at"] < when
            and previous["scope"] == item["scope"]
        ):
            evidence = item["removal_evidence"].get(known)
            if evidence:
                status = "explicitly_removed"
            elif item["coverage"] == "complete" and not item["uncertain"]:
                status = "not_observed"
            else:
                # An incomplete fetch is a coverage warning, not a listing event.
                continue
            if absent and status != "explicitly_removed":
                continue
            events.append(
                _event(
                    status,
                    {
                        **previous,
                        "snapshot_id": identity_or_snapshot,
                        "dataset_version_id": item["dataset_version_id"],
                        "observed_at": when,
                        "observation_id": None,
                        "quality": "source_evidence"
                        if evidence
                        else "coverage_declared",
                    },
                    previous,
                    evidence=evidence,
                )
            )
            absent = True
    return events


def price_history(observations, until=None):
    rows = [
        r
        for r in observations
        if r["observed_at"]
        and r["quality"] != "conflicting"
        and (until is None or r["observed_at"].date() <= until)
    ]
    groups = defaultdict(list)
    for row in rows:
        fields = row["fields"]
        price, area = fields["price"], fields["area_m2"]
        if price is None or not row["currency"] or not row["operation"]:
            continue
        group = (fields["property_type"], row["currency"], row["operation"])
        groups[group].append(
            {
                "observation_id": row["observation_id"],
                "dataset_version_id": row["dataset_version_id"],
                "source_row": row["source_row"],
                "observed_at": row["observed_at"],
                "price": price,
                "per_m2": price / area if area else None,
                "per_sotka": 100 * price / area
                if area and group[0] == "land_parcel"
                else None,
            }
        )
    output = []
    for (segment, currency, operation), values in groups.items():
        prices = [row["price"] for row in values]
        for previous, row in itertools.pairwise(values):
            row["days_since_previous"] = (
                row["observed_at"] - previous["observed_at"]
            ).total_seconds() / 86400
        first, last = prices[0], prices[-1]
        output.append(
            {
                "property_type": segment,
                "currency": currency,
                "operation": operation,
                "first": first,
                "last": last,
                "min": min(prices),
                "max": max(prices),
                "changes": sum(a != b for a, b in itertools.pairwise(prices)),
                "absolute_change": last - first,
                "relative_change": (last - first) / first if first else None,
                "items": values,
            }
        )
    return output


def period_start(day, unit):
    if unit == "week":
        return day - timedelta(days=day.weekday())
    if unit in MONTHS:
        width = MONTHS[unit]
        return day.replace(day=1, month=1 + ((day.month - 1) // width) * width)
    return day


def periods(first, last, unit):
    value = period_start(first, unit)
    while value <= last:
        if unit in MONTHS:
            shift = value.month - 1 + MONTHS[unit]
            following = date(value.year + shift // 12, shift % 12 + 1, 1)
        else:
            following = value + timedelta(days=7 if unit == "week" else 1)
        yield value, following - timedelta(days=1)
        value = following


def summary(values):
    data = sorted(v for v in values if v is not None)
    if not data:
        return {"valid": 0, "mean": None, "median": None, "q1": None, "q3": None}
    quartiles = quantiles(data, n=4, method="inclusive") if len(data) > 1 else data * 3
    return {
        "valid": len(data),
        "mean": mean(data),
        "median": median(data),
        "q1": quartiles[0],
        "q3": quartiles[2],
    }


def unit_price(row):
    fields = row["fields"]
    price, area = fields["price"], fields["area_m2"]
    if price is None or not area:
        return None
    return price / area * (100 if fields["property_type"] == "land_parcel" else 1)


def aggregates(rows):
    prices = [r["fields"]["price"] for r in rows if r["fields"]["price"] is not None]
    bands = Counter(min(int(value // 1_000_000), 50) for value in prices)
    return {
        "price": summary(prices),
        "unit_price": summary(unit_price(r) for r in rows),
        "distribution": [
            {
                "from_price": band * 1_000_000,
                "to_price": (band + 1) * 1_000_000 if band < 50 else None,
                "count": n,
            }
            for band, n in sorted(bands.items())
        ],
    }


def comparable_index(base, current, base_rows, current_rows):
    left, right = base["price"]["median"], current["price"]["median"]
    common = base_rows.keys() & current_rows.keys()
    base_matched = summary(base_rows[k]["fields"]["price"] for k in common)
    current_matched = summary(current_rows[k]["fields"]["price"] for k in common)
    low = (
        not base["complete"]
        or not current["complete"]
        or base["scopes"] != current["scopes"]
        or min(base["price"]["valid"], current["price"]["valid"]) < 2
        or not left
        or right is None
    )
    return {
        "value": None if low else 100 * right / left,
        "base_value": left,
        "current_value": right,
        "sample_size": {
            "base": base["price"]["valid"],
            "current": current["price"]["valid"],
        },
        "matched_listings": len(common),
        "entry_count": len(current_rows.keys() - base_rows.keys()),
        "exit_count": len(base_rows.keys() - current_rows.keys()),
        "matched_value": (
            100 * current_matched["median"] / base_matched["median"]
            if not low and base_matched["valid"] >= 2 and current_matched["valid"] >= 2
            else None
        ),
        "warning": "insufficient_comparable_coverage" if low else None,
        "base_period": base["period"],
        "current_period": current["period"],
        "method": METHOD,
    }
