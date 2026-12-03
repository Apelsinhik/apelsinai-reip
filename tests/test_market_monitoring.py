from datetime import UTC, date, datetime
from uuid import uuid4

from backend.reip.market_observation import (
    comparable_index,
    histories,
    listing_key,
    periods,
    price_history,
    summary,
)


def _point(day):
    return datetime(2025, 1, day, tzinfo=UTC)


def _source(day, coverage="complete", scope="central"):
    return {
        "id": uuid4(),
        "dataset_version_id": uuid4(),
        "observed_at": _point(day),
        "scope": scope,
        "uncertain": False,
        "coverage": coverage,
        "removal_evidence": {},
    }


def _row(snapshot, price, currency="RUB", external="offer-1"):
    observation = uuid4()
    return {
        "observation_id": observation,
        "listing_id": listing_key(
            "synthetic-fixture", "synthetic", external, observation
        ),
        "external_id": external,
        "quality": "clean",
        "scope": snapshot["scope"],
        "source_row": 1,
        "series": "synthetic-fixture",
        "snapshot_id": snapshot["id"],
        "observed_at": snapshot["observed_at"],
        "dataset_version_id": snapshot["dataset_version_id"],
        "currency": currency,
        "operation": "sale",
        "fields": {"property_type": "land_parcel", "price": price, "area_m2": 600},
    }


def test_scope_partial_reappearance_and_idempotence():
    start, partial, other, absent, reappeared = (
        _source(1),
        _source(2, "partial"),
        _source(3, scope="north"),
        _source(4),
        _source(5),
    )
    first, last = _row(start, 3_000_000), _row(reappeared, 3_300_000)
    output = histories(
        [partial, other, reappeared, absent, start], [last, first, first]
    )
    item = output[first["listing_id"]]
    assert [row["type"] for row in item["events"]] == [
        "first_observed",
        "not_observed",
        "changed",
        "reappeared",
    ]
    assert item["events"][1]["snapshot_id"] == absent["id"]
    assert item["events"][2]["absolute_change"] == 300_000
    assert item["events"][2]["relative_change"] == 0.1
    assert len(item["observations"]) == 2
    assert price_history(item["observations"])[0]["items"][-1]["per_sotka"] == 550_000


def test_conflicts_and_currency_changes_have_no_numeric_delta():
    early, later, newer = _source(1), _source(2), _source(3)
    first, euro = _row(early, 3_000_000), _row(newer, 35_000, "EUR")
    group = histories(
        [early, later, newer],
        [first, _row(later, 3_100_000), _row(later, 3_150_000), euro],
    )
    entry = group[first["listing_id"]]
    assert entry["observations"][1]["quality"] == "conflicting"
    assert entry["events"][-2]["type"] == "incompatible"
    assert entry["events"][-2]["absolute_change"] is None
    anonymous = [_row(early, 400, None, None), _row(later, 405, None, None)]
    assert len(histories([early, later], anonymous)) == 2


def test_source_correction_retains_reason():
    earlier, later = _source(1), _source(2)
    initial = _row(earlier, 3_000_000)
    corrected = {
        **_row(later, 3_200_000),
        "correction_evidence": "Источник исправил ошибочную цену в выгрузке.",
    }
    events = histories([earlier, later], [initial, corrected])[initial["listing_id"]][
        "events"
    ]
    assert len(events) == 3
    assert (
        events[1]["type"] == "corrected"
        and events[1]["evidence"] == corrected["correction_evidence"]
    )
    assert events[1]["previous_value"] == 3_000_000


def test_empty_period_has_no_price_and_index_requires_comparability():
    assert summary([])["median"] is None
    assert list(periods(date(2024, 2, 1), date(2024, 4, 30), "quarter")) == [
        (date(2024, 1, 1), date(2024, 3, 31)),
        (date(2024, 4, 1), date(2024, 6, 30)),
    ]
    base = {
        "price": summary([80, 100, 120]),
        "complete": True,
        "scopes": ["g"],
        "period": "2025-01",
    }
    current = {**base, "price": summary([100, 110, 140]), "period": "2025-02"}
    assert comparable_index(base, current, {}, {})["value"] == 110
    assert (
        comparable_index(base, {**current, "scopes": ["changed"]}, {}, {})["value"]
        is None
    )
