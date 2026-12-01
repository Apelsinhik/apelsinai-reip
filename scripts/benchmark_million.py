"""Run the controlled million-row synthetic benchmark through the existing REIP stack."""

import argparse
import json
import math
import os
import shutil
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from queue import Empty, Queue
from statistics import median
from threading import Event, Thread
from time import perf_counter, sleep
from uuid import UUID, uuid4

import httpx
import psutil
from psycopg.conninfo import make_conninfo

from backend.reip import db, itmo
from backend.reip.config import PROJECT_ROOT
from backend.reip.credentials import _settings
from backend.reip.csv_ingest import CsvError
from backend.reip.storage import (
    ArtifactStore,
    StorageError,
    _fingerprint,
    _validate_ancestors,
)

ROWS = 1_000_000
AGGREGATE_LIMIT = 1536 * 1024**2
API = "/api/v1/research"


class ResourceMonitor:
    def __init__(self, root: Path, services: dict[str, int]) -> None:
        self.root = root
        self.services = services
        self.done = Event()
        self.reason = None
        self.peak = {
            key: 0
            for key in (
                *services,
                "benchmark",
                "reip_total",
                "scratch",
                "stage",
                "largest_process",
            )
        }
        self.cpu_peak = 0.0
        self.min_ram = psutil.virtual_memory().available
        self.min_disk = shutil.disk_usage(root).free
        self.thread = Thread(target=self.sample, name="benchmark-resources")

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.done.set()
        self.thread.join()

    def sample(self) -> None:
        psutil.cpu_percent()
        while not self.done.is_set():
            known = set()
            total = 0
            largest = 0
            for key, pid in {**self.services, "benchmark": os.getpid()}.items():
                rss = 0
                try:
                    root = psutil.Process(pid)
                    group = [root, *root.children(recursive=True)]
                except psutil.Error:
                    group = []
                for process in group:
                    if process.pid not in known:
                        known.add(process.pid)
                        try:
                            size = process.memory_info().rss
                        except psutil.Error:
                            continue
                        largest = max(largest, size)
                        rss += size
                self.peak[key] = max(self.peak[key], rss)
                total += rss
            self.peak["largest_process"] = max(self.peak["largest_process"], largest)
            self.peak["reip_total"] = max(self.peak["reip_total"], total)
            ram = psutil.virtual_memory().available
            disk = shutil.disk_usage(self.root).free
            self.min_ram = min(self.min_ram, ram)
            self.min_disk = min(self.min_disk, disk)
            self.cpu_peak = max(self.cpu_peak, psutil.cpu_percent())
            scratch = stage = 0
            for item in (self.root / ".staging").glob("*/*"):
                try:
                    size = item.stat().st_size
                except FileNotFoundError:
                    continue
                stage += size
                if item.name.startswith("seen.sqlite"):
                    scratch += size
            self.peak["scratch"] = max(self.peak["scratch"], scratch)
            self.peak["stage"] = max(self.peak["stage"], stage)
            if largest >= itmo.RSS_LIMIT:
                self.reason = self.reason or "Per-process RSS reached 512 MiB"
            if total >= AGGREGATE_LIMIT:
                self.reason = self.reason or "Combined REIP RSS reached 1536 MiB"
            if ram < itmo.RAM_RESERVE or disk < itmo.DISK_RESERVE:
                self.reason = self.reason or "System RAM or disk reserve reached"
            self.done.wait(0.1)

    def checkpoint(self) -> None:
        if self.reason:
            raise StorageError(self.reason)
        itmo._required_resource_check(self.root)

    def report(self) -> dict:
        return {
            "peak_sampled_bytes": self.peak,
            "min_available_ram_bytes": self.min_ram,
            "min_free_disk_bytes": self.min_disk,
            "peak_system_cpu_percent": self.cpu_peak,
            "stop_reason": self.reason,
        }


@contextmanager
def service(args: list[str], workdir: Path, env: dict[str, str]):
    process = subprocess.Popen(
        args,
        cwd=workdir,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        yield process
    finally:
        if process.poll() is None:
            for child in reversed(psutil.Process(process.pid).children(recursive=True)):
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            process.terminate()
        process.wait(timeout=10)


def get_response(client, endpoint):
    response = client.get(endpoint)
    if response.status_code != 200:
        raise RuntimeError(f"Local HTTP status {response.status_code}: {endpoint}")
    return response.json()


def wait_ready(client, processes, monitor) -> None:
    deadline = perf_counter() + 15
    while perf_counter() < deadline:
        monitor.checkpoint()
        if any(p.poll() is not None for p in processes):
            raise RuntimeError("A benchmark service exited during setup")
        try:
            if client.get("/readyz").status_code == 200:
                return
        except httpx.ConnectError:
            pass
        sleep(0.1)
    raise RuntimeError("Benchmark services did not become ready")


def pg_storage(url: str) -> dict:
    with db.connect(url) as conn:
        row = conn.execute("""SELECT pg_database_size(current_database()) AS bytes,
            pg_current_wal_insert_lsn()::text AS lsn,
            (SELECT temp_bytes FROM pg_stat_database WHERE datname=current_database()) AS temp_bytes""").fetchone()
    wal = PROJECT_ROOT / "data" / "pg-local" / "pg_wal"
    row["wal_disk_bytes"] = sum(
        p.stat().st_size for p in wal.iterdir() if len(p.name) == 24 and p.is_file()
    )
    return row


def wal_delta(first: str, last: str) -> int:
    def offset(lsn: str) -> int:
        high, low = lsn.split("/")
        return (int(high, 16) << 32) + int(low, 16)

    return offset(last) - offset(first)


def inspect_version(client, url, store, imported, monitor) -> dict:
    version = imported["dataset_version"]
    prefix = f"{API}/datasets/{version}"
    if (
        imported["processed"],
        imported["accepted"],
        imported["quarantined"],
        imported["excluded"],
        imported["duplicates"],
    ) != (ROWS, ROWS - 2, 1, 1, 1):
        raise RuntimeError("Input counts failed to reconcile")
    with db.connect(url) as conn:
        parts = db.committed_artifacts(conn, version)
        digests = []
        for _ in range(3):
            monitor.checkpoint()
            start = perf_counter()
            for part in parts:
                if _fingerprint(store.root / part["relative_path"]) != (
                    part["sha256"],
                    part["size_bytes"],
                ):
                    raise StorageError(
                        "Committed Parquet failed independent checksum verification"
                    )
            digests.append((perf_counter() - start) * 1000)
        with store.open_version(conn, version) as duckdb:
            count, unique, least, greatest = duckdb.execute(
                "SELECT count(*), count(DISTINCT source_row), min(source_row), max(source_row) FROM records"
            ).fetchone()
            tails = duckdb.execute(
                "SELECT source_row, disposition FROM records WHERE source_row >= ? ORDER BY source_row",
                [ROWS - 1],
            ).fetchall()
    if (count, unique, least, greatest) != (ROWS, ROWS, 1, ROWS) or tails != [
        (ROWS - 1, "excluded"),
        (ROWS, "quarantined"),
    ]:
        raise RuntimeError("Logical row ordinals or boundary records were lost")

    queries = {}
    for label, path in {
        "analytics": "/analytics",
        "registry_first": "/records?page=1&page_size=25",
        "registry_last": "/records?page=40000&page_size=25",
    }.items():
        elapsed = []
        for _ in range(3):
            monitor.checkpoint()
            start = perf_counter()
            result = get_response(client, prefix + path)
            elapsed.append((perf_counter() - start) * 1000)
        queries[label] = {
            "first_ms": round(elapsed[0], 1),
            "median_ms": round(median(elapsed), 1),
        }
        if label == "analytics":
            expected = 2_000_000 + (ROWS - 3) / 2
            per_square = math.fsum(
                (2_000_000 + i) / (40 + i % 70) for i in range(ROWS - 2)
            ) / (ROWS - 2)
            if (result["count"], result["mean_price"], result["median_price"]) != (
                ROWS - 2,
                expected,
                expected,
            ) or not math.isclose(
                result["mean_price_per_m2"], per_square, rel_tol=1e-10
            ):
                raise RuntimeError("Market statistics differ from the synthetic oracle")
            for name in (
                "price_distribution",
                "area_distribution",
                "rooms_distribution",
            ):
                if sum(item["count"] for item in result[name]) != ROWS - 2:
                    raise RuntimeError("Histogram does not reconcile")
            queries["market_values"] = {
                key: result[key]
                for key in ("count", "mean_price", "median_price", "mean_price_per_m2")
            }
        else:
            expected_end = 25 if label == "registry_first" else ROWS
            if result["total"] != ROWS or [
                item["source_row"] for item in result["items"]
            ] != list(range(expected_end - 24, expected_end + 1)):
                raise RuntimeError("Registry pagination lost or reordered rows")
    monitor.checkpoint()
    return {
        "parts": len(parts),
        "hash_median_ms": round(median(digests), 1),
        "queries": queries,
    }


def stop_drill(client, store, source, url, monitor, token) -> dict:
    jobs = Queue(maxsize=1)
    cancelled = Event()

    def checkpoint() -> None:
        if cancelled.is_set():
            raise StorageError("The stop-drill supervisor cancelled its local job")
        monitor.checkpoint()

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(
            itmo._execute,
            url,
            store,
            source,
            ROWS,
            dataset_class="synthetic",
            name=f"04.2C synthetic stop {token} {uuid4().hex[:8]}",
            evidence=None,
            checkpoint=checkpoint,
            on_job=lambda job, version: jobs.put((job, version)),
        )
        try:
            try:
                job, version = jobs.get(timeout=15)
            except Empty as exc:
                raise RuntimeError("No controlled stop job was registered") from exc
            calculation = f"{API}/datasets/{version}/analytics"
            deadline = perf_counter() + 20
            while perf_counter() < deadline:
                monitor.checkpoint()
                if task.done():
                    task.result()
                    raise RuntimeError(
                        "Stop job completed before interruption could be tested"
                    )
                with db.connect(url) as conn:
                    status = db.get_job(conn, job)
                if status["status"] == "running" and status["processed"] >= 10_000:
                    break
                sleep(0.05)
            else:
                raise RuntimeError("Stop job did not reach the expected running state")
            if client.get(calculation).status_code != 409:
                raise RuntimeError("Failed to observe an unpublished running version")
            observed = perf_counter()
            with db.connect(url) as conn:
                requested = db.request_stop(conn, job)
                if requested is None or requested["status"] != "stop_requested":
                    raise RuntimeError("Controlled import stop was not accepted")
            try:
                task.result(timeout=15)
            except CsvError as exc:
                if exc.code != "itmo_import_stopped_or_revoked":
                    raise
            elapsed_ms = (perf_counter() - observed) * 1000
            with db.connect(url) as conn:
                stopped = db.get_job(conn, job)
            if (
                stopped["status"] != "stopped"
                or client.get(calculation).status_code != 409
                or (store.staging / str(version)).exists()
                or (store.versions / str(version)).exists()
            ):
                raise RuntimeError("Stopped version was published or left staged files")
            return {
                "elapsed_ms": round(elapsed_ms, 1),
                "processed_before_stop": requested["processed"],
                "processed_when_stopped": stopped["processed"],
                "unpublished_http": 409,
            }
        finally:
            cancelled.set()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stop-only",
        type=UUID,
        help="Retest controlled stop using an existing synthetic run",
    )
    args = parser.parse_args()
    items, _ = _settings()
    url = make_conninfo(**items[1])
    if not db.check_database(url):
        raise RuntimeError("Dedicated test schema is unavailable")
    for port in (8000, 5173):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
    run = str(args.stop_only or uuid4())
    root = PROJECT_ROOT / "data" / "bench-042c" / run
    _validate_ancestors(root)
    if args.stop_only is None:
        root.mkdir(parents=True)
    itmo._required_resource_check(root)
    source = root / "synthetic-1m.csv"
    pg_pid = int(
        (PROJECT_ROOT / "data" / "pg-local" / "postmaster.pid")
        .read_text(encoding="ascii")
        .splitlines()[0]
    )
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Existing Node.js is required")
    env = {**os.environ, "REIP_DATA_DIR": str(root), "REIP_DATABASE_URL": url}
    store = ArtifactStore(root, min_free_bytes=itmo.DISK_RESERVE)
    frontend = PROJECT_ROOT / "frontend"
    with ExitStack() as stack:
        backend = stack.enter_context(
            service(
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
                PROJECT_ROOT,
                env,
            )
        )
        vite = stack.enter_context(
            service(
                [node, str(frontend / "node_modules" / "vite" / "bin" / "vite.js")],
                frontend,
                os.environ.copy(),
            )
        )
        client = stack.enter_context(
            httpx.Client(base_url="http://127.0.0.1:5173", trust_env=False, timeout=30)
        )
        monitor = stack.enter_context(
            ResourceMonitor(
                root, {"postgres": pg_pid, "backend": backend.pid, "frontend": vite.pid}
            )
        )
        evidence = {"run": run}
        try:
            wait_ready(client, (backend, vite), monitor)
            if args.stop_only is not None:
                evidence["stop"] = stop_drill(
                    client, store, source, url, monitor, run[:8]
                )
                evidence["status"] = "passed"
                return
            before = pg_storage(url)
            generation = perf_counter()
            itmo._write_fixture(
                source, ROWS, challenge=True, checkpoint=monitor.checkpoint
            )
            evidence["generation_seconds"] = round(perf_counter() - generation, 3)
            print(f"Generation complete: {ROWS:,} synthetic rows", flush=True)
            evidence["import"] = itmo._measured_execute(
                url,
                store,
                source,
                ROWS,
                dataset_class="synthetic",
                name=f"04.2C synthetic million {run[:8]}",
                evidence=None,
                checkpoint=monitor.checkpoint,
                on_job=lambda job, version: print(
                    f"Job {job}, version {version}", flush=True
                ),
            )
            print("Version committed and counts checked", flush=True)
            after = pg_storage(url)
            evidence["postgres"] = {
                "before": before,
                "after": after,
                "wal_generated_bytes": wal_delta(before["lsn"], after["lsn"]),
            }
            evidence["integrity"] = inspect_version(
                client, url, store, evidence["import"], monitor
            )
            evidence["stop"] = stop_drill(client, store, source, url, monitor, run[:8])
            evidence["status"] = "passed"
        except (OSError, RuntimeError, StorageError, CsvError, httpx.HTTPError) as exc:
            evidence["status"] = "stopped" if monitor.reason else "failed"
            evidence["error"] = str(exc)
            raise
        finally:
            evidence["resources"] = monitor.report()
            (
                root
                / ("stop-result.json" if args.stop_only is not None else "result.json")
            ).write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            print(json.dumps(evidence), flush=True)


if __name__ == "__main__":
    main()
