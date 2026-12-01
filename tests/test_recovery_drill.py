"""Recovery drills using a real local API process, PostgreSQL and Parquet."""

import json
import os
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx
import psutil
import pytest
from dotenv import dotenv_values
from psycopg.conninfo import conninfo_to_dict

from backend.reip import db
from backend.reip.config import PROJECT_ROOT

PREFIX = "/api/v1/research"


def _poll(action):
    deadline = monotonic() + 20
    while monotonic() < deadline:
        try:
            result = action()
            if result is not None:
                return result
        except (httpx.ConnectError, httpx.RemoteProtocolError):
            pass
        sleep(0.015)
    pytest.fail("Recovery drill did not reach the expected state")


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def _server(port: int, data: Path, url: str):
    env = {**os.environ, "REIP_DATA_DIR": str(data), "REIP_DATABASE_URL": url}
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.reip.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        ],
        env=env,
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False
    ) as client:
        try:
            _poll(lambda: True if client.get("/healthz").status_code == 200 else None)
            yield client
        finally:
            if process.poll() is None:
                children = psutil.Process(process.pid).children(recursive=True)
                for child in reversed(children):
                    child.kill()
                process.kill()
            process.wait(timeout=5)


def test_backend_kill_rebuilds_full_version(tmp_path: Path) -> None:
    url = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        PROJECT_ROOT / ".env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Dedicated reip_test unavailable")
    if conninfo_to_dict(url).get("dbname") != "reip_test":
        pytest.fail("Recovery drill requires the dedicated test database")
    db.migrate(url)
    source = f"synthetic-recovery-{uuid4()}.csv"
    port = _port()
    data = (
        PROJECT_ROOT / "tests" / "fixtures" / "synthetic" / "load_10000.csv"
    ).read_bytes()
    created = None
    try:
        with _server(port, tmp_path, url) as client:
            assert client.get("/readyz").status_code == 200
            preview = (
                client.post(
                    f"{PREFIX}/uploads/preview",
                    data={"synthetic": "true"},
                    files={"file": (source, data)},
                )
                .raise_for_status()
                .json()
            )
            created = (
                client.post(
                    f"{PREFIX}/imports",
                    json={
                        "upload_id": preview["upload_id"],
                        "name": "Synthetic crash drill",
                        "mapping": preview["suggested_mapping"],
                    },
                )
                .raise_for_status()
                .json()
            )
            job = f"{PREFIX}/imports/{created['job_id']}"
            version = f"{PREFIX}/datasets/{created['dataset_version_id']}"

            def has_partial_progress():
                result = client.get(job).raise_for_status().json()
                if result["status"] == "committed":
                    pytest.fail("Import completed before the crash could be exercised")
                return result if 0 < result["processed"] < 10_000 else None

            partial = _poll(has_partial_progress)

        began = monotonic()
        with _server(port, tmp_path, url) as client:
            failed = _poll(
                lambda: (
                    result
                    if (result := client.get(job).raise_for_status().json())["status"]
                    == "failed"
                    else None
                )
            )
            assert failed["error_code"] == "import_interrupted"
            assert client.get(f"{version}/analytics").status_code == 409
            restarted = client.post(f"{job}/restart").raise_for_status().json()
            assert restarted["attempt"] == 2
            committed = _poll(
                lambda: (
                    result
                    if (result := client.get(job).raise_for_status().json())["status"]
                    == "committed"
                    else None
                )
            )
            assert committed["input_count"] == committed["accepted"] == 10_000
            assert (
                client.get(f"{version}/records").raise_for_status().json()["total"]
                == 10_000
            )
            print(
                json.dumps(
                    {
                        "partial_before_kill": partial["processed"],
                        "restart_to_validated_seconds": round(monotonic() - began, 3),
                    }
                )
            )
    finally:
        if created is not None:
            with db.connect(url) as conn:
                version_id = created["dataset_version_id"]
                for table in (
                    "audit_event",
                    "data_quality_result",
                    "dataset_artifact",
                    "import_job",
                ):
                    conn.execute(
                        f"DELETE FROM reip.{table} WHERE dataset_version_id = %s",
                        (version_id,),
                    )
                conn.execute(
                    "DELETE FROM reip.dataset_version WHERE id = %s", (version_id,)
                )
                conn.execute(
                    "DELETE FROM reip.dataset WHERE id = %s", (created["dataset_id"],)
                )
                conn.execute(
                    "DELETE FROM reip.source_permission WHERE source_id IN (SELECT id FROM reip.data_source WHERE name = %s)",
                    (source,),
                )
                conn.execute("DELETE FROM reip.data_source WHERE name = %s", (source,))


def test_actual_database_refusal(tmp_path: Path) -> None:
    with socket.socket() as listener:
        # A bound, non-listening loopback socket prevents another service from using it.
        listener.bind(("127.0.0.1", 0))
        missing_db = listener.getsockname()[1]
        with (
            _server(
                _port(),
                tmp_path,
                f"postgresql://unused@127.0.0.1:{missing_db}/reip_test",
            ) as client,
            ThreadPoolExecutor(max_workers=2) as parallel,
        ):
            ready = parallel.submit(client.get, "/readyz")
            datasets = parallel.submit(client.get, f"{PREFIX}/datasets")
            assert ready.result().status_code == 503
            assert datasets.result().json()["code"] == "database_unavailable"
