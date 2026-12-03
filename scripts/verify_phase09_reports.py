"""Verify authored demo reports on the local Phase 09 copy and save evidence."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from urllib.parse import urlparse

import httpx

from scripts.run_math_synthetic import LocalResearch


def call(client, path, expected):
    response = client.get(path)
    assert response.status_code == expected, (path, response.status_code)
    return response


def exercise(client, gate, lineage):
    api = LocalResearch(client)
    snapshot = gate["snapshots"][3]["dataset_version_id"]
    selection = gate["time_series"]["apartment"]["parameters"]
    latest = api.get(f"monitoring/series/{selection['series']}/listings")["items"]
    segment_rows = {}
    first_april = api.get(f"datasets/{snapshot}/records")["items"]
    for row in first_april:
        segment_rows.setdefault(row["property_type"], row["source_row"])
    assert len(latest) >= len(first_april)
    base = {"dataset_version_id": snapshot}
    anchor = {
        "dataset_version_id": lineage["source"],
        "source_row": lineage["source_row"],
        "ai_run_id": lineage["ai"]["original_run"],
        "spatial_run_id": lineage["spatial"]["saved"],
        "ml_experiment_id": lineage["ml"]["C"],
        "math_execution_id": lineage["math"]["scenario_execution"],
    }
    variants = {
        "quality": {"title": "Качество синтетического снимка", **base},
        "market": {
            "title": "Цены предложения · квартиры",
            **base,
            "property_type": "apartment",
            "currency": "RUB",
        },
        "monitoring": {
            "title": "Синтетический мониторинг · январь–апрель",
            "selection": selection,
        },
        "spatial": {
            "title": "Сравнение ячеек · январь и апрель",
            "selection": selection,
            "comparison_period": "2025-04-01",
        },
        "ai": {"title": "Доказательства AI · синтетическая запись", **anchor},
        "ml": {"title": "Эксперимент Ridge · синтетическая матрица", **anchor},
        "math": {"title": "Результаты математического сценария", **anchor},
    }
    documents = {}
    for kind, fields in variants.items():
        begin = perf_counter()
        saved = api.post("reports", {"kind": kind, **fields})
        elapsed = perf_counter() - begin
        assert saved["document"]["sections"][0]["status"] == "available", kind
        documents[kind] = evidence(client, saved, elapsed)
    variants = {
        "apartment": ("Паспорт квартиры · аналитическая запись", anchor),
        "residential_house": (
            "Паспорт жилого дома · аналитическая запись",
            {**base, "source_row": segment_rows["residential_house"]},
        ),
        "land_parcel": (
            "Паспорт земельного участка · аналитическая запись",
            {**base, "source_row": segment_rows["land_parcel"]},
        ),
        "apartment_history": (
            "Паспорт квартиры · история предложения",
            {**base, "source_row": segment_rows["apartment"]},
        ),
    }
    for name, (title, data) in variants.items():
        body = {"kind": "passport", "title": title, **data}
        if name == "apartment":
            body["include_analogs"] = True
        begin = perf_counter()
        preview = api.post("reports/preview", body)
        saved = api.post("reports", body)
        elapsed = perf_counter() - begin
        assert preview["sha256"] == saved["sha256"]
        doc = saved["document"]
        assert doc["identity"]["property_id"] is None
        assert doc["identity"]["property_type"] == name.removesuffix("_history")
        sections = {part["key"]: part for part in doc["sections"]}
        if name == "apartment":
            assert all(
                sections[key]["status"] == "available"
                for key in ("ai", "gis", "ml", "math")
            )
            result = sections["math"]["data"][0]["items"][0]
            assert result["baseline"] == 1 and result["value"] == 1.2
            assert sections["ml"]["data"][0]["id"] == anchor["ml_experiment_id"]
            assert sections["analogs"]["data"]["candidates"]
        if name == "land_parcel":
            profile = sections["profile"]["data"]
            assert profile["offer_per_sotka"] == profile["offer_per_m2"] * 100
        if name == "residential_house":
            attributes = sections["profile"]["data"]["attributes"]
            assert attributes["house_area"]["value"] != attributes["land_area"]["value"]
        if name == "apartment_history":
            assert sections["market_history"]["status"] == "available"
        documents[name] = evidence(client, saved, elapsed)
        if name == "land_parcel":
            family = saved["definition_id"]
            same = api.post(f"reports/{family}/versions", body)
            next_version = api.post(
                f"reports/{family}/versions",
                {**body, "title": title + " · версия вывода"},
            )
            assert same["id"] == saved["id"] and same["reused"]
            assert (
                next_version["version"] == 2
                and next_version["sha256"] != saved["sha256"]
            )
            older = call(client, f"reports/versions/{saved['id']}", 200).json()
            assert (
                older["sha256"] == saved["sha256"]
                and older["document"]["title"] == title
            )
    pending = client.post(
        "reports/preview",
        json={
            "kind": "passport",
            "title": "Контроль даты",
            "as_of": "2024-01-01",
            **base,
            "source_row": 1,
        },
    )
    assert pending.status_code == 422
    return documents


def evidence(client, saved, seconds):
    stem = "reports/versions/" + saved["id"] + "/export/"
    files = {
        fmt: len(call(client, stem + fmt, 200).content)
        for fmt in ("json", "csv", "html")
    }
    assert files["json"] and files["html"]
    return {key: saved[key] for key in ("id", "definition_id", "version", "sha256")} | {
        "seconds": seconds,
        "bytes": files,
        "sections": {
            part["key"]: part["status"] for part in saved["document"]["sections"]
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api")
    parser.add_argument("monitoring", type=Path)
    parser.add_argument("lineage", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    endpoint = urlparse(args.api)
    if (
        endpoint.scheme != "http"
        or endpoint.hostname != "127.0.0.1"
        or endpoint.port in {None, 8001, 18001}
    ):
        parser.error("Use a separate loopback Phase 09 test API")
    with httpx.Client(
        base_url=args.api.rstrip("/") + "/api/v1/research/", timeout=60, trust_env=False
    ) as client:
        data = exercise(
            client,
            json.loads(args.monitoring.read_text(encoding="utf-8-sig")),
            json.loads(args.lineage.read_text(encoding="utf-8-sig")),
        )
    args.output.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Verified {len(data)} report/passport documents")
