"""Exercise the running loopback API with the authored Phase 08 corpus."""

import csv
import io
import json
from time import monotonic, sleep
from uuid import uuid4

import httpx

from scripts.generate_ml_synthetic import FIELDS, synthetic_rows


def exercise():
    with httpx.Client(
        base_url="http://127.0.0.1:8001/api/v1/research/", timeout=45, trust_env=False
    ) as api:

        def request(method, path, **kwargs):
            response = api.request(method, path, **kwargs)
            if not response.is_success:
                raise RuntimeError(
                    f"{path}: {response.status_code} {response.json().get('code')}"
                )
            return response.json()

        def post(path, body):
            return request("POST", path, json=body)

        def poll(path, state):
            deadline = monotonic() + 85
            while monotonic() < deadline:
                result = request("GET", path)
                if result["status"] == state:
                    return result
                if result["status"] in {"failed", "stopped"}:
                    raise RuntimeError(
                        f"{path}: {result['status']} {result.get('error_code')}"
                    )
                sleep(0.25)
            raise RuntimeError(f"{path}: exceeded verification deadline")

        csv_input = io.StringIO(newline="")
        writer = csv.DictWriter(csv_input, fieldnames=FIELDS, delimiter=";")
        writer.writeheader()
        writer.writerows(synthetic_rows())
        preview = request(
            "POST",
            "uploads/preview",
            data={"synthetic": "true"},
            files={
                "file": (
                    "phase082-synthetic.csv",
                    csv_input.getvalue().encode(),
                    "text/csv",
                )
            },
        )
        imported = post(
            "imports",
            {
                "upload_id": preview["upload_id"],
                "name": "PHASE 08 · синтетический корпус",
                "mapping": preview["suggested_mapping"],
                "property_profile": {},
            },
        )
        source = imported["dataset_version_id"]
        status = poll("imports/" + imported["job_id"], "committed")
        if status["accepted"] != 324:
            raise RuntimeError(f"Expected 324 accepted cases, got {status['accepted']}")
        base_features = ["area_m2", "rooms", "built_year"]
        command = {
            "dataset_version_id": source,
            "property_type": "apartment",
            "feature_ids": base_features,
        }
        rows = request(
            "GET",
            f"gis/v1/datasets/{source}/features",
            params={"limit": 150, "property_type": "apartment"},
        )["features"]
        apartments = sorted(
            row["properties"]["source_row"] for row in rows if row["geometry"]
        )
        if len(apartments) != 108:
            raise RuntimeError(f"Expected 108 mapped apartments, got {len(apartments)}")
        ai_runs = []
        for offset in range(0, len(apartments), 5):
            run = post(
                "ai/runs",
                {
                    "dataset_version_id": source,
                    "request_key": str(uuid4()),
                    "mode": "rules",
                    "source_rows": apartments[offset : offset + 5],
                },
            )
            ai_id = run.get("run_id") or run["id"]
            evidence = poll(f"ai/runs/{ai_id}", "completed")
            ai_runs.append(ai_id)
            for target in evidence["targets"]:
                matching = [
                    c
                    for c in target["candidates"]
                    if c["attribute"] == "ceiling_m" and c["evidence"]
                ]
                if len(matching) != 1:
                    raise RuntimeError(
                        f"Missing ceiling evidence for synthetic row {target['source_row']}"
                    )
                post(
                    f"ai/runs/{ai_id}/candidates/{matching[0]['id']}/reviews",
                    {"decision": "accept"},
                )

        layer = post(
            f"gis/v1/datasets/{source}/layers",
            {
                "name": "Учебные точки метро",
                "source_reference": "Authored synthetic control layer",
                "license_note": "Synthetic fixture, project licence",
                "accuracy": "synthetic_fixture",
                "observed_on": "2024-12-01",
                "category": "transport",
                "complete_coverage": True,
                "coverage_bounds": [30.20, 59.86, 30.40, 59.99],
                "infrastructure_types": ["metro"],
                "synthetic": True,
                "allow_local": True,
                "document": {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {
                                "type": "Point",
                                "coordinates": [30.294, 59.93],
                            },
                            "properties": {
                                "infrastructure_type": "metro",
                                "label": "Учебная станция",
                            },
                        }
                    ],
                },
            },
        )
        layer_id = layer.get("layer_id") or layer["id"]
        spatial = [
            post(
                f"gis/v1/datasets/{source}/spatial/features",
                {"source_row": row, "layer_ids": [layer_id]},
            )["run_id"]
            for row in apartments
        ]
        all_features = [*base_features, "review_ceiling_m", "distance_to_metro_m"]
        feature = post(
            "features/datasets",
            {
                **command,
                "feature_ids": all_features,
                "ai_policy": "reviewed",
                "ai_run_ids": ai_runs,
                "spatial_run_ids": spatial,
            },
        )
        dataset = feature["id"]
        detail = request("GET", f"features/datasets/{dataset}")
        if any(detail["quality"]["features"][name]["missing"] for name in all_features):
            raise RuntimeError(
                f"Study features contain missing data: {detail['quality']['warnings']}"
            )
        configurations = {
            "A": ("ridge", base_features),
            "B": ("ridge", all_features[:-1]),
            "C": ("ridge", all_features),
            "linear": ("linear", base_features),
            "dummy": ("dummy", base_features),
            "kmeans": ("kmeans", all_features),
        }
        outputs = {}

        def experiment(dataset_id, key, algorithm, selected):
            job = post(
                "ml/experiments",
                {
                    "feature_dataset_id": dataset_id,
                    "features": selected,
                    "algorithm": algorithm,
                    "target": None if algorithm == "kmeans" else "offer_price",
                },
            )
            item = poll("ml/experiments/" + job["id"], "completed")
            result = item["result"]
            outputs[key] = {
                "id": item["id"],
                "resource_usage": item["resource_usage"],
                "artifact": item["artifact_manifest"],
                **{
                    k: v
                    for k, v in result.items()
                    if k not in {"points", "predictions"}
                },
            }

        for key, (algorithm, selected) in configurations.items():
            experiment(dataset, key, algorithm, selected)
        if len({outputs[key]["split_id"] for key in ("A", "B", "C")}) != 1:
            raise RuntimeError("Comparisons used different splits")
        for kind, keys in (
            (
                "residential_house",
                ["area_m2", "land_area_m2", "built_year", "electricity"],
            ),
            ("land_parcel", ["area_m2", "land_sotka", "electricity", "gas"]),
        ):
            segment = post(
                "features/datasets",
                {**command, "feature_ids": keys, "property_type": kind},
            )
            experiment(segment["id"], kind, "ridge", keys)
        return {
            "source": source,
            "feature_dataset": dataset,
            "ai_runs": ai_runs,
            "spatial_runs": spatial,
            "selection": all_features,
            "manifest_sha256": detail["recipe_sha256"],
            "experiments": outputs,
        }


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2, ensure_ascii=True))
