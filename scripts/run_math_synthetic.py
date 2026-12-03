"""Reproduce Phase 08.3 studies on a running, explicitly local REIP API."""

import argparse
import csv
import io
import json
import sys
from time import monotonic, perf_counter, sleep
from uuid import uuid4

import httpx


class LocalResearch:
    def __init__(self, client):
        self.client = client

    def call(self, method, path, **kwargs):
        response = self.client.request(method, path, **kwargs)
        if not response.is_success:
            code = (
                response.json().get("code")
                if response.headers.get("content-type", "").startswith(
                    "application/json"
                )
                else None
            )
            raise RuntimeError(f"{path}: HTTP {response.status_code}, {code}")
        return response.json()

    def get(self, path, **kwargs):
        return self.call("GET", path, **kwargs)

    def post(self, path, body):
        return self.call("POST", path, json=body)

    def poll(self, path, terminal):
        deadline = monotonic() + 85
        while monotonic() < deadline:
            result = self.get(path)
            if result["status"] == terminal:
                return result
            if result["status"] in {"failed", "stopped"}:
                raise RuntimeError(
                    f"{path}: {result['status']}, {result['error_code']}"
                )
            sleep(0.3)
        raise RuntimeError(f"{path}: exceeded local deadline")

    def data(self, count):
        tag = uuid4().hex[:12]
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            (
                "source_listing_id",
                "property_type",
                "price",
                "area",
                "living_area",
                "rooms",
                "built_year",
                "currency",
                "latitude",
                "longitude",
                "spatial_accuracy",
                "observed_at",
                "address",
                "description",
            )
        )
        for i in range(count):
            size = 40 + (i % 87)
            writer.writerow(
                (
                    f"MATH-{tag}-{i}",
                    "apartment",
                    4_000_000 + size * 70_000 + i * 203,
                    size,
                    round(size * 0.66, 2),
                    1 + i % 5,
                    1980 + i % 44,
                    "RUB",
                    59.929 + (i % 12) * 0.0009,
                    30.29 + (i % 10) * 0.0015,
                    "synthetic_fixture",
                    "2025-08-01",
                    f"Учебный квартал {tag}, корпус {i // 2 + 1}",
                    f"Синтетическое объявление. Высота потолка {2.55 + 0.15 * (i % 4):.2f} м.",
                )
            )
        preview = self.call(
            "POST",
            "uploads/preview",
            data={"synthetic": "true"},
            files={
                "file": ("phase083-control.csv", stream.getvalue().encode(), "text/csv")
            },
        )
        launched = self.post(
            "imports",
            {
                "upload_id": preview["upload_id"],
                "name": f"PHASE 08.3 · синтетика {count:,}".replace(",", " "),
                "mapping": preview["suggested_mapping"],
                "property_profile": {},
            },
        )
        status = self.poll("imports/" + launched["job_id"], "committed")
        assert status["accepted"] == count, status["accepted"]
        return launched["dataset_version_id"]

    def features(self, source, keys, **extra):
        return self.post(
            "features/datasets",
            {
                "dataset_version_id": source,
                "property_type": "apartment",
                "feature_ids": keys,
                **extra,
            },
        )["id"]

    def definition(self, feature, name, model_type, **extra):
        return self.post(
            "math/definitions",
            {
                "definition": {
                    "feature_dataset_id": feature,
                    "property_type": "apartment",
                    "model_type": model_type,
                    "name": name,
                    "author": "APELSINAI synthetic trial",
                    "restrictions": "Учебные предположения и синтетический источник.",
                    **extra,
                }
            },
        )

    def execution(self, identity, **extra):
        started = perf_counter()
        request = {"definition_id": identity, **extra}
        queued = self.post("math/executions", request)
        url = "math/executions/" + queued["id"]
        result = self.poll(url, "completed")
        wall = round(perf_counter() - started, 3)
        started = perf_counter()
        details = self.get(url + "/rows")
        reopen = round(perf_counter() - started, 3)
        return {
            "id": queued["id"],
            "wall_seconds": wall,
            "reopen_seconds": reopen,
            "storage_bytes": result["artifact"]["size_bytes"],
            "report": result["result"]["report"],
            "manifest": result["result"]["manifest"],
            "usage": result["resource_usage"],
            "first": details["items"][0],
        }


def fixed(key, low, high, weight=1, direction="benefit"):
    return {
        "input": key,
        "method": "fixed",
        "lower": low,
        "upper": high,
        "weight": weight,
        "direction": direction,
    }


def enrich(research, source, count):
    gis = f"gis/v1/datasets/{source}"
    properties = [
        ("metro", [30.3, 59.94]),
        ("school", [30.303, 59.935]),
        ("school", [30.294, 59.931]),
        ("shop", [30.298, 59.935]),
        ("shop", [30.306, 59.931]),
    ]
    layer = research.post(
        gis + "/layers",
        {
            "name": "Учебная инфраструктура 08.3",
            "source_reference": "Authored synthetic control layer",
            "license_note": "Synthetic fixture, project license",
            "accuracy": "synthetic_fixture",
            "observed_on": "2025-06-01",
            "category": "transport",
            "complete_coverage": True,
            "coverage_bounds": [30.18, 59.85, 30.42, 60.01],
            "infrastructure_types": ["metro", "school", "shop"],
            "synthetic": True,
            "allow_local": True,
            "document": {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": coords},
                        "properties": {
                            "infrastructure_type": kind,
                            "label": "Учебный объект " + str(i),
                        },
                    }
                    for i, (kind, coords) in enumerate(properties)
                ],
            },
        },
    )
    layer_id = layer.get("layer_id") or layer["id"]
    spatial = [
        research.post(
            gis + "/spatial/features",
            {"source_row": row, "radius_m": 2000, "layer_ids": [layer_id]},
        )["run_id"]
        for row in range(1, count + 1)
    ]
    ai = research.post(
        "ai/runs",
        {
            "dataset_version_id": source,
            "request_key": str(uuid4()),
            "mode": "rules",
            "source_rows": [1, 2, 3, 4, 5],
        },
    )
    run = research.poll("ai/runs/" + ai["id"], "completed")
    for target in run["targets"]:
        candidates = [
            c
            for c in target["candidates"]
            if c["attribute"] == "ceiling_m" and c["evidence"]
        ]
        assert len(candidates) == 1
        research.post(
            f"ai/runs/{ai['id']}/candidates/{candidates[0]['id']}/reviews",
            {"decision": "accept"},
        )
    return spatial, ai["id"], layer_id


def indexes(research, feature):
    out = {}
    transport = research.definition(
        feature,
        "001 · Транспортная доступность",
        "weighted_index",
        features=["distance_to_metro_m"],
        result_type="index",
        purpose="expert",
        factors={"metro": fixed("distance_to_metro_m", 0, 2000, 1, "cost")},
    )
    infrastructure = research.definition(
        feature,
        "002 · Доступность инфраструктуры",
        "scoring",
        features=["schools_within_1000m", "shops_within_500m"],
        result_type="score",
        purpose="expert",
        factors={
            "schools": fixed("schools_within_1000m", 0, 2, 3),
            "shops": fixed("shops_within_500m", 0, 2, 2),
        },
    )
    quality = research.definition(
        feature,
        "003 · Качество недвижимости",
        "weighted_index",
        features=["building_age", "living_area_share", "review_ceiling_m"],
        result_type="index",
        purpose="expert",
        missing="redistribute",
        factors={
            "age": fixed("building_age", 0, 55, 4, "cost"),
            "living": fixed("living_area_share", 0, 1, 4),
            "ceiling": fixed("review_ceiling_m", 2.4, 3.4, 2),
        },
    )
    composite = research.definition(
        feature,
        "004 · Привлекательность недвижимости",
        "weighted_index",
        result_type="index",
        purpose="expert",
        dependencies={
            "transport": transport["id"],
            "infrastructure": infrastructure["id"],
            "quality": quality["id"],
        },
        factors={
            "mobility": fixed("transport", 0, 1, 4),
            "services": fixed("infrastructure", 0, 1, 3),
            "quality": fixed("quality", 0, 1, 3),
        },
    )
    for key, definition in (
        ("transport", transport),
        ("infrastructure", infrastructure),
        ("quality", quality),
        ("composite", composite),
    ):
        out[key] = {
            "definition": definition["id"],
            "run": research.execution(definition["id"]),
        }
    return out


def adjustment(research, feature):
    model = research.definition(
        feature,
        "Расчётная корректировка · учебный пример",
        "adjustment",
        purpose="scenario",
        features=["area_m2"],
        expression="area_m2 * unit_cost",
        currency="RUB",
        result_type="money",
        output_unit="RUB",
        parameters={
            "unit_cost": {
                "value": 100_000,
                "unit": "RUB/m²",
                "minimum": 80_000,
                "maximum": 140_000,
            },
            "size_limit": {"value": 45, "unit": "m²"},
        },
        coefficients={
            "size_factor": {
                "name": "Размерная поправка",
                "value": 1.10,
                "operation": "multiply",
                "condition": "area_m2 > size_limit",
                "minimum": 0.9,
                "maximum": 1.3,
                "source": "Учебное условие",
                "justification": "Для контроля последовательности.",
            },
            "premium": {
                "name": "Условная надбавка",
                "value": 50_000,
                "operation": "add",
                "unit": "RUB",
                "cap_max": 15_000_000,
                "minimum": 0,
                "maximum": 150_000,
                "source": "Учебная шкала",
                "justification": "Для контроля денежной поправки.",
            },
        },
        coefficient_order=["size_factor", "premium"],
    )
    math_id = model["id"]
    control = research.execution(math_id, source_rows=[1])
    assert control["first"]["value"] == 4_050_000
    baseline = research.post(
        "math/scenarios",
        {
            "definition_id": math_id,
            "scenario": {"name": "Базовое предположение", "kind": "baseline"},
        },
    )
    alternative = research.post(
        "math/scenarios",
        {
            "definition_id": math_id,
            "scenario": {
                "name": "Другой коэффициент и надбавка",
                "kind": "alternative",
                "assumptions": "Учебные допущения по коэффициенту и фиксированной надбавке.",
                "coefficients": {"size_factor": 1.03, "premium": 100_000},
            },
        },
    )
    comparison = research.execution(
        math_id, scenario_id=baseline["id"], alternative_id=alternative["id"]
    )
    sensitivity = research.execution(
        math_id,
        scenario_id=baseline["id"],
        sweeps=[
            {
                "field": "parameters",
                "key": "unit_cost",
                "minimum": 90000,
                "maximum": 110000,
                "step": 5000,
            },
            {
                "field": "coefficients",
                "key": "size_factor",
                "minimum": 0.95,
                "maximum": 1.25,
                "step": 0.05,
            },
        ],
    )
    return {
        "definition": math_id,
        "control": control,
        "comparison": comparison,
        "sensitivity": sensitivity,
    }


def benchmark(research, source, feature, count):
    control = {
        "feature_dataset_id": feature,
        "property_type": "apartment",
        "model_type": "formula",
        "name": f"Контроль линейной формулы · {count}",
        "features": ["area_m2"],
        "expression": "area_m2 * factor",
        "output_unit": "m²",
        "parameters": {"factor": {"value": 2.5, "minimum": 1, "maximum": 4}},
    }
    preview = research.post("math/definitions/preview", control)
    model = research.post("math/definitions", {"definition": control})
    result = research.execution(model["id"])
    assert result["report"]["valid"] == count and result["first"]["value"] == 100
    replay = research.post("math/executions", {"definition_id": model["id"]})
    assert replay["reused"] and replay["id"] == result["id"]
    return {
        "source": source,
        "feature": feature,
        "definition": model["id"],
        "family": model["model_id"],
        "validation_ms": preview["validation_ms"],
        "run": result,
        "replayed": True,
        "command": control,
    }


def exercise(research):
    source = research.data(100)
    spatial, ai, layer = enrich(research, source, 100)
    keys = [
        "area_m2",
        "building_age",
        "living_area_share",
        "review_ceiling_m",
        "distance_to_metro_m",
        "schools_within_1000m",
        "shops_within_500m",
    ]
    feature = research.features(
        source, keys, spatial_run_ids=spatial, ai_run_ids=[ai], ai_policy="reviewed"
    )
    output = {
        "index_source": source,
        "index_feature": feature,
        "synthetic_layer": layer,
        "indexes": indexes(research, feature),
        "adjustment": adjustment(research, feature),
        "performance": {},
    }
    for count in (100, 1000, 10000):
        sample = source if count == 100 else research.data(count)
        matrix = feature if count == 100 else research.features(sample, ["area_m2"])
        output["performance"][str(count)] = benchmark(research, sample, matrix, count)
        print(f"Completed controlled batch {count}", file=sys.stderr, flush=True)
    origin = output["performance"]["100"]
    revision = research.post(
        "math/definitions/" + origin["family"] + "/versions",
        {
            "definition": {
                **origin["command"],
                "description": "Повтор определения для независимой проверки расчёта",
            }
        },
    )
    repeated = research.execution(revision["id"])
    assert (
        repeated["manifest"]["rows_sha256"] == origin["run"]["manifest"]["rows_sha256"]
        and repeated["id"] != origin["run"]["id"]
    )
    assert research.get("math/definitions/" + origin["definition"])["version"] == 1
    output["independent_repeat"] = {
        "version": revision["version"],
        "id": repeated["id"],
        "rows_sha256": repeated["manifest"]["rows_sha256"],
    }
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, choices=(8001, 18001), default=8001)
    arguments = parser.parse_args()
    with httpx.Client(
        base_url=f"http://127.0.0.1:{arguments.api_port}/api/v1/research/",
        timeout=35,
        trust_env=False,
    ) as client:
        print(json.dumps(exercise(LocalResearch(client)), indent=2, ensure_ascii=True))
