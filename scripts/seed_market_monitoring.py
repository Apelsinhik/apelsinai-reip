"""Import and register an authored synthetic observation series in a local test API."""

import argparse
import csv
import io
import json
from datetime import datetime
from pathlib import Path
from time import perf_counter
from urllib.parse import urlparse

import httpx

from scripts.run_math_synthetic import LocalResearch

SERIES = "phase09-synthetic"
FIELDS = (
    "listing_id",
    "category",
    "price",
    "currency",
    "area",
    "house_area",
    "land_area",
    "land_area_unit",
    "rooms",
    "description",
    "latitude",
    "longitude",
    "region",
    "locality",
    "operation",
    "observed_at",
    "published_at",
    "wall_material",
    "electricity",
)


def _properties():
    flats = [
        ("apartment", f"apt-{i}", 6_000_000 + i * 200_000, 39 + i) for i in range(1, 9)
    ]
    return flats + [
        ("residential_house", "house-1", 10_000_000, 115),
        ("residential_house", "house-2", 12_000_000, 132),
        ("land_parcel", "land-1", 3_000_000, 600),
        ("land_parcel", "land-2", 4_000_000, 900),
    ]


def payload(day, step, excluded=(), *, currency_id=None, add_new=False):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS, delimiter=";")
    writer.writeheader()
    properties = _properties()
    if add_new:
        properties.append(("apartment", "apt-new", 8_000_000, 65))
    for kind, identity, price, area in properties:
        if identity in excluded:
            continue
        is_land = kind == "land_parcel"
        is_house = kind == "residential_house"
        description = {
            "apartment": "Высота потолков 2,7 м. До метро 8 минут пешком.",
            "residential_house": "Жилой кирпичный дом. Электричество подключено.",
            "land_parcel": "Земельный участок. Подъезд по грунтовой дороге.",
        }[kind]
        if identity == "apt-1" and step > 0:
            description += " Есть балкон."
        writer.writerow(
            {
                "listing_id": identity,
                "category": kind,
                "price": price + (step * 100_000 if identity != "apt-2" else 0),
                "currency": "EUR" if identity == currency_id else "RUB",
                "area": area if not (is_land or is_house) else "",
                "house_area": area if is_house else "",
                "land_area": area if is_land else 650 if is_house else "",
                "land_area_unit": "m2" if is_land or is_house else "",
                "rooms": 2 if kind == "apartment" else "",
                "description": description,
                "latitude": 59.9251,
                "longitude": 30.3353,
                "region": "Синтетический Север",
                "locality": "Учебный город",
                "operation": "sale",
                "observed_at": day or "",
                "published_at": "",
                "wall_material": "кирпичный" if is_house else "",
                "electricity": "подключено" if is_house else "",
            }
        )
    return stream.getvalue().encode()


def ingest(api, label, day, contents, coverage, removal=None):
    admission = api.call(
        "POST",
        "uploads/preview",
        data={"synthetic": "true"},
        files={"file": (label + ".csv", contents, "text/csv")},
    )
    profile = {
        "upload_id": admission["upload_id"],
        "name": "Phase 09 · " + label,
        "mapping": {field: field for field in FIELDS if field != "listing_id"}
        | {"source_listing_id": "listing_id"},
        "property_profile": {"land_area_unit": "m2"},
    }
    task = api.post("imports", profile)
    final = api.poll("imports/" + task["job_id"], "committed")
    snapshot = api.post(
        "monitoring/snapshots",
        {
            "dataset_version_id": task["dataset_version_id"],
            "series": SERIES,
            "observed_at": f"{day}T00:00:00Z" if day else None,
            "retrieved_at": f"{day}T12:00:00Z" if day else None,
            "coverage": coverage,
            "scope": {"coverage_key": "synthetic-north-v1"},
            "removal_evidence": removal or {},
        },
    )
    return {"snapshot": snapshot, "quality": final, "import": task}


def exercise(api):
    first_payload = payload("2025-01-15", 0)
    items = [
        ingest(api, "2025-01", "2025-01-15", first_payload, "complete"),
        ingest(
            api,
            "2025-02",
            "2025-02-15",
            payload("2025-02-15", 1, ("apt-7",)),
            "complete",
        ),
        ingest(
            api,
            "2025-03",
            "2025-03-15",
            payload("2025-03-15", 2, ("apt-1", "apt-8"), currency_id="apt-3"),
            "partial",
            {"apt-8": "Авторский контроль: объявление явно снято источником."},
        ),
        ingest(
            api,
            "2025-04",
            "2025-04-15",
            payload("2025-04-15", 3, ("apt-8",), add_new=True),
            "complete",
        ),
        ingest(
            api,
            "delayed",
            "2024-12-19",
            payload("2024-12-19", -1, ("apt-7", "apt-8")),
            "partial",
        ),
        ingest(api, "unknown-date", None, payload(None, 4), "partial"),
    ]
    replay = ingest(api, "2025-01", "2025-01-15", first_payload, "complete")
    assert replay["import"]["reused"] and replay["snapshot"]["reused"]
    assert replay["snapshot"]["id"] == items[0]["snapshot"]["id"]
    assert all(item["quality"]["quarantined"] == 0 for item in items)
    listings = api.get(f"monitoring/series/{SERIES}/listings")["items"]
    references = {item["external_id"]: item["listing_id"] for item in listings}
    first = perf_counter()
    histories = {
        key: api.get(f"monitoring/series/{SERIES}/listings/{references[key]}")
        for key in ("apt-1", "apt-2", "apt-3", "apt-7", "apt-8", "house-1", "land-1")
    }
    history_time = (perf_counter() - first) / len(histories)
    event = [e for e in histories["apt-7"]["events"] if e["type"] == "not_observed"]
    assert len(event) == 1 and event[0]["observed_at"].startswith("2025-02-15")
    assert any(e["type"] == "reappeared" for e in histories["apt-7"]["events"])
    assert histories["apt-8"]["status"] == "explicitly_removed"
    assert not any(e["type"] == "not_observed" for e in histories["apt-1"]["events"])
    assert any(e["type"] == "incompatible" for e in histories["apt-3"]["events"])
    assert not any(e["type"] == "sold" for h in histories.values() for e in h["events"])
    path = {
        "series": SERIES,
        "currency": "RUB",
        "operation": "sale",
        "unit": "month",
        "from_date": "2025-01-01",
        "to_date": "2025-04-30",
        "base_period": "2025-01-01",
    }
    start = perf_counter()
    temporal = {
        kind: api.post("monitoring/time-series", {**path, "property_type": kind})
        for kind in ("apartment", "residential_house", "land_parcel")
    }
    temporal_time = (perf_counter() - start) / len(temporal)
    apartment = temporal["apartment"]["items"]
    assert [row["listings"] for row in apartment] == [8, 7, 5, 8]
    assert apartment[0]["price"]["median"] == 6_900_000
    assert apartment[2]["index"]["value"] is None
    assert (
        apartment[3]["index"]["value"]
        == 100 * apartment[3]["price"]["median"] / 6_900_000
    )
    assert [r["listings"] for r in temporal["residential_house"]["items"]] == [2] * 4
    assert temporal["land_parcel"]["unit"] == "per_sotka"
    query = {**path, "property_type": "apartment", "comparison_period": "2025-04-01"}
    spatial = api.post("monitoring/spatial-comparison", query)
    assert spatial["compatible_coverage"] and len(spatial["cells"]) == 1
    cell = spatial["cells"][0]
    assert cell["comparable"] and cell["listing_delta"] == 0
    assert cell["base"]["median"] == 6_900_000
    assert cell["median_delta"] == apartment[3]["price"]["median"] - 6_900_000
    assert spatial == api.post("monitoring/spatial-comparison", query)
    return {
        "snapshots": [item["snapshot"] for item in items],
        "listing_ids": references,
        "histories": histories,
        "time_series": temporal,
        "spatial": spatial,
        "measures_seconds": {
            "one_history_average": history_time,
            "one_series_average": temporal_time,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api", help="Loopback test API, on a separate port")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    parsed = urlparse(args.api)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.port in {None, 8001, 18001}
    ):
        parser.error("Use a separate loopback Phase 09 test API")
    with httpx.Client(
        base_url=args.api.rstrip("/") + "/api/v1/research/", timeout=60, trust_env=False
    ) as client:
        output = exercise(LocalResearch(client))
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"{datetime.now():%H:%M:%S} · monitoring gate completed")
