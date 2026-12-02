"""Measure the local GIS API using reproducible synthetic CSV grids."""

import argparse
import csv
import io
import json
from statistics import median
from threading import Event, Thread
from time import monotonic, sleep

import httpx
import psutil
from dotenv import dotenv_values

from backend.reip import db
from backend.reip.config import PROJECT_ROOT

SIZES = (100, 1000, 10_000)
DATA = PROJECT_ROOT / "data"
API = "http://127.0.0.1:8001/api/v1/research"
TYPES = ("apartment", "residential_house", "land_parcel")


def grid(size: int) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        (
            "source_listing_id",
            "price",
            "area",
            "land_area_unit",
            "property_type",
            "currency",
            "latitude",
            "longitude",
            "region",
            "description",
        )
    )
    for index in range(size):
        kind = TYPES[index % 3]
        writer.writerow(
            (
                f"GIS-QA-{index + 1}",
                2_000_000 + 700 * index,
                800 if kind == "land_parcel" else 48 + index % 110,
                "m2",
                kind,
                "RUB",
                f"{59.12 + (index // 100) * 0.0005:.6f}",
                f"{30.14 + (index % 100) * 0.0005:.6f}",
                "Синтетическая сетка GIS",
                "Синтетическое наблюдение для проверки пространственного запроса.",
            )
        )
    return output.getvalue().encode()


def _wait(client: httpx.Client, job: str) -> None:
    deadline = monotonic() + 100
    while monotonic() < deadline:
        result = client.get(f"/imports/{job}").raise_for_status().json()
        if result["status"] == "committed":
            return
        if result["status"] in {"failed", "stopped"}:
            raise RuntimeError("The synthetic GIS import did not commit")
        sleep(0.12)
    raise TimeoutError("The synthetic GIS import expired")


def _index_sizes(url: str) -> dict:
    with db.connect(url) as conn:
        return {
            row["index_name"]: row["bytes"]
            for row in conn.execute("""
            SELECT index_name,pg_relation_size(('reip.'||index_name)::regclass) AS bytes
            FROM unnest(ARRAY['gis_listing_geometry_gist','gis_feature_geometry_gist']) t(index_name)
        """)
        }


def _resources(stop: Event, samples: dict) -> None:
    psutil.cpu_percent()
    while not stop.wait(0.15):
        status = psutil.virtual_memory()
        samples["host_cpu_percent"].append(psutil.cpu_percent())
        samples["host_available_mib"].append(status.available / 1024**2)


def measure(client: httpx.Client, url: str, size: int) -> dict:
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
    path = f"/gis/v1/datasets/{job['dataset_version_id']}/features"
    parameters = {"bbox": "30.13,59.1,30.21,59.18", "limit": 500}
    stop = Event()
    resource_samples = {"host_cpu_percent": [], "host_available_mib": []}
    monitor = Thread(target=_resources, args=(stop, resource_samples))
    monitor.start()
    try:
        cold = client.get(path, params=parameters).raise_for_status().json()
        if cold["in_view"] != size or cold["displayed"] != min(500, size):
            raise RuntimeError("The synthetic spatial population or cap differs")
        warm = [
            client.get(path, params=parameters).raise_for_status() for _ in range(5)
        ]
        timings = [item.json()["elapsed_ms"] for item in warm]
        filtered = (
            client.get(
                path,
                params={
                    **parameters,
                    "property_type": "land_parcel",
                    "min_land_area": 500,
                },
            )
            .raise_for_status()
            .json()
        )
        if filtered["in_view"] != size // 3:
            raise RuntimeError("The strict land filter did not match the fixture")
    finally:
        stop.set()
        monitor.join()
    return {
        "version": job["dataset_version_id"],
        "rows": size,
        "was_reused": job["reused"],
        "in_view": cold["in_view"],
        "displayed": cold["displayed"],
        "first_request_ms": cold["elapsed_ms"],
        "warm_median_ms": median(timings),
        "warm_max_ms": max(timings),
        "json_bytes": len(warm[-1].content),
        "filtered_ms": filtered["elapsed_ms"],
        "filtered_matches": filtered["in_view"],
        "spatial_indexes_bytes": _index_sizes(url),
        "host_cpu_peak_percent": max(
            resource_samples["host_cpu_percent"], default=None
        ),
        "host_min_available_mib": min(
            resource_samples["host_available_mib"], default=None
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, choices=SIZES, action="append")
    args = parser.parse_args()
    config = dotenv_values(DATA / "gis-runtime/active.env", interpolate=False)
    url = config.get("REIP_DATABASE_URL")
    if not url:
        raise RuntimeError("Start the private GIS profile before benchmarking")
    results = []
    with httpx.Client(base_url=API, trust_env=False, timeout=45) as client:
        if client.get("/gis/v1/status").raise_for_status().json()["status"] != "ready":
            raise RuntimeError("The app requires an active PostGIS migration")
        for size in args.size or SIZES:
            result = measure(client, url, size)
            results.append(result)
            print(json.dumps(result), flush=True)
    (DATA / "phase07-gis-benchmark.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
