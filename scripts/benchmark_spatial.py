"""Measure whole-version PostGIS selection on reproducible synthetic grids."""

import json
from statistics import median
from threading import Event, Thread
from time import perf_counter

import httpx

from scripts.benchmark_gis import API, DATA, SIZES, _resources, _wait, grid


def timed(client, route, body):
    started = perf_counter()
    response = client.post(route, json=body).raise_for_status()
    return response, round(1000 * (perf_counter() - started), 2)


def measure(client, size):
    upload = (
        client.post(
            "/uploads/preview",
            data={"synthetic": "true"},
            files={
                "file": (f"phase07-benchmark-{size}.csv", grid(size), "text/csv"),
            },
        )
        .raise_for_status()
        .json()
    )
    job = (
        client.post(
            "/imports",
            json={
                "upload_id": upload["upload_id"],
                "name": f"Синтетическая сетка GIS · {size}",
                "mapping": upload["suggested_mapping"],
                "property_profile": {},
            },
        )
        .raise_for_status()
        .json()
    )
    _wait(client, job["job_id"])
    route = f"/gis/v1/datasets/{job['dataset_version_id']}/spatial"
    stop = Event()
    resources = {"host_cpu_percent": [], "host_available_mib": []}
    watcher = Thread(target=_resources, args=(stop, resources))
    watcher.start()
    try:
        rectangle = {"mode": "rectangle", "bbox": "30.13,59.1,30.21,59.18"}
        response, elapsed = timed(client, route + "/selection", rectangle)
        selection = response.json()
        assert (
            selection["projection_complete"] and selection["counts"]["selected"] == size
        )
        repeats = [timed(client, route + "/selection", rectangle)[1] for _ in range(5)]
        buffer, buffer_ms = timed(
            client,
            route + "/selection",
            {"mode": "circle", "source_row": 1, "radius_m": 1000},
        )
        filtered, filtered_ms = timed(
            client, route + "/selection?property_type=land_parcel", rectangle
        )
        assert filtered.json()["counts"]["selected"] == size // 3
    finally:
        stop.set()
        watcher.join()
    return {
        "rows": size,
        "selected": selection["counts"]["selected"],
        "page_rows": len(selection["items"]),
        "first_ms": elapsed,
        "median_ms": median(repeats),
        "selection_bytes": len(response.content),
        "buffer_ms": buffer_ms,
        "buffer_rows": buffer.json()["counts"]["selected"],
        "filtered_ms": filtered_ms,
        "minimum_available_ram_mib": round(
            min(resources["host_available_mib"], default=0), 1
        ),
        "peak_host_cpu_percent": max(resources["host_cpu_percent"], default=None),
    }


def main():
    outcomes = []
    with httpx.Client(base_url=API, trust_env=False, timeout=45) as client:
        for size in SIZES:
            row = measure(client, size)
            outcomes.append(row)
            print(json.dumps(row), flush=True)
    (DATA / "phase075-benchmark.json").write_text(
        json.dumps(outcomes, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
