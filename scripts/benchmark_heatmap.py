"""Measure full-coverage aggregate queries on the reproducible local GIS grids."""

import json
from statistics import median
from threading import Event, Thread

import httpx

from scripts.benchmark_gis import API, DATA, SIZES, _resources, _wait, grid


def benchmark(client: httpx.Client, size: int) -> dict:
    name = f"phase07-benchmark-{size}.csv"
    preview = (
        client.post(
            "/uploads/preview",
            data={"synthetic": "true"},
            files={"file": (name, grid(size), "text/csv")},
        )
        .raise_for_status()
        .json()
    )
    job = (
        client.post(
            "/imports",
            json={
                "upload_id": preview["upload_id"],
                "name": f"Синтетическая сетка GIS · {size}",
                "mapping": preview["suggested_mapping"],
                "property_profile": {},
            },
        )
        .raise_for_status()
        .json()
    )
    _wait(client, job["job_id"])
    version = job["dataset_version_id"]
    route = f"/gis/v1/datasets/{version}/heatmap"
    parameters = {"bbox": "30.13,59.1,30.21,59.18", "cell_m": 500}

    def query(**updates):
        return client.get(route, params={**parameters, **updates}).raise_for_status()

    stop = Event()
    samples = {"host_cpu_percent": [], "host_available_mib": []}
    monitor = Thread(target=_resources, args=(stop, samples))
    monitor.start()
    try:
        first = query().json()
        repeated = [query() for _ in range(5)]
        response = repeated[-1]
        resized = query(cell_m=1000).json()
        filtered = query(
            mode="price",
            metric="land_sotka",
            property_type="land_parcel",
            currency="RUB",
        ).json()
        summary = first["summary"]
        count = sum(cell["properties"]["observations"] for cell in first["features"])
        assert (
            count == summary["mapped"] == size
            and first["projection_complete"]
            and not first["map_truncated"]
        )
        assert filtered["summary"]["mapped"] == size // 3
    finally:
        stop.set()
        monitor.join()
    return {
        "version": version,
        "rows": size,
        "cells": first["cells_displayed"],
        "count": count,
        "first_ms": first["elapsed_ms"],
        "warm_median_ms": median(item.json()["elapsed_ms"] for item in repeated),
        "json_bytes": len(response.content),
        "filtered_ms": filtered["elapsed_ms"],
        "filtered_rows": filtered["summary"]["mapped"],
        "resize_ms": resized["elapsed_ms"],
        "resized_cells": resized["cells_displayed"],
        "host_min_available_mib": round(
            min(samples["host_available_mib"], default=0), 1
        ),
        "host_cpu_peak_percent": max(samples["host_cpu_percent"], default=None),
    }


def main() -> int:
    output = []
    with httpx.Client(base_url=API, trust_env=False, timeout=40) as client:
        for size in SIZES:
            result = benchmark(client, size)
            output.append(result)
            print(json.dumps(result), flush=True)
    (DATA / "phase074-heatmap-benchmark.json").write_text(
        json.dumps(output, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
