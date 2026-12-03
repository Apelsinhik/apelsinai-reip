"""Verify the authorized Phase 09H extension of the existing synthetic study."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

import httpx

from scripts.generate_ml_synthetic import FIELDS, synthetic_rows
from scripts.run_math_synthetic import LocalResearch
from scripts.verify_golden_path import exercise as prior_golden
from scripts.verify_golden_path import require

SERIES = "phase09h-extended-golden"
FOLLOWUP_DAY = "2025-07-15"
SEGMENTS = ("apartment", "residential_house", "land_parcel")
WINDOW = {
    "series": SERIES,
    "dataset_class": "synthetic",
    "property_type": "apartment",
    "currency": "RUB",
    "operation": "sale",
    "from_date": "2025-01-01",
    "to_date": "2025-07-31",
    "unit": "month",
    "base_period": "2025-01-01",
}


def add_followup(api, source, original):
    stream = io.StringIO(newline="")
    rows = csv.DictWriter(stream, fieldnames=FIELDS, delimiter=";")
    rows.writeheader()
    items = {}
    for row in synthetic_rows():
        kind = row["property_type"]
        group = items.setdefault(kind, [])
        if len(group) == 4:
            continue
        group.append(row)
        rows.writerow(
            {**row, "observed_at": FOLLOWUP_DAY, "price": row["price"] + 150_000}
        )
    require(
        set(items) == set(SEGMENTS)
        and all(len(group) == 4 for group in items.values()),
        "Follow-up corpus coverage differs",
    )
    payload = stream.getvalue().encode()
    uploaded = api.call(
        "POST",
        "uploads/preview",
        data={"synthetic": "true"},
        files={"file": ("phase09h-authored-followup.csv", payload, "text/csv")},
    )
    job = api.post(
        "imports",
        {
            "upload_id": uploaded["upload_id"],
            "name": "PHASE 09H — повторные наблюдения",
            "mapping": original["mapping"],
            "property_profile": original["property_profile"],
        },
    )
    version = job["dataset_version_id"]
    result = api.poll("imports/" + job["job_id"], "committed")
    require(
        result["accepted"] == 12 and result["quarantined"] == 0,
        "Follow-up quality differs",
    )
    dataset = api.get("datasets/" + version)
    require(
        dataset["dataset_class"] == "synthetic"
        and dataset["source_sha256"] == hashlib.sha256(payload).hexdigest(),
        "Follow-up lineage differs",
    )
    scope = {"coverage_key": SERIES, "region": "Синтетический Санкт-Петербург"}
    before = api.post(
        "monitoring/snapshots",
        {
            "dataset_version_id": source,
            "series": SERIES,
            "coverage": "partial",
            "scope": scope,
        },
    )
    after = api.post(
        "monitoring/snapshots",
        {
            "dataset_version_id": version,
            "series": SERIES,
            "coverage": "partial",
            "scope": scope,
            "observed_at": FOLLOWUP_DAY + "T00:00:00Z",
        },
    )
    return {
        "version": version,
        "import": job["job_id"],
        "sha256": dataset["source_sha256"],
        "snapshots": [before["id"], after["id"]],
    }


def actual_histories(api, source, followup):
    base = {kind: 1 + 108 * index for index, kind in enumerate(SEGMENTS)}
    history = {}
    listing_api = "monitoring/series/" + SERIES + "/listings"
    items = api.get(listing_api)["items"]
    for segment, row in base.items():
        record = api.get(f"datasets/{source}/records/{row}")
        external_id = record["source_listing_id"]
        listing = next(item for item in items if item["external_id"] == external_id)
        info = api.get(listing_api + "/" + listing["listing_id"])
        records = info["observations"]
        require(
            len(records) == 2
            and [item["dataset_version_id"] for item in records] == [source, followup],
            "Observation chain differs for " + segment,
        )
        require(
            records[0]["source_row"] == row
            and records[0]["fields"]["property_type"] == segment
            and all(item["external_id"] == external_id for item in records),
            "Observation identity differs for " + segment,
        )
        price = info["price_history"][0]
        require(
            price["absolute_change"] == 150_000
            and price["changes"] == 1
            and all(
                item["type"] not in {"not_observed", "sold"} for item in info["events"]
            ),
            "Change or coverage calculation differs for " + segment,
        )
        history[segment] = {
            "listing": info["listing_id"],
            "external_id": external_id,
            "ids": [item["observation_id"] for item in records],
            "base_row": row,
            "baseline": price["first"],
            "current": price["last"],
            "difference": price["absolute_change"],
            "per_sotka": price["items"][-1]["per_sotka"],
        }
    return history


def save_document(api, body):
    preview = api.post("reports/preview", body)
    kind = "passport" if body["kind"] == "passport" else "report"
    existing = api.get("reports", params={"kind": kind})["items"]
    same = next(
        (
            item
            for item in existing
            if item["sha256"] == preview["sha256"] and item["title"] == body["title"]
        ),
        None,
    )
    saved = (
        api.get("reports/versions/" + same["id"]) if same else api.post("reports", body)
    )
    require(
        saved["sha256"] == preview["sha256"], "The preview and saved document differ."
    )
    exact = api.get("reports/versions/" + saved["id"])
    require(exact["sha256"] == saved["sha256"], "Saved contents differ.")
    paths = "reports/versions/" + saved["id"] + "/export/"
    payload = {
        fmt: api.client.get(paths + fmt).raise_for_status().content
        for fmt in ("json", "csv", "html")
    }
    require(
        json.loads(payload["json"])["sha256"] == saved["sha256"]
        and b"<!doctype html>" in payload["html"]
        and payload["csv"].startswith(b"\xef\xbb\xbf"),
        "Export content differs.",
    )
    return {
        "id": saved["id"],
        "family": saved["definition_id"],
        "sha256": saved["sha256"],
        "kind": body["kind"],
        "version": saved["version"],
        "sections": {
            part["key"]: part["status"] for part in saved["document"]["sections"]
        },
        "sizes": {fmt: len(value) for fmt, value in payload.items()},
    }, saved["document"]


def verify_reports(api, golden, histories):
    source = golden["source"]
    anchor = {"dataset_version_id": source, "source_row": golden["source_row"]}
    lineage = {
        "ai_run_id": golden["ai"]["original_run"],
        "spatial_run_id": golden["spatial"]["saved"],
        "ml_experiment_id": golden["ml"]["C"],
        "math_execution_id": golden["math"]["scenario_execution"],
    }
    requests = {
        "quality": {
            "dataset_version_id": source,
            "title": "09H — качество авторского корпуса",
        },
        "market": {
            "dataset_version_id": source,
            "title": "09H — цены предложения квартир",
            "property_type": "apartment",
            "currency": "RUB",
        },
        "monitoring": {
            "title": "09H — повторные наблюдения авторского корпуса",
            "selection": WINDOW,
        },
        "spatial": {
            **anchor,
            "spatial_run_id": lineage["spatial_run_id"],
            "title": "09H — пространственные признаки",
        },
        "ai": {
            **anchor,
            "ai_run_id": lineage["ai_run_id"],
            "title": "09H — доказательства AI",
        },
        "ml": {
            **anchor,
            "ml_experiment_id": lineage["ml_experiment_id"],
            "title": "09H — сохранённый эксперимент Ridge",
        },
        "math": {
            **anchor,
            "math_execution_id": lineage["math_execution_id"],
            "title": "09H — взвешенный сценарий",
        },
    }
    reports = {}
    for kind, params in requests.items():
        reports[kind], _ = save_document(api, {"kind": kind, **params})
        require(
            reports[kind]["sections"].get(kind) == "available",
            f"Report {kind} is not available",
        )
    passports = {}
    titles = {
        "apartment": "Паспорт квартиры",
        "residential_house": "Паспорт жилого дома",
        "land_parcel": "Паспорт земельного участка",
    }
    for key in SEGMENTS:
        body = {
            "kind": "passport",
            "title": "09H — " + titles[key],
            "dataset_version_id": source,
            "source_row": histories[key]["base_row"],
        }
        if key == "apartment":
            body.update(lineage, include_analogs=True)
        proof, passport = save_document(api, body)
        identity = passport["identity"]
        parts = {part["key"]: part for part in passport["sections"]}
        require(
            identity["property_type"] == key
            and identity["dataset_version"] == source
            and identity["source_listing_id"] == histories[key]["external_id"]
            and identity["observation_id"] == histories[key]["ids"][0],
            "Passport identity differs for " + key,
        )
        market = parts["market_history"]["data"]
        require(
            market["listing_id"] == histories[key]["listing"]
            and market["price_history"][0]["absolute_change"] == 150_000,
            "Passport does not include the linked price history",
        )
        if key == "apartment":
            require(
                all(
                    parts[name]["status"] == "available"
                    for name in ("ai", "gis", "ml", "math", "analogs")
                ),
                "Apartment passport lacks a saved component",
            )
            require(
                parts["ai"]["data"][0]["id"] == lineage["ai_run_id"]
                and parts["gis"]["data"]["saved_runs"][0]["run_id"]
                == lineage["spatial_run_id"]
                and parts["ml"]["data"][0]["id"] == lineage["ml_experiment_id"],
                "Apartment passport component references differ",
            )
            math = parts["math"]["data"][0]
            require(
                math["id"] == lineage["math_execution_id"]
                and math["items"][0]["value"] == 1.2,
                "Apartment analytical result differs",
            )
        if key == "land_parcel":
            require(
                parts["profile"]["data"]["offer_per_sotka"] is not None,
                "Price per sotka missing",
            )
        passports[key] = proof
    return reports, passports


def execute(api, baseline):
    golden = prior_golden(api, baseline)
    source = golden["source"]
    followup = add_followup(api, source, api.get("datasets/" + source))
    histories = actual_histories(api, source, followup["version"])
    market = api.post("monitoring/time-series", WINDOW)
    require(market["items"][-1]["listings"] == 4, "Follow-up market population differs")
    reports, passports = verify_reports(api, golden, histories)
    return {
        "golden": golden,
        "followup": followup,
        "histories": histories,
        "reports": reports,
        "passports": passports,
        "july_listings": market["items"][-1]["listings"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline_manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    baseline = json.loads(args.baseline_manifest.read_text(encoding="utf-8-sig"))
    with httpx.Client(
        base_url="http://127.0.0.1:8001/api/v1/research/", timeout=125, trust_env=False
    ) as connection:
        result = execute(LocalResearch(connection), baseline)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(json.dumps({key: part["id"] for key, part in result["passports"].items()}))
