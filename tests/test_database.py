import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import polars as pl
import pytest
from dotenv import dotenv_values
from psycopg.conninfo import conninfo_to_dict
from pydantic import SecretStr

from backend.reip import db
from backend.reip.storage import (
    ArtifactStore,
    DatasetUnavailable,
    StorageBusy,
    StorageError,
)


@pytest.fixture(scope="module")
def database_url() -> SecretStr:
    project = Path(__file__).resolve().parents[1]
    url = os.environ.get("REIP_TEST_DATABASE_URL") or dotenv_values(
        project / ".env", interpolate=False
    ).get("REIP_TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "REIP_TEST_DATABASE_URL is required for dedicated PostgreSQL integration tests"
        )
    assert conninfo_to_dict(url).get("dbname") == "reip_test"
    if conninfo_to_dict(url).get("dbname") != "reip_test":
        pytest.fail("Integration checks require the dedicated reip_test database")
    db.migrate(url)
    assert db.check_database(url)
    assert db.migrate(url) == []
    return SecretStr(url)


@pytest.fixture
def connection(database_url: SecretStr) -> Iterator[db.Connection]:
    with (
        db.connect(database_url.get_secret_value()) as conn,
        conn.transaction(force_rollback=True),
    ):
        yield conn


def test_import_identity_progress_and_restart(connection: db.Connection) -> None:
    args = {
        "name": "Synthetic lifecycle",
        "source_name": str(uuid4()),
        "sha256": "a" * 64,
    }
    first = db.create_import(connection, **args, profile={"delimiter": ","})
    repeated = db.create_import(connection, **args, profile={"delimiter": ","})
    revised = db.create_import(connection, **args, profile={"delimiter": ";"})
    assert (first["reused"], repeated["reused"], revised["reused"]) == (
        False,
        True,
        False,
    )
    assert repeated["job_id"] == first["job_id"]
    assert revised["dataset_id"] == first["dataset_id"]
    assert revised["dataset_version_id"] != first["dataset_version_id"]

    job_id = first["job_id"]
    assert db.claim_import(connection, job_id)["status"] == "running"
    assert db.claim_import(connection, job_id) is None
    progress = db.update_import_progress(
        connection,
        job_id,
        processed=3,
        accepted=1,
        quarantined=1,
        excluded=1,
    )
    assert progress is not None and progress["processed"] == 3
    assert db.request_stop(connection, job_id)["status"] == "stop_requested"
    assert db.fail_import(connection, job_id, "interrupted")["status"] == "stopped"
    restarted = db.restart_import(connection, job_id)
    assert restarted is not None
    assert (restarted["status"], restarted["attempt"], restarted["processed"]) == (
        "queued",
        2,
        0,
    )


def test_publication_requires_manifest_counts_and_access(
    connection: db.Connection,
    database_url: SecretStr,
    tmp_path: Path,
) -> None:
    opened = db.create_import(
        connection,
        name="Synthetic publications",
        source_name=str(uuid4()),
        sha256="b" * 64,
        profile={"delimiter": ","},
    )
    version_id = opened["dataset_version_id"]
    job_id = opened["job_id"]
    db.claim_import(connection, job_id)
    store = ArtifactStore(tmp_path, min_free_bytes=0)
    facts = {"accepted": 2, "quarantined": 0, "excluded": 0, "processed": 2}
    with store.writer(version_id) as writer:
        artifact = writer.write_frame(pl.DataFrame({"price": [100_000, 300_000]}))
        promoted = writer.promote()
        with (
            pytest.raises(DatasetUnavailable),
            store.open_version(connection, version_id),
        ):
            pytest.fail("A staging version was visible to analytics")
        with pytest.raises(ValueError, match="do not balance"):
            db.finish_import(
                connection,
                job_id,
                artifacts=promoted,
                quality={**facts, "processed": 3},
            )
        result = db.finish_import(connection, job_id, artifacts=promoted, quality=facts)
        assert result["status"] == "completed"
        with (
            db.connect(database_url.get_secret_value()) as other,
            pytest.raises(DatasetUnavailable),
            store.open_version(other, version_id),
        ):
            pytest.fail("An uncommitted PostgreSQL transaction became visible")
    with store.open_version(connection, version_id) as analytics:
        assert analytics.execute(
            "SELECT count(*), median(price) FROM records"
        ).fetchone() == (
            2,
            200_000.0,
        )
    assert store.discard_unpublished(connection, version_id) is False
    with (tmp_path / artifact.relative_path).open("ab") as part:
        part.write(b"corruption")
    with (
        pytest.raises(StorageError, match="integrity check"),
        store.open_version(connection, version_id),
    ):
        pytest.fail("An altered Parquet file was visible")
    connection.execute(
        """
        UPDATE reip.source_permission p SET revoked_at = now()
        FROM reip.dataset_version v WHERE v.id = %s AND p.id = v.permission_id
        """,
        (version_id,),
    )
    with pytest.raises(DatasetUnavailable), store.open_version(connection, version_id):
        pytest.fail("A source with revoked permission was visible")
    assert db.get_dataset_version(connection, version_id)["quality"] is None


def test_interrupted_managed_import_discards_uncommitted_promotion(
    connection: db.Connection,
    database_url: SecretStr,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_id = uuid4()
    args = {
        "name": "Synthetic interrupted job",
        "source_name": str(uuid4()),
        "sha256": "c" * 64,
        "profile": {},
    }
    opened = db.create_import(connection, **args, input_id=input_id)
    repeated = db.create_import(connection, **args, input_id=uuid4())
    job_id = opened["job_id"]
    assert repeated["job_id"] == job_id
    assert db.get_job(connection, job_id)["input_id"] == input_id
    version_id = opened["dataset_version_id"]
    store = ArtifactStore(tmp_path, min_free_bytes=0)

    with store.writer(version_id) as writer:
        assert db.import_allowed(connection, version_id)
        assert db.claim_import(connection, job_id)["status"] == "running"
        writer.write_frame(pl.DataFrame({"price": [100_000]}))
        writer.promote()
        with pytest.raises(StorageBusy):
            store.recover_interrupted(database_url.get_secret_value())
    promoted = store.versions / str(version_id)
    assert promoted.is_dir()
    with pytest.raises(DatasetUnavailable), store.open_version(connection, version_id):
        pytest.fail("Work interrupted before metadata commit was visible")

    @contextmanager
    def test_transaction(url: str) -> Iterator[db.Connection]:
        assert SecretStr(url) == database_url
        yield connection

    monkeypatch.setattr(db, "connect", test_transaction)
    assert store.recover_interrupted(database_url.get_secret_value()) >= 1
    assert not promoted.exists()
    state = db.get_job(connection, job_id)
    assert (state["status"], state["error_code"]) == ("failed", "import_interrupted")
    restarted = db.restart_import(connection, job_id)
    assert (restarted["status"], restarted["processed"], restarted["attempt"]) == (
        "queued",
        0,
        2,
    )
