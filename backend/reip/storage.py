"""Local, versioned Parquet artifacts and read-only analytical access."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

import duckdb
import polars as pl

from . import db

if os.name == "nt":
    import msvcrt
else:
    import fcntl

_MAX_BYTES = 2 * 1024**3
_MIN_FREE_BYTES = 256 * 1024**2


class StorageError(RuntimeError):
    """The local storage operation could not be completed."""


class StorageBusy(StorageError):
    """A writer or recovery operation already holds the storage lock."""


class StorageLimit(StorageError):
    """The configured volume budget or reserve has been reached."""


class DatasetUnavailable(StorageError):
    """The dataset version has no readable committed manifest."""


@dataclass(frozen=True)
class Artifact:
    ordinal: int
    relative_path: str
    sha256: str
    size_bytes: int
    row_count: int


def _is_reparse(info: os.stat_result) -> bool:
    attrs = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _plain_path(path: Path, *, directory: bool, required: bool = True) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        if required:
            raise StorageError("Managed storage path is missing") from None
        return False
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if _is_reparse(info) or not expected_type(info.st_mode):
        raise StorageError("Managed storage path must be a regular file or directory")
    return True


def _validate_ancestors(path: Path) -> Path:
    """Return the first existing path and reject links in the path to it."""
    nearest = None
    for candidate in (*reversed(path.parents), path):
        if _plain_path(candidate, directory=True, required=False):
            nearest = candidate
    if nearest is None:
        raise StorageError("Storage volume is unavailable")
    return nearest


def check_storage(data_dir: Path) -> bool:
    """Check the local volume and reserved free space without touching files."""
    try:
        root = data_dir.absolute()
        nearest = _validate_ancestors(root)
        for name in (".staging", "versions"):
            _plain_path(root / name, directory=True, required=False)
        _plain_path(root / ".writer.lock", directory=False, required=False)
        return (
            os.access(nearest, os.W_OK)
            and shutil.disk_usage(nearest).free > _MIN_FREE_BYTES
        )
    except (OSError, StorageError):
        return False


def _lock(file: BinaryIO) -> None:
    file.seek(0)
    try:
        if os.name == "nt":
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        raise StorageBusy("The analytical store is busy") from None


def _duckdb() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(
        config={
            "threads": 1,
            "memory_limit": "512MB",
            "max_temp_directory_size": "0B",
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        }
    )


def _part_name(ordinal: int) -> str:
    return f"part-{ordinal:06d}.parquet"


def _fingerprint(path: Path) -> tuple[str, int]:
    _plain_path(path, directory=False)
    with path.open("rb") as reader:
        digest = hashlib.file_digest(reader, "sha256").hexdigest()
        return digest, os.fstat(reader.fileno()).st_size


class ArtifactStore:
    """Single local writer with publication gated by PostgreSQL."""

    def __init__(
        self,
        data_dir: Path,
        *,
        max_bytes: int = _MAX_BYTES,
        min_free_bytes: int = _MIN_FREE_BYTES,
    ) -> None:
        if max_bytes <= 0 or min_free_bytes < 0:
            raise ValueError("Invalid storage limits")
        self.root = data_dir.absolute()
        self.staging = self.root / ".staging"
        self.versions = self.root / "versions"
        self.max_bytes = max_bytes
        self.min_free_bytes = min_free_bytes

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        _validate_ancestors(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        lock = self.root / ".writer.lock"
        _plain_path(lock, directory=False, required=False)
        with lock.open("a+b") as file:
            file.seek(0, os.SEEK_END)
            if file.tell() == 0:
                file.write(b"\0")
                file.flush()
            _lock(file)
            for path in (self.staging, self.versions):
                _plain_path(path, directory=True, required=False)
                path.mkdir(exist_ok=True)
            if self.staging.stat().st_dev != self.versions.stat().st_dev:
                raise StorageError("Staging and versions must share one volume")
            yield
            # Closing the descriptor releases the OS lock, including after a crash.

    def _used_bytes(self) -> int:
        used = 0
        for directory in (self.staging, self.versions):
            for version in directory.iterdir():
                _plain_path(version, directory=True)
                for part in version.iterdir():
                    _plain_path(part, directory=False)
                    used += part.stat().st_size
        return used

    def _check_budget(self, estimated_bytes: int = 0) -> None:
        if self._used_bytes() + estimated_bytes > self.max_bytes:
            raise StorageLimit("The analytical storage budget has been reached")
        if shutil.disk_usage(self.root).free - estimated_bytes < self.min_free_bytes:
            raise StorageLimit("The analytical storage reserve has been reached")

    @contextmanager
    def inference_slot(self) -> Iterator[None]:
        """Exclude inference while an import or recovery owns the local writer."""
        with self._exclusive():
            yield

    @contextmanager
    def writer(self, version_id: UUID | str) -> Iterator[ArtifactWriter]:
        """Hold the writer lock through the caller's publication transaction."""
        identity = str(UUID(str(version_id)))
        stage = self.staging / identity
        final = self.versions / identity
        with self._exclusive():
            if _plain_path(final, directory=True, required=False):
                raise StorageError("Version already has promoted artifacts")
            if _plain_path(stage, directory=True, required=False):
                shutil.rmtree(stage)
            self._check_budget()
            stage.mkdir()
            writer = ArtifactWriter(self, stage, final)
            try:
                yield writer
            finally:
                writer.closed = True
                if _plain_path(stage, directory=True, required=False):
                    shutil.rmtree(stage)

    def discard_staging(
        self, *, older_than_seconds: int = 0, dry_run: bool = False
    ) -> int:
        """Remove abandoned stages while holding the same lock as writers."""
        with self._exclusive():
            count = 0
            threshold = time.time() - older_than_seconds
            for path in self.staging.iterdir():
                try:
                    identity = UUID(path.name)
                except ValueError:
                    continue
                if (
                    path.name == str(identity)
                    and _plain_path(path, directory=True)
                    and path.stat().st_mtime <= threshold
                ):
                    if not dry_run:
                        shutil.rmtree(path)
                    count += 1
            return count

    def upload_dir(self) -> Path:
        """Create or validate the managed parent for UUID-named uploads."""
        _validate_ancestors(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        uploads = self.root / "uploads"
        _plain_path(uploads, directory=True, required=False)
        uploads.mkdir(exist_ok=True)
        return uploads

    @contextmanager
    def upload_writer(self) -> Iterator[Path]:
        """Serialize uploads and the disk checks that precede them."""
        with self._exclusive():
            yield self.upload_dir()

    def recover_interrupted(self, database_url: str) -> int:
        """A released writer lock identifies work interrupted before publication."""
        with self._exclusive(), db.connect(database_url) as conn:
            jobs = conn.execute(
                """
                SELECT j.id, j.dataset_version_id FROM reip.import_job j
                JOIN reip.dataset_version v ON v.id = j.dataset_version_id
                WHERE j.input_id IS NOT NULL AND j.status IN ('running', 'stop_requested')
                  AND v.status = 'staging'
                ORDER BY j.id FOR UPDATE OF j
                """
            ).fetchall()
            for job in jobs:
                db.fail_import(conn, job["id"], "import_interrupted")
                for directory in (self.staging, self.versions):
                    path = directory / str(job["dataset_version_id"])
                    if _plain_path(path, directory=True, required=False):
                        shutil.rmtree(path)
            return len(jobs)

    def discard_unpublished(self, conn: db.Connection, version_id: UUID | str) -> bool:
        """Clear promoted files only after PostgreSQL confirms they cannot be read."""
        identity = UUID(str(version_id))
        with self._exclusive():
            version = conn.execute(
                "SELECT status FROM reip.dataset_version WHERE id = %s FOR UPDATE",
                (identity,),
            ).fetchone()
            if version is None or version["status"] not in ("failed", "stopped"):
                return False
            path = self.versions / str(identity)
            if _plain_path(path, directory=True, required=False):
                shutil.rmtree(path)
                return True
            return False

    @contextmanager
    def open_version(
        self,
        conn: db.Connection,
        version_id: UUID | str,
    ) -> Iterator[duckdb.DuckDBPyConnection]:
        """Verify a committed manifest and expose its Parquet rows as records."""
        identity = str(UUID(str(version_id)))
        manifest = db.committed_artifacts(conn, identity)
        if not manifest:
            raise DatasetUnavailable("No committed analytical dataset is available")
        _validate_ancestors(self.root)
        _plain_path(self.versions, directory=True)
        _plain_path(self.versions / identity, directory=True)
        paths = []
        for item in manifest:
            expected = f"versions/{identity}/{_part_name(item['ordinal'])}"
            if item["relative_path"] != expected:
                raise StorageError("Invalid analytical artifact path")
            path = self.root / expected
            digest, size = _fingerprint(path)
            if digest != item["sha256"] or size != item["size_bytes"]:
                raise StorageError("Analytical artifact failed its integrity check")
            paths.append(str(path))
        with _duckdb() as connection:
            relation = connection.from_parquet(paths)
            relation.create_view("records")
            counts = connection.execute("SELECT count(*) FROM records").fetchone()
            if counts != (sum(item["row_count"] for item in manifest),):
                raise StorageError("Analytical row count differs from the manifest")
            yield connection


class ArtifactWriter:
    def __init__(self, store: ArtifactStore, stage: Path, final: Path) -> None:
        self.store = store
        self.stage = stage
        self.final = final
        self.artifacts: list[Artifact] = []
        self.closed = False
        self.promoted = False

    def write_frame(self, frame: pl.DataFrame) -> Artifact:
        if self.closed or self.promoted:
            raise StorageError("The analytical writer is no longer accepting rows")
        self.store._check_budget(max(64 * 1024, 2 * frame.estimated_size()))
        ordinal = len(self.artifacts) + 1
        part = self.stage / _part_name(ordinal)
        try:
            frame.write_parquet(part, compression="zstd")
            with part.open("rb+") as file:
                os.fsync(file.fileno())
            self.store._check_budget()
            digest, size = _fingerprint(part)
            with _duckdb() as connection:
                rows = (
                    connection.from_parquet(str(part)).aggregate("count(*)").fetchone()
                )
            if rows != (frame.height,):
                raise StorageError("Written analytical row count is incorrect")
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        artifact = Artifact(
            ordinal=ordinal,
            relative_path=f"versions/{self.final.name}/{part.name}",
            sha256=digest,
            size_bytes=size,
            row_count=frame.height,
        )
        self.artifacts.append(artifact)
        return artifact

    def promote(self) -> tuple[Artifact, ...]:
        if self.closed or self.promoted or not self.artifacts:
            raise StorageError("The analytical writer cannot promote this stage")
        self.store._check_budget()
        self.stage.rename(self.final)
        self.promoted = True
        return tuple(self.artifacts)
