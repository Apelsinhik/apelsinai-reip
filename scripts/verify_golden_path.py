"""Verify the saved synthetic Phase 08 study through the main local API."""

import argparse
import csv
import hashlib
import io
import json
import math
import sys
from pathlib import Path
from uuid import UUID, uuid5

import httpx

from scripts.generate_ml_synthetic import FIELDS, synthetic_rows
from scripts.run_math_synthetic import LocalResearch


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def replay_import(api, source, original):
    require(
        original["dataset_class"] == "synthetic", "A synthetic baseline is required"
    )
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS, delimiter=";")
    writer.writeheader()
    writer.writerows(synthetic_rows())
    payload = stream.getvalue().encode()
    require(
        hashlib.sha256(payload).hexdigest() == original["source_sha256"],
        "Authored CSV differs",
    )
    receipt = api.call(
        "POST",
        "uploads/preview",
        data={"synthetic": "true"},
        files={"file": (original["source_name"], payload, "text/csv")},
    )
    job = api.post(
        "imports",
        {
            "upload_id": receipt["upload_id"],
            "name": original["name"],
            "mapping": original["mapping"],
            "property_profile": original["property_profile"],
        },
    )
    require(
        job["reused"] and job["dataset_version_id"] == source,
        "Import did not resolve to the saved version",
    )
    finished = api.poll("imports/" + job["job_id"], "committed")
    quality = api.get(f"datasets/{source}/quality")
    require(
        finished["accepted"] == 324 and quality["accepted"] == 324,
        "Import or DQ totals differ",
    )
    require(
        set(quality["property_counts"])
        == {"apartment", "residential_house", "land_parcel"},
        "Segment counts differ",
    )
    return job["job_id"], quality


def verify_evidence(api, source, feature, record, row):
    recipe = feature["manifest"]["recipe"]
    run_id = next(
        identity
        for identity in recipe["ai_run_ids"]
        if any(
            item["source_row"] == row
            for item in api.get("ai/runs/" + identity)["targets"]
        )
    )
    run = api.get("ai/runs/" + run_id)
    target = next(item for item in run["targets"] if item["source_row"] == row)
    require(
        run["dataset_version_id"] == source
        and target["description"] == record["description"],
        "AI evidence source differs",
    )
    reviews = {tuple(item[:2]) for item in feature["manifest"]["review_ids"]}
    candidate = next(
        item
        for item in target["candidates"]
        if item["attribute"] == "ceiling_m"
        and item["reviews"]
        and (item["id"], item["reviews"][0]["id"]) in reviews
    )
    require(
        candidate["review_state"] == "operator_selected"
        and candidate["evidence_state"] == "evidence_validated",
        "Saved human decision or evidence is absent",
    )
    require(
        all(
            record["description"][span["start"] : span["end"]] == span["quote"]
            for span in candidate["evidence"]
        ),
        "Evidence spans differ from the admitted CSV",
    )
    fresh = api.post(
        "ai/runs",
        {
            "dataset_version_id": source,
            "request_key": str(uuid5(UUID(source), "phase083h-golden-rules")),
            "mode": "rules",
            "source_rows": [row],
        },
    )
    reproduced = api.poll("ai/runs/" + fresh["id"], "completed")
    current = reproduced["targets"][0]["candidates"]
    require(
        any(
            item["attribute"] == candidate["attribute"]
            and item["normalized_value"] == candidate["normalized_value"]
            and item["evidence"] == candidate["evidence"]
            for item in current
        ),
        "Rule replay differs",
    )
    return {
        "original_run": run_id,
        "rule_replay": fresh["id"],
        "candidate": candidate["id"],
        "review": candidate["reviews"][0]["id"],
        "review_state": candidate["review_state"],
    }


def verify_search(api, source, row):
    path = f"datasets/{source}/semantic"
    index = api.get(path + "/index")
    if index["status"] != "ready":
        api.call("POST", path + "/index")
        index = api.get(path + "/index")
    require(index["status"] == "ready", "Semantic index is unavailable")
    filters = {"property_type": "apartment"}
    outcomes = {}
    for mode, criteria in (
        ("search", {"query": "Высота потолка в синтетической квартире"}),
        ("similar", {"source_row": row}),
        ("analogs", {"source_row": row}),
    ):
        result = api.post(
            path + "/search", {"mode": mode, "filters": filters, "limit": 4, **criteria}
        )
        require(
            bool(result["items"])
            and all(item["property_type"] == "apartment" for item in result["items"]),
            "Semantic search returned an incompatible result: " + mode,
        )
        outcomes[mode] = [item["source_row"] for item in result["items"]]
    return {
        "profile": index["profile"],
        "records": index["records"],
        "outcomes": outcomes,
    }


def verify_spatial(api, source, feature, row):
    root = f"gis/v1/datasets/{source}/spatial"
    provenance = next(
        item
        for item in feature["manifest"]["spatial_runs"]
        if item["source_row"] == row
    )
    saved = api.get(root + "/features/" + provenance["id"])
    require(
        saved["dataset_version"] == source and saved["source_row"] == row,
        "Spatial anchor differs",
    )
    replay = api.post(
        root + "/features",
        {
            "source_row": row,
            "radius_m": saved["radius_m"],
            "layer_ids": feature["manifest"]["layer_ids"],
        },
    )
    distance = lambda item: next(
        field["value"]
        for field in item["features"]
        if field["name"] == "distance_to_metro_m"
    )
    matrix_row = next(item for item in feature["items"] if item["source_row"] == row)
    require(
        math.isclose(distance(saved), distance(replay))
        and math.isclose(distance(saved), matrix_row["distance_to_metro_m"]),
        "Distance differs between spatial calculation and feature Parquet",
    )
    return {
        "saved": provenance["id"],
        "replayed": replay["run_id"],
        "distance_m": distance(replay),
    }


def calculate_scenarios(api, feature, experiment, row):
    dataset = feature["id"]
    values = {
        "feature_dataset_id": dataset,
        "property_type": "apartment",
        "author": "APELSINAI",
        "result_type": "index",
        "restrictions": "Авторская синтетика. Аналитический индекс для инженерной проверки.",
    }
    weighted = api.definition(
        dataset,
        "08.3H · Проверка сохранённой ML-шкалы",
        "weighted_index",
        purpose="predictive",
        result_type="index",
        features=["area_m2", "review_ceiling_m", "distance_to_metro_m"],
        factors={
            "area": {"input": "area_m2", "method": "min_max", "weight": 2},
            "ceiling": {"input": "review_ceiling_m", "method": "min_max"},
            "metro": {
                "input": "distance_to_metro_m",
                "method": "min_max",
                "direction": "cost",
            },
        },
        training_experiment_id=experiment["id"],
    )
    train = weighted["definition"]["training_basis"]
    require(
        train["id"] == experiment["id"]
        and train["sha256"] == experiment["result"]["split_id"]
        and train["rows"] == experiment["result"]["split_counts"]["train"],
        "Saved ML train partition was not consumed",
    )
    index = api.execution(weighted["id"], source_rows=[row])
    definition = {
        "name": "08.3H · Сценарий синтетического индекса",
        "model_type": "scenario",
        "purpose": "scenario",
        "dependencies": {"prior_index": weighted["id"]},
        "expression": "(1 + prior_index) * scale",
        "parameters": {"scale": {"value": 1, "minimum": 0.5, "maximum": 2}},
        **values,
    }
    scenario_model = api.post("math/definitions", {"definition": definition})
    identity = scenario_model["id"]
    baseline = api.post(
        "math/scenarios",
        {
            "definition_id": identity,
            "scenario": {"name": "Базовый", "kind": "baseline"},
        },
    )
    alternative = api.post(
        "math/scenarios",
        {
            "definition_id": identity,
            "scenario": {
                "name": "Масштаб 1,2",
                "kind": "alternative",
                "parameters": {"scale": 1.2},
                "assumptions": "Синтетическое изменение масштаба.",
            },
        },
    )
    comparison = api.execution(
        identity,
        scenario_id=baseline["id"],
        alternative_id=alternative["id"],
        source_rows=[row],
    )
    item = comparison["first"]
    require(
        math.isclose(item["baseline"], 1 + index["first"]["value"])
        and math.isclose(item["relative_pct"], 20),
        "Scenario did not use the upstream mathematical result",
    )
    checked = api.get(
        "math/executions/" + comparison["id"] + "/rows", params={"export": "json"}
    )
    require(checked["items"] == [item], "Export differs from the saved calculation")
    return {
        "index_definition": weighted["id"],
        "index_execution": index["id"],
        "train_rows": train["rows"],
        "scenario_definition": identity,
        "scenario_version": scenario_model["version"],
        "baseline_scenario": baseline["id"],
        "alternative_scenario": alternative["id"],
        "scenario_execution": comparison["id"],
        "baseline": item["baseline"],
        "alternative": item["value"],
        "relative_pct": item["relative_pct"],
        "result_sha256": comparison["manifest"]["rows_sha256"],
    }


def exercise(api, evidence):
    source = evidence["source"]
    dataset = f"datasets/{source}"
    original = api.get(dataset)
    job_id, quality = replay_import(api, source, original)
    row = 1
    record = api.get(dataset + "/records/" + str(row))
    require(
        record["source_row"] == row
        and record["property_type"] == "apartment"
        and record["provenance"],
        "Registry provenance differs",
    )
    feature = api.get("features/datasets/" + evidence["feature_dataset"])
    require(
        feature["dataset_version_id"] == source
        and feature["recipe_sha256"] == evidence["manifest_sha256"]
        and feature["manifest"]["source_sha256"] == original["source_sha256"],
        "Feature lineage differs",
    )
    ai = verify_evidence(api, source, feature, record, row)
    search = verify_search(api, source, row)
    spatial = verify_spatial(api, source, feature, row)
    replay = api.post("features/datasets", feature["manifest"]["recipe"])
    require(
        replay["reused"] and replay["id"] == feature["id"],
        "Feature materialization did not resolve to the saved snapshot",
    )
    experiments = {}
    for label, algorithm in (
        ("C", "ridge"),
        ("linear", "linear"),
        ("kmeans", "kmeans"),
    ):
        result = api.get("ml/experiments/" + evidence["experiments"][label]["id"])
        require(
            result["status"] == "completed"
            and result["feature_dataset_id"] == feature["id"]
            and result["command"]["feature_manifest_sha256"] == feature["recipe_sha256"]
            and result["command"]["algorithm"] == algorithm
            and result["artifact_manifest"]
            == evidence["experiments"][label]["artifact"],
            "Saved ML artifact differs: " + label,
        )
        experiments[label] = result
    analytical = calculate_scenarios(api, feature, experiments["C"], row)
    return {
        "source": source,
        "source_sha256": original["source_sha256"],
        "import_job": job_id,
        "quality": quality,
        "source_row": row,
        "source_listing_id": record["source_listing_id"],
        "ai": ai,
        "semantic": search,
        "spatial": spatial,
        "feature": feature["id"],
        "feature_manifest_sha256": feature["recipe_sha256"],
        "ml": {name: item["id"] for name, item in experiments.items()},
        "math": analytical,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline_manifest", type=Path)
    args = parser.parse_args()
    try:
        baseline = json.loads(args.baseline_manifest.read_text(encoding="utf-8-sig"))
        with httpx.Client(
            base_url="http://127.0.0.1:8001/api/v1/research/",
            timeout=125,
            trust_env=False,
        ) as connection:
            print(
                json.dumps(
                    exercise(LocalResearch(connection), baseline),
                    indent=2,
                    ensure_ascii=True,
                )
            )
    except (
        httpx.HTTPError,
        OSError,
        KeyError,
        StopIteration,
        RuntimeError,
        ValueError,
    ) as failure:
        print("Golden path stopped:", str(failure), file=sys.stderr)
        sys.exit(1)
