import os
from collections.abc import Iterator
from pathlib import Path
from threading import Event, current_thread
from time import monotonic, sleep
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from pydantic import SecretStr

from backend.reip import db, imports
from backend.reip.config import PROJECT_ROOT, Settings
from backend.reip.main import create_app
from backend.reip.storage import ArtifactStore, DatasetUnavailable, StorageBusy

PREFIX = "/api/v1/research"
LOCAL_API = "http://127.0.0.1:8000"
SYNTHETIC = b'price,area,rooms,description\n1000,50,2,"synthetic\ntext"\n,20,1,missing\n1000,50,2,"synthetic\ntext"\n'


def _upload(client: TestClient, filename: str, data: bytes, synthetic: str = "true"):
    return client.post(
        f"{PREFIX}/uploads/preview",
        data={"synthetic": synthetic},
        files={"file": (filename, data, "text/csv")},
    )


def _create(client: TestClient, filename: str, data: bytes) -> tuple[dict, dict]:
    preview = _upload(client, filename, data)
    assert preview.status_code == 200, preview.text
    info = preview.json()
    command = {
        "upload_id": info["upload_id"],
        "name": "Synthetic import API test",
        "mapping": info["suggested_mapping"],
    }
    response = client.post(f"{PREFIX}/imports", json=command)
    assert response.status_code == 202, response.text
    return info, response.json()


def _wait(client: TestClient, job_id: str, status: str) -> dict:
    deadline = monotonic() + 10
    while monotonic() < deadline:
        response = client.get(f"{PREFIX}/imports/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] == status:
            return job
        if job["status"] in {"failed", "committed", "stopped"}:
            pytest.fail(f"Unexpected terminal state: {job}")
        sleep(0.05)
    pytest.fail(f"Import did not reach {status} within ten seconds")


@pytest.fixture(scope="module")
def test_database_url() -> SecretStr:
    url = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        PROJECT_ROOT / ".env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "REIP_TEST_DATABASE_URL is required for the dedicated test database"
        )
    info = conninfo_to_dict(url)
    assert info.get("dbname") == "reip_test"
    assert info.get("host") == "127.0.0.1"
    ready = db.check_database(url)
    assert ready, "Apply REIP migrations to reip_test before running tests"
    return SecretStr(url)


@pytest.fixture
def unique_source(test_database_url: SecretStr) -> Iterator[str]:
    filename = f"synthetic-{uuid4()}.csv"
    yield filename
    with db.connect(test_database_url.get_secret_value()) as conn:
        source = conn.execute(
            "SELECT id FROM reip.data_source WHERE name = %s AND source_type = 'local_csv_synthetic'",
            (filename,),
        ).fetchone()
        if source is None:
            return
        for relation in (
            "audit_event",
            "dataset_artifact",
            "data_quality_result",
            "import_job",
        ):
            conn.execute(
                f"DELETE FROM reip.{relation} WHERE dataset_version_id IN ("
                "SELECT id FROM reip.dataset_version WHERE source_id = %s)",
                (source["id"],),
            )
        for relation in ("dataset_version", "dataset", "source_permission"):
            conn.execute(
                f"DELETE FROM reip.{relation} WHERE source_id = %s",
                (source["id"],),
            )
        conn.execute("DELETE FROM reip.data_source WHERE id = %s", (source["id"],))


def test_preview_requires_synthetic_attestation_and_valid_csv(tmp_path: Path):
    with TestClient(
        create_app(Settings(data_dir=tmp_path)), base_url=LOCAL_API
    ) as client:
        denied = _upload(client, "sample.csv", SYNTHETIC, synthetic="false")
        assert denied.status_code == 422
        assert denied.json()["code"] == "synthetic_required"
        invalid = _upload(client, "sample.csv", b"\0broken")
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "unsupported_encoding"
        assert not list((tmp_path / "uploads").iterdir())
        preview = _upload(client, "sample.csv", SYNTHETIC).json()
        assert preview["sample"][0][-1] == "synthetic\ntext"
        assert preview["suggested_mapping"]["price"] == "price"
        payload = {
            "upload_id": preview["upload_id"],
            "name": "Synthetic example",
            "mapping": {"price": "price"},
        }
        invalid_mapping = client.post(f"{PREFIX}/imports", json=payload)
        assert invalid_mapping.status_code == 422
        assert invalid_mapping.json()["code"] == "required_mapping"
        payload["mapping"]["area"] = "area"
        unavailable = client.post(f"{PREFIX}/imports", json=payload)
        assert unavailable.status_code == 503
        assert unavailable.json()["code"] == "database_unavailable"


def test_preview_bounds_request_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(imports, "MAX_UPLOAD_BYTES", 500)
    with TestClient(
        create_app(Settings(data_dir=tmp_path)), base_url=LOCAL_API
    ) as client:
        response = _upload(client, "sample.csv", b"x" * 501)
        assert response.status_code == 413
        assert response.json()["code"] == "csv_too_large"
        assert not (tmp_path / "uploads").exists()


def test_suggested_mapping_preserves_source_header_whitespace(tmp_path: Path):
    with TestClient(
        create_app(Settings(data_dir=tmp_path)), base_url=LOCAL_API
    ) as client:
        preview = _upload(client, "sample.csv", b" price , area \n6000000,45\n").json()
        assert preview["suggested_mapping"] == {"price": " price ", "area": " area "}
        response = client.post(
            f"{PREFIX}/imports",
            json={
                "upload_id": preview["upload_id"],
                "name": "Synthetic example",
                "mapping": preview["suggested_mapping"],
            },
        )
        assert response.status_code == 503
        assert response.json()["code"] == "database_unavailable"


def test_preview_rejects_oversized_upload_metadata(tmp_path: Path):
    with TestClient(
        create_app(Settings(data_dir=tmp_path)), base_url=LOCAL_API
    ) as client:
        long_header = b"x" * imports.MAX_RECEIPT_BYTES
        content = b"price,area," + long_header + b"\n6000000,45,example\n"
        response = _upload(client, "sample.csv", content)
        assert response.status_code == 422
        assert response.json()["code"] == "csv_header_too_large"
        assert not list((tmp_path / "uploads").iterdir())


def test_commit_and_repeat_same_file_and_mapping(
    tmp_path: Path, test_database_url: SecretStr, unique_source: str
):
    settings = Settings(database_url=test_database_url, data_dir=tmp_path)
    with TestClient(create_app(settings), base_url=LOCAL_API) as client:
        _, created = _create(client, unique_source, SYNTHETIC)
        committed = _wait(client, created["job_id"], "committed")
        assert (
            committed["processed"],
            committed["accepted"],
            committed["quarantined"],
            committed["excluded"],
            committed["input_count"],
        ) == (3, 1, 1, 1, 3)
        _, repeated = _create(client, unique_source, SYNTHETIC)
        assert repeated["reused"]
        assert repeated["job_id"] == created["job_id"]
        assert repeated["dataset_version_id"] == created["dataset_version_id"]
    with (
        db.connect(test_database_url.get_secret_value()) as conn,
        ArtifactStore(tmp_path).open_version(
            conn, committed["dataset_version_id"]
        ) as duck,
    ):
        assert duck.execute("SELECT count(*) FROM records").fetchone() == (3,)


def test_stop_and_restart_require_unchanged_staged_input(
    tmp_path: Path,
    test_database_url: SecretStr,
    unique_source: str,
    monkeypatch: pytest.MonkeyPatch,
):
    entered, release = Event(), Event()
    cleanup_started, cleanup_contended = Event(), Event()
    parse = imports.normalize_batches
    discard = ArtifactStore.discard_unpublished

    def controlled_batches(*args, **kwargs):
        for batch in parse(*args, **kwargs):
            entered.set()
            assert release.wait(8)
            yield batch

    def controlled_discard(store, conn, version_id):
        if current_thread().name == "reip-import":
            with store._exclusive():
                cleanup_started.set()
                assert cleanup_contended.wait(8)
        try:
            return discard(store, conn, version_id)
        except StorageBusy:
            cleanup_contended.set()
            raise

    monkeypatch.setattr(imports, "normalize_batches", controlled_batches)
    monkeypatch.setattr(ArtifactStore, "discard_unpublished", controlled_discard)
    settings = Settings(database_url=test_database_url, data_dir=tmp_path)
    with TestClient(create_app(settings), base_url=LOCAL_API) as client:
        preview, created = _create(client, unique_source, SYNTHETIC)
        job_id = created["job_id"]
        try:
            assert entered.wait(8)
            response = client.post(f"{PREFIX}/imports/{job_id}/stop")
            assert response.status_code == 200
            assert response.json()["status"] == "stop_requested"
        finally:
            release.set()
        stopped = _wait(client, job_id, "stopped")
        assert cleanup_started.wait(8)
        with (
            db.connect(test_database_url.get_secret_value()) as conn,
            pytest.raises(DatasetUnavailable),
            ArtifactStore(tmp_path).open_version(conn, stopped["dataset_version_id"]),
        ):
            pytest.fail("A stopped version became visible to analytics")
        source = tmp_path / "uploads" / preview["upload_id"] / "source.csv"
        source.write_bytes(SYNTHETIC + b"100,20,1,changed\n")
        changed = client.post(f"{PREFIX}/imports/{job_id}/restart")
        assert changed.status_code == 409
        assert changed.json()["code"] == "source_changed"
        source.write_bytes(SYNTHETIC)
        restarted = client.post(f"{PREFIX}/imports/{job_id}/restart")
        assert restarted.status_code == 202
        assert cleanup_contended.is_set()
        assert restarted.json()["attempt"] == 2
        assert restarted.json()["processed"] == 0
        assert _wait(client, job_id, "committed")["processed"] == 3


def test_invalid_csv_fails_without_publication(
    tmp_path: Path, test_database_url: SecretStr, unique_source: str
):
    data = (
        b"price,area,description\n" + b"100,10,synthetic\n" * 11 + b'100,10,"unclosed'
    )
    settings = Settings(database_url=test_database_url, data_dir=tmp_path)
    with TestClient(create_app(settings), base_url=LOCAL_API) as client:
        _, created = _create(client, unique_source, data)
        job = _wait(client, created["job_id"], "failed")
    assert job["error_code"] == "invalid_csv"
    assert not (tmp_path / "versions" / job["dataset_version_id"]).exists()
