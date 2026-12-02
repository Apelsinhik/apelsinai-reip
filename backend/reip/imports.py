"""Bounded local upload, CSV import, and full-file restart."""

import hashlib
import json
import logging
import shutil
from asyncio import Lock
from asyncio import sleep as async_sleep
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from typing import Annotated, BinaryIO, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from . import db
from .config import Settings
from .csv_ingest import (
    FIELDS,
    MAX_BYTES,
    UNIVERSAL_ALIASES,
    CsvError,
    Quality,
    normalize_batches,
    preview,
    validate_mapping,
)
from .itmo import ORIGINAL_SHA
from .property_model import VERSION, Admission, ImportProfile
from .storage import ArtifactStore, StorageBusy, StorageError, StorageLimit, _plain_path

router = APIRouter(prefix="/api/v1/research", tags=["CSV import"])
WORKER_LOGGER = logging.getLogger("reip.http")
MAX_UPLOAD_BYTES = MAX_BYTES + 65536
MAX_INPUT_STORAGE = 256 * 1024**2
MAX_UPLOADS = 256
MAX_RECEIPT_BYTES = 64 * 1024
CHUNK_BYTES = 1024**2
STORAGE_RETRY_SECONDS = 0.25
STORAGE_RETRY_INTERVAL = 0.05

JobState = Literal[
    "queued",
    "running",
    "waiting_limit",
    "stop_requested",
    "committed",
    "failed",
    "stopped",
]


class UploadPreview(BaseModel):
    upload_id: UUID
    filename: str
    encoding: str
    delimiter: str
    columns: list[str]
    sample: list[list[str]]
    suggested_mapping: dict[str, str]
    dataset_class: Literal["synthetic", "user_local"] = "synthetic"


class Receipt(BaseModel):
    filename: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    encoding: str
    delimiter: str
    columns: list[str]
    admission: Admission | None = None


class ImportCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_id: UUID
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    mapping: dict[str, str] = Field(max_length=len(FIELDS) + len(UNIVERSAL_ALIASES))
    property_profile: ImportProfile | None = None


class ImportJob(BaseModel):
    job_id: UUID
    dataset_id: UUID
    dataset_version_id: UUID
    status: JobState
    attempt: int
    processed: int
    accepted: int
    quarantined: int
    excluded: int
    input_count: int | None = None
    error_code: str | None = None
    reused: bool = False


class ImportAborted(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code


class MultipartLimit(MultiPartException):
    pass


class BoundedMultipart(MultiPartParser):
    # The whole request is bounded below this threshold, so multipart parsing
    # keeps file parts in RAM until written into the managed local store.
    spool_max_size = MAX_UPLOAD_BYTES


def _problem(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _input_paths(
    upload_dir: Path, upload_id: UUID, *, required: bool = True
) -> tuple[Path, Path]:
    directory = upload_dir / str(upload_id)
    _plain_path(directory, directory=True, required=required)
    receipt, source = directory / "receipt.json", directory / "source.csv"
    _plain_path(source, directory=False, required=required)
    _plain_path(receipt, directory=False, required=required)
    return receipt, source


def _fingerprint(stream: BinaryIO, destination: BinaryIO | None = None) -> str:
    digest = hashlib.sha256()
    total = 0
    while chunk := stream.read(CHUNK_BYTES):
        total += len(chunk)
        if total > MAX_BYTES:
            raise ImportAborted("csv_too_large")
        digest.update(chunk)
        if destination is not None:
            destination.write(chunk)
    return digest.hexdigest()


def _reserve_input_space(directory: Path, size: int, min_free_bytes: int) -> None:
    used = 0
    count = 0
    for item in directory.iterdir():
        _plain_path(item, directory=True)
        count += 1
        for part in item.iterdir():
            _plain_path(part, directory=False)
            used += part.stat().st_size
    if count >= MAX_UPLOADS or used + size > MAX_INPUT_STORAGE:
        raise StorageLimit("Input storage budget reached")
    if shutil.disk_usage(directory).free - size < min_free_bytes:
        raise StorageLimit("Storage reserve reached")


def _save_upload(
    store: ArtifactStore, file: UploadFile, admission: Admission | None = None
) -> UploadPreview:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if (
        len(filename) > 150
        or any(ord(char) < 32 for char in filename)
        or not filename.lower().endswith(".csv")
    ):
        raise _problem(422, "csv_required", "Choose a CSV file.")

    size = file.size
    if size is None or size > MAX_BYTES:
        raise _problem(413, "csv_too_large", "The CSV exceeds the 16 MiB limit.")
    upload_id = uuid4()
    try:
        with store.upload_writer() as directory:
            _reserve_input_space(
                directory, size + MAX_RECEIPT_BYTES, store.min_free_bytes
            )
            receipt_path, source = _input_paths(directory, upload_id, required=False)
            source.parent.mkdir()
            uploaded = False
            try:
                with source.open("xb") as destination:
                    sha256 = _fingerprint(file.file, destination)
                if sha256 == ORIGINAL_SHA:
                    raise CsvError("historical_source_blocked")
                info = preview(source)
                receipt = Receipt.model_validate(
                    {
                        **info,
                        "filename": filename,
                        "sha256": sha256,
                        "admission": admission,
                    }
                )
                receipt_payload = receipt.model_dump_json().encode("utf-8")
                if len(receipt_payload) > MAX_RECEIPT_BYTES:
                    raise CsvError("csv_header_too_large")
                with receipt_path.open("xb") as output:
                    output.write(receipt_payload)
                result = UploadPreview.model_validate(
                    {
                        **info,
                        "upload_id": upload_id,
                        "filename": filename,
                        "dataset_class": "user_local" if admission else "synthetic",
                    }
                )
                uploaded = True
                return result
            finally:
                if not uploaded:
                    shutil.rmtree(source.parent)
    except CsvError as exc:
        raise _problem(422, exc.code, "The CSV cannot be previewed.") from None
    except ImportAborted:
        raise _problem(
            413, "csv_too_large", "The CSV exceeds the 16 MiB limit."
        ) from None
    except StorageBusy:
        raise _problem(
            409, "storage_busy", "An import is using local storage. Try again."
        ) from None
    except StorageLimit:
        raise _problem(
            507, "storage_limit", "The local storage limit has been reached."
        ) from None
    except (OSError, StorageError):
        raise _problem(
            503, "storage_unavailable", "Local input storage is unavailable."
        ) from None


def _receipt(store: ArtifactStore, upload_id: UUID) -> tuple[Receipt, Path]:
    receipt_path, source = _input_paths(store.upload_dir(), upload_id)
    with receipt_path.open("rb") as file:
        content = file.read(MAX_RECEIPT_BYTES + 1)
    if len(content) > MAX_RECEIPT_BYTES:
        raise OSError("The stored upload metadata exceeds its bound")
    receipt = Receipt.model_validate_json(content)
    return receipt, source


def _job(row: db.Row, *, reused: bool = False) -> ImportJob:
    completed = row["status"] == "completed"
    return ImportJob(
        job_id=row["id"],
        dataset_id=row["dataset_id"],
        dataset_version_id=row["dataset_version_id"],
        status="committed" if completed else row["status"],
        attempt=row["attempt"],
        processed=row["processed"],
        accepted=row["accepted"],
        quarantined=row["quarantined"],
        excluded=row["excluded"],
        input_count=row["processed"] if completed else None,
        error_code=row["error_code"],
        reused=reused,
    )


class ImportWorker:
    """Serialize CSV execution and persist attempts in the PostgreSQL queue."""

    def __init__(self, settings: Settings) -> None:
        self.url = (
            settings.database_url.get_secret_value() if settings.database_url else ""
        )
        self.store = ArtifactStore(settings.data_dir)
        self.preview_lock = Lock()
        self.wake = Event()
        self.shutdown = Event()
        self.thread = Thread(target=self._run, name="reip-import", daemon=True)

    def start(self) -> None:
        if self.url:
            self.thread.start()

    def close(self) -> None:
        self.shutdown.set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(timeout=8)

    def _run(self) -> None:
        recovered = False
        while not self.shutdown.is_set():
            try:
                if not recovered:
                    self.store.recover_interrupted(self.url)
                    recovered = True
                with db.connect(self.url) as conn:
                    job = db.next_queued_import(conn)
                if job is not None:
                    self._process(job)
                    continue
            except StorageBusy:
                pass
            except (OSError, StorageError, psycopg.Error):
                recovered = False
            self.wake.wait(0.5)
            self.wake.clear()

    def _checkpoint(self, conn: db.Connection, job_id: UUID) -> None:
        if self.shutdown.is_set():
            raise ImportAborted("interrupted")
        current = db.get_job(conn, job_id)
        if current is None or current["status"] != "running":
            raise ImportAborted("stopped")

    def _process(self, next_job: db.Row) -> None:
        job_id, version_id = next_job["id"], next_job["dataset_version_id"]
        claimed = False
        try:
            with self.store.writer(version_id) as writer:
                with db.connect(self.url) as conn:
                    claimed = db.claim_import(conn, job_id) is not None
                    job = db.get_job(conn, job_id)
                    if claimed and not db.import_allowed(conn, version_id):
                        db.fail_import(conn, job_id, "source_not_permitted")
                        return
                if not claimed or job is None:
                    return
                receipt, path = _receipt(self.store, job["input_id"])
                with path.open("rb") as source:
                    if (
                        _fingerprint(source) != receipt.sha256
                        or receipt.sha256 != job["source_sha256"]
                    ):
                        raise ImportAborted("source_changed")
                quality = Quality()
                profile = job["profile"]
                observations = [] if "property_profile" in profile else None
                with db.connect(self.url) as conn:
                    self._checkpoint(conn, job_id)
                    conn.commit()
                    for frame in normalize_batches(
                        path, profile, profile["mapping"], quality=quality
                    ):
                        self._checkpoint(conn, job_id)
                        writer.write_frame(frame)
                        if observations is not None:
                            observations.extend(
                                {
                                    "source_row": row,
                                    "source_listing_id": identifier,
                                    "attributes": json.loads(document),
                                }
                                for row, identifier, document in frame.select(
                                    "source_row", "source_listing_id", "property_json"
                                ).iter_rows()
                            )
                        counts = quality.as_dict()
                        db.update_import_progress(
                            conn,
                            job_id,
                            **{field: counts[field] for field in db.COUNT_FIELDS},
                        )
                        conn.commit()
                    self._checkpoint(conn, job_id)
                    artifacts = writer.promote()
                    db.finish_import(
                        conn,
                        job_id,
                        artifacts=artifacts,
                        quality=quality.as_dict(),
                        observations=observations,
                    )
        except StorageBusy:
            raise
        except Exception as exc:
            if not claimed and not isinstance(exc, StorageLimit):
                raise
            code = "import_failed"
            if isinstance(exc, (CsvError, ImportAborted)):
                code = exc.code
            elif isinstance(exc, StorageLimit):
                code = "storage_limit"
            elif isinstance(exc, (OSError, ValidationError)):
                code = "source_unavailable"
            with db.connect(self.url) as conn:
                db.fail_import(conn, job_id, code)
            with db.connect(self.url) as conn:
                self.store.discard_unpublished(conn, version_id)
            WORKER_LOGGER.info(
                json.dumps(
                    {"event": "import_ended", "job_id": str(job_id), "code": code}
                )
            )

    @contextmanager
    def connection(self) -> Iterator[db.Connection]:
        if not self.url:
            raise _problem(
                503, "database_unavailable", "The local database is unavailable."
            )
        try:
            with db.connect(self.url) as conn:
                yield conn
        except (
            psycopg.OperationalError,
            psycopg.errors.UndefinedTable,
            psycopg.errors.InvalidSchemaName,
        ):
            raise _problem(
                503, "database_unavailable", "The local database is unavailable."
            ) from None


async def _limited_chunks(request: Request) -> AsyncIterator[bytes]:
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_UPLOAD_BYTES:
            raise MultipartLimit("The upload exceeds the limit")
        yield chunk


@router.post(
    "/uploads/preview",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {
                            "file": {"type": "string", "format": "binary"},
                            "synthetic": {"type": "boolean", "const": True},
                            "admission": {
                                "type": "string",
                                "description": "Local use attestation as JSON",
                            },
                        },
                    }
                }
            },
        }
    },
)
async def preview_upload(request: Request) -> UploadPreview:
    worker: ImportWorker = request.app.state.import_worker
    if worker.preview_lock.locked():
        raise _problem(409, "upload_busy", "Another CSV is being previewed.")
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "multipart/form-data"
    ):
        raise _problem(
            415, "multipart_required", "Upload the CSV as multipart form data."
        )
    async with worker.preview_lock:
        try:
            form = await BoundedMultipart(
                request.headers,
                _limited_chunks(request),
                max_files=1,
                max_fields=2,
                max_part_size=8192,
            ).parse()
        except MultipartLimit:
            raise _problem(
                413, "csv_too_large", "The CSV exceeds the 16 MiB limit."
            ) from None
        except MultiPartException:
            raise _problem(
                422, "upload_invalid", "The multipart upload is invalid."
            ) from None
        try:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                raise _problem(422, "csv_required", "Choose a CSV file.")
            admission = None
            supplied = form.get("admission")
            if isinstance(supplied, str) and form.get("synthetic") == "false":
                try:
                    admission = Admission.model_validate_json(supplied)
                except ValidationError:
                    raise _problem(
                        422,
                        "admission_invalid",
                        "Complete the local source attestation.",
                    ) from None
            elif form.get("synthetic") != "true" or supplied is not None:
                raise _problem(
                    422, "synthetic_required", "Confirm that the CSV is synthetic."
                )
            deadline = monotonic() + STORAGE_RETRY_SECONDS
            while True:
                try:
                    return await run_in_threadpool(
                        _save_upload, worker.store, file, admission
                    )
                except HTTPException as exc:
                    if (
                        not isinstance(exc.detail, dict)
                        or exc.detail.get("code") != "storage_busy"
                        or monotonic() >= deadline
                    ):
                        raise
                    await async_sleep(STORAGE_RETRY_INTERVAL)
        finally:
            await form.close()


@router.post("/imports", status_code=202)
def create_import(body: ImportCommand, request: Request) -> ImportJob:
    worker: ImportWorker = request.app.state.import_worker
    try:
        receipt, _ = _receipt(worker.store, body.upload_id)
    except (StorageError, OSError, ValidationError):
        raise _problem(
            404, "upload_not_found", "The staged CSV is unavailable."
        ) from None
    try:
        property_profile = body.property_profile or (
            ImportProfile() if receipt.admission else None
        )
        validate_mapping(
            receipt.columns, body.mapping, universal=property_profile is not None
        )
    except CsvError as exc:
        raise _problem(422, exc.code, "Review the source column mapping.") from None
    profile = {
        "encoding": receipt.encoding,
        "delimiter": receipt.delimiter,
        "columns": receipt.columns,
        "mapping": body.mapping,
        "rules_version": "1",
    }
    admission = receipt.admission.model_dump(mode="json") if receipt.admission else None
    if property_profile is not None:
        profile.update(
            property_profile=property_profile.model_dump(), rules_version=VERSION
        )
    if admission:
        profile["admission_sha256"] = hashlib.sha256(
            json.dumps(admission, sort_keys=True).encode()
        ).hexdigest()
    try:
        with worker.connection() as conn:
            info = db.create_import(
                conn,
                name=body.name,
                source_name=receipt.filename,
                sha256=receipt.sha256,
                profile=profile,
                input_id=body.upload_id,
                dataset_class="user_local" if admission else "synthetic",
                admission=admission,
            )
            job = db.get_job(conn, info["job_id"])
            assert job is not None
    except db.ImportStateError:
        raise _problem(
            403, "source_not_permitted", "Import is unavailable for this source."
        ) from None
    worker.wake.set()
    return _job(job, reused=info["reused"])


def _require_job(conn: db.Connection, job_id: UUID) -> db.Row:
    row = db.get_job(conn, job_id)
    if row is None or row["input_id"] is None:
        raise _problem(404, "import_not_found", "The import job was not found.")
    return row


@router.get("/imports/{job_id}")
def import_status(job_id: UUID, request: Request) -> ImportJob:
    worker: ImportWorker = request.app.state.import_worker
    with worker.connection() as conn:
        return _job(_require_job(conn, job_id))


@router.post("/imports/{job_id}/stop")
def stop_import(job_id: UUID, request: Request) -> ImportJob:
    worker: ImportWorker = request.app.state.import_worker
    with worker.connection() as conn:
        _require_job(conn, job_id)
        db.request_stop(conn, job_id)
        return _job(_require_job(conn, job_id))


@router.post("/imports/{job_id}/restart", status_code=202)
def restart_import(job_id: UUID, request: Request) -> ImportJob:
    worker: ImportWorker = request.app.state.import_worker
    with worker.connection() as conn:
        row = _require_job(conn, job_id)
        if row["status"] not in {"stopped", "failed"}:
            raise _problem(
                409, "restart_unavailable", "Only failed or stopped jobs can restart."
            )
        try:
            _, path = _receipt(worker.store, row["input_id"])
            with path.open("rb") as source:
                if _fingerprint(source) != row["source_sha256"]:
                    raise ImportAborted("source_changed")
            deadline = monotonic() + STORAGE_RETRY_SECONDS
            while True:
                try:
                    worker.store.discard_unpublished(conn, row["dataset_version_id"])
                    break
                except StorageBusy:
                    if monotonic() >= deadline:
                        raise
                    sleep(STORAGE_RETRY_INTERVAL)
        except StorageBusy:
            raise _problem(
                409, "storage_busy", "An import is using local storage. Try again."
            ) from None
        except (StorageError, OSError, ValidationError, ImportAborted):
            raise _problem(
                409, "source_changed", "The staged CSV is missing or has changed."
            ) from None
        if db.restart_import(conn, job_id) is None:
            raise _problem(409, "restart_unavailable", "The import state has changed.")
        job = _job(_require_job(conn, job_id))
    worker.wake.set()
    return job
