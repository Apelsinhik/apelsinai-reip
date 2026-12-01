"""Run one sequential 10k synthetic import and stop/restart against local REIP."""

import argparse
import json
import os
import socket
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import httpx
import psutil

from backend.reip import db
from backend.reip.config import Settings

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:8000"
PREFIX = "/api/v1/research"
ACTIVE = {"queued", "running", "stop_requested", "waiting_limit"}


def checked(response: httpx.Response) -> dict:
    response.raise_for_status()
    return response.json()


def timed_queries(client: httpx.Client, path: str) -> dict:
    elapsed = []
    for _ in range(5):
        start = time.perf_counter()
        checked(client.get(path))
        elapsed.append((time.perf_counter() - start) * 1_000)
    return {
        "first_ms": round(elapsed[0], 1),
        "warm_median_ms": round(statistics.median(elapsed[1:]), 1),
        "runs": len(elapsed),
    }


def await_job(client: httpx.Client, path: str) -> dict:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        result = checked(client.get(path))
        if result["status"] not in ACTIVE:
            return result
        time.sleep(0.02)
    raise TimeoutError("Import did not reach a terminal state within 30 seconds")


def postgres_bytes(settings: Settings) -> int:
    if settings.database_url is None:
        raise RuntimeError("Configure the dedicated REIP database first")
    with db.connect(settings.database_url.get_secret_value()) as conn:
        return conn.execute(
            "SELECT pg_database_size(current_database()) AS size"
        ).fetchone()["size"]


def measure(file: Path) -> dict:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 8000))
    settings = Settings.from_env()
    pg_before = postgres_bytes(settings)
    start = time.perf_counter()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.reip.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
            "--no-access-log",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    pilot = psutil.Process(process.pid)
    sample_done = threading.Event()
    peak_rss = 0

    def sample_rss() -> None:
        nonlocal peak_rss
        while not sample_done.is_set():
            with pilot.oneshot():
                try:
                    current = sum(
                        child.memory_info().rss
                        for child in [pilot, *pilot.children(recursive=True)]
                    )
                    peak_rss = max(peak_rss, current)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            sample_done.wait(0.02)

    sampler = threading.Thread(target=sample_rss)
    sampler.start()
    try:
        with httpx.Client(base_url=BASE_URL, timeout=10.0, trust_env=False) as client:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("The benchmark API exited before becoming ready")
                try:
                    if client.get("/readyz").status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(0.02)
            else:
                raise TimeoutError("API did not become ready within 15 seconds")
            api_ready_ms = (time.perf_counter() - start) * 1_000

            with file.open("rb") as stream:
                preview_start = time.perf_counter()
                preview = checked(
                    client.post(
                        f"{PREFIX}/uploads/preview",
                        data={"synthetic": "true"},
                        files={"file": (file.name, stream, "text/csv")},
                    )
                )
                preview_ms = (time.perf_counter() - preview_start) * 1_000
            scenario = {
                "upload_id": preview["upload_id"],
                "mapping": preview["suggested_mapping"],
            }
            token = uuid4().hex[:8]
            import_start = time.perf_counter()
            created = checked(
                client.post(
                    f"{PREFIX}/imports",
                    json={**scenario, "name": f"Синтетика 10 000 {token}"},
                )
            )
            job_path = f"{PREFIX}/imports/{created['job_id']}"
            completed = await_job(client, job_path)
            import_s = time.perf_counter() - import_start
            result_path = f"{PREFIX}/datasets/{created['dataset_version_id']}"
            assert (
                completed["status"] == "committed" and completed["processed"] == 10_000
            ), completed
            quality = checked(client.get(f"{result_path}/quality"))
            assert quality["input_count"] == sum(
                quality[key] for key in ("accepted", "quarantined", "excluded")
            )
            version_dir = settings.data_dir / "versions" / created["dataset_version_id"]
            parquet_bytes = sum(p.stat().st_size for p in version_dir.glob("*.parquet"))
            pg_bytes_delta = postgres_bytes(settings) - pg_before
            queries = {
                "registry": timed_queries(
                    client, f"{result_path}/records?page_size=25&sort=price"
                ),
                "analytics": timed_queries(client, f"{result_path}/analytics"),
            }

            interruption = checked(
                client.post(
                    f"{PREFIX}/imports",
                    json={
                        **scenario,
                        "name": f"Синтетика остановка {token}",
                    },
                )
            )
            halt_job = f"{PREFIX}/imports/{interruption['job_id']}"
            halt_version = f"{PREFIX}/datasets/{interruption['dataset_version_id']}"
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                progress = checked(client.get(halt_job))
                if progress["processed"] > 0 or progress["status"] not in ACTIVE:
                    break
                time.sleep(0.01)
            else:
                raise TimeoutError("Import did not start processing")
            assert progress["status"] == "running", progress
            stop_start = time.perf_counter()
            checked(client.post(f"{halt_job}/stop"))
            stopped = await_job(client, halt_job)
            stop_ms = (time.perf_counter() - stop_start) * 1_000
            before_restart = client.get(f"{halt_version}/analytics").status_code
            assert stopped["status"] == "stopped" and before_restart == 409, stopped
            restarting = checked(client.post(f"{halt_job}/restart"))
            restarted = await_job(client, halt_job)
            assert (
                restarted["status"] == "committed" and restarted["processed"] == 10_000
            ), restarted
            assert (
                restarting["dataset_version_id"] == interruption["dataset_version_id"]
            )

        return {
            "api_ready_ms": round(api_ready_ms, 1),
            "preview_ms": round(preview_ms, 1),
            "import_seconds": round(import_s, 3),
            "rows_per_second": round(10_000 / import_s),
            "api_process_tree_peak_rss_bytes": peak_rss,
            "fixture_bytes": file.stat().st_size,
            "parquet_bytes": parquet_bytes,
            "postgres_database_bytes_delta": pg_bytes_delta,
            "query_http": queries,
            "version_id": created["dataset_version_id"],
            "quality": quality,
            "stop": {
                "ms": round(stop_ms, 1),
                "processed_when_requested": progress["processed"],
                "processed_when_stopped": stopped["processed"],
                "analytics_status": before_restart,
                "restart_attempt": restarted["attempt"],
                "restart_rows": restarted["processed"],
            },
        }
    finally:
        sample_done.set()
        sampler.join()
        for child in reversed(pilot.children(recursive=True)):
            child.terminate()
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "fixture", type=Path, help="Filename in tests/fixtures/synthetic"
    )
    args = parser.parse_args()
    fixture_root = (ROOT / "tests" / "fixtures" / "synthetic").resolve()
    fixture = (fixture_root / args.fixture.name).resolve(strict=True)
    if fixture.parent != fixture_root or fixture.suffix.lower() != ".csv":
        parser.error("Select a synthetic CSV fixture bundled with REIP")
    print(json.dumps(measure(fixture), ensure_ascii=True, indent=2))
