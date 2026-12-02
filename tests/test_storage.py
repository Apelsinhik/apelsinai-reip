import os
import time
from pathlib import Path
from uuid import uuid4

import duckdb
import polars as pl
import pytest

from backend.reip.storage import ArtifactStore, StorageBusy, StorageError, StorageLimit


def test_parquet_promotion_and_single_writer(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path, min_free_bytes=0)
    version_id = uuid4()
    frame = pl.DataFrame({"source_row": [1, 2], "price": [10000, 30000]})
    with store.writer(version_id) as writer:
        item = writer.write_frame(frame)
        with pytest.raises(StorageBusy), store.writer(uuid4()):
            pytest.fail("A second writer acquired the store lock")
        final = tmp_path / item.relative_path
        assert not final.exists()
        assert writer.promote() == (item,)
    assert item.sha256 and item.size_bytes == final.stat().st_size
    with duckdb.connect() as analytics:
        result = (
            analytics.from_parquet(str(final))
            .aggregate("count(*), avg(price)")
            .fetchone()
        )
    assert result == (2, 20000.0)
    with pytest.raises(StorageError), store.writer(version_id):
        pytest.fail("A promoted version was opened for writing")


def test_interrupted_stage_is_recoverable(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path, min_free_bytes=0)
    version_id = uuid4()
    abandoned = store.staging / str(version_id)
    abandoned.mkdir(parents=True)
    (abandoned / "part-000001.parquet").write_bytes(b"incomplete")
    past = time.time() - 60
    os.utime(abandoned, (past, past))
    assert store.discard_staging() == 1
    assert not abandoned.exists()
    with (
        pytest.raises(RuntimeError, match="test interruption"),
        store.writer(version_id) as writer,
    ):
        writer.write_frame(pl.DataFrame({"source_row": [1]}))
        raise RuntimeError("test interruption")
    assert not abandoned.exists()
    assert not (store.versions / str(version_id)).exists()


def test_insufficient_disk_budget_blocks_a_write(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path, max_bytes=100, min_free_bytes=0)
    version_id = uuid4()
    with pytest.raises(StorageLimit), store.writer(version_id) as writer:
        writer.write_frame(pl.DataFrame({"source_row": [1]}))
    assert not (store.staging / str(version_id)).exists()
    assert not (store.versions / str(version_id)).exists()


def test_maintenance_ages_only_temporary_stages(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path, min_free_bytes=0)
    with store._exclusive():
        expired = store.staging / str(uuid4())
        expired.mkdir()
        fresh = store.staging / str(uuid4())
        fresh.mkdir()
        published = store.versions / str(uuid4())
        published.mkdir()
    past = time.time() - 172_800
    os.utime(expired, (past, past))
    os.utime(published, (past, past))
    assert store.discard_staging(older_than_seconds=86400, dry_run=True) == 1
    assert expired.exists()
    assert store.discard_staging(older_than_seconds=86400) == 1
    assert not expired.exists() and fresh.exists() and published.exists()
