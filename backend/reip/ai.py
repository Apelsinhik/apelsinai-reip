"""Loopback-only experimental enrichment jobs and manual review."""

import json
from contextlib import ExitStack
from datetime import date
from threading import Event, Lock, Thread
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import ai_extraction as extraction
from . import db, property_ai
from .config import PROJECT_ROOT, Settings
from .local_llm import (
    QWEN_4,
    RESEARCH_RSS_LIMIT,
    RUNTIME,
    ZIP_NAME,
    LocalInferenceError,
    LocalLlamaProvider,
    LocalResourceLimit,
    Profile,
    approved_files,
)
from .property_catalogue import definitions
from .research import _metadata, _problem, _records, _version
from .storage import ArtifactStore, StorageBusy, StorageError, _plain_path

router = APIRouter(prefix="/api/v1/research", tags=["Experimental AI"])
PROFILE = Profile(
    context=1536, timeout_seconds=90, batch=256, microbatch=128, repack=False
)
_WORKER_LOCK = 82450520
_QUEUE_LOCK = 82450521
_APARTMENTS = {"", "apartment", "квартира", "квартиры"}
_MAX_DESCRIPTION = 12_000


class RunCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_version_id: UUID
    request_key: UUID
    mode: Literal["rules", "enhanced"]
    source_rows: list[Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]] = Field(
        min_length=1, max_length=5
    )

    @field_validator("source_rows")
    @classmethod
    def unique_rows(cls, rows: list[int]) -> list[int]:
        if len(set(rows)) != len(rows):
            raise ValueError("Source rows must be unique.")
        return sorted(rows)


class ExternalSource(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reference: str = Field(min_length=3, max_length=500)
    checked_on: date
    evidence: str = Field(min_length=3, max_length=1200)

    @field_validator("checked_on")
    @classmethod
    def actual_date(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("A source check cannot be dated in the future.")
        return value


class ReviewCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["accept", "correct", "reject", "defer", "verify"]
    value: str | int | float | bool | dict | None = None
    note: str | None = Field(default=None, max_length=500)
    external_source: ExternalSource | None = None


_REVIEW_STATES = {
    "accept": "operator_selected",
    "correct": "manual_clarification",
    "reject": "rejected",
    "defer": "conflicting",
    "verify": "externally_verified",
}


def _candidate_state(candidate: dict) -> dict:
    status = candidate["validation_status"]
    evidence_state = {
        "reviewable": "evidence_validated",
        "conflict": "conflicting",
        "rejected": "rejected",
    }[status]
    if status == "rejected" and candidate["reason"] in {
        "missing_or_nonunique_span",
        "span_does_not_support_value",
    }:
        evidence_state = "extracted_candidate"
    latest = candidate["reviews"][0] if candidate["reviews"] else None
    return {
        **candidate,
        "evidence_state": evidence_state,
        "review_state": _REVIEW_STATES[latest["decision"]] if latest else None,
    }


def _admitted(version: db.Row) -> None:
    if (
        version["dataset_class"] not in {"synthetic", "user_local"}
        or version["status"] != "committed"
        or version["quality"] is None
    ):
        raise _problem(
            403,
            "ai_source_not_permitted",
            "AI requires a version admitted for local processing.",
        )


def _targets(request: Request, body: RunCommand) -> tuple[list, str, bool]:
    with _records(request, body.dataset_version_id) as (reader, version):
        _admitted(version)
        rows = reader.execute(
            """
            SELECT source_row, source_listing_id, description, category, disposition, raw_json, property_json
            FROM property_records WHERE source_row IN (SELECT unnest(?)) ORDER BY source_row
            """,
            [body.source_rows],
        ).fetchall()
        if [row[0] for row in rows] != body.source_rows:
            raise _problem(
                404, "record_not_found", "At least one source row was not found."
            )
        return (
            rows,
            version["profile"].get("mapping", {}).get("category", ""),
            "property_profile" in version["profile"],
        )


def _run(conn: db.Connection, run_id: UUID) -> db.Row:
    row = conn.execute("SELECT * FROM reip.ai_run WHERE id=%s", (run_id,)).fetchone()
    if row is None:
        raise _problem(404, "ai_run_not_found", "No AI run has this identifier.")
    _admitted(_version(conn, row["dataset_version_id"]))
    return row


def _same_intent(conn: db.Connection, row: db.Row, body: RunCommand) -> dict:
    source_rows = [
        target["source_row"]
        for target in conn.execute(
            "SELECT source_row FROM reip.ai_target WHERE run_id=%s ORDER BY source_row",
            (row["id"],),
        )
    ]
    if (
        row["dataset_version_id"] != body.dataset_version_id
        or row["mode"] != body.mode
        or source_rows != body.source_rows
    ):
        raise _problem(
            409,
            "ai_request_conflict",
            "The request key already has a different intent.",
        )
    _admitted(_version(conn, row["dataset_version_id"]))
    return {"id": row["id"], "status": row["status"], "reused": True}


@router.get("/ai/catalogue")
def catalogue() -> dict:
    return {
        "version": extraction.CATALOGUE_VERSION,
        "types": {
            **extraction.CATALOGUES,
            "residential_house": property_ai.fields("residential_house"),
            "land_parcel": property_ai.fields("land_parcel"),
        },
        "property_catalogue_version": property_ai.VERSION,
        "definitions": definitions(extraction.ATTRIBUTE_NAMES),
    }


def _prompt_material(universal: bool) -> str:
    base = extraction.prompt()
    return base + "\n" + property_ai.PROMPT if universal else base


@router.get("/ai/model")
def model_health(request: Request) -> dict:
    config = request.app.state.settings
    root = config.ai_artifact_root or PROJECT_ROOT / "data"
    present = (
        (root / "ai-models" / QWEN_4.filename).is_file()
        and (root / "ai-downloads" / ZIP_NAME).is_file()
        and (root / "ai-runtime" / f"llama-{RUNTIME}").is_dir()
    )
    return {
        "model": QWEN_4.repository,
        "revision": QWEN_4.revision,
        "status": "configured" if present else "missing",
    }


@router.post("/ai/runs", status_code=202)
def queue_run(request: Request, body: RunCommand) -> dict:
    with _metadata(request) as conn:
        existing = conn.execute(
            "SELECT * FROM reip.ai_run WHERE request_key=%s", (body.request_key,)
        ).fetchone()
        if existing:
            return _same_intent(conn, existing, body)
    rows, category_column, universal = _targets(request, body)
    enhanced = body.mode == "enhanced"
    with _metadata(request) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_QUEUE_LOCK,))
        existing = conn.execute(
            "SELECT * FROM reip.ai_run WHERE request_key=%s", (body.request_key,)
        ).fetchone()
        if existing:
            return _same_intent(conn, existing, body)
        count = conn.execute(
            "SELECT count(*) AS count FROM reip.ai_run WHERE status IN ('queued','running','stop_requested')"
        ).fetchone()["count"]
        if count >= 20:
            raise _problem(429, "ai_queue_full", "The local AI queue is full.")
        _admitted(_version(conn, body.dataset_version_id))
        row = conn.execute(
            """
            INSERT INTO reip.ai_run(request_key,dataset_version_id,mode,status,catalogue_version,
                                    model_version,prompt_version,prompt_sha256)
            VALUES(%s,%s,%s,'queued',%s,%s,%s,%s) RETURNING id,status
            """,
            (
                body.request_key,
                body.dataset_version_id,
                body.mode,
                property_ai.VERSION if universal else extraction.CATALOGUE_VERSION,
                Jsonb(
                    {
                        "model": QWEN_4.repository,
                        "revision": QWEN_4.revision,
                        "sha256": QWEN_4.sha256,
                        "profile": PROFILE.settings(),
                    }
                )
                if enhanced
                else None,
                (property_ai.VERSION if universal else extraction.PROMPT_VERSION)
                if enhanced
                else None,
                extraction.description_sha256(_prompt_material(universal))
                if enhanced
                else None,
            ),
        ).fetchone()
        for (
            source_row,
            listing_id,
            description,
            category,
            disposition,
            raw,
            document,
        ) in rows:
            columns = json.loads(raw)["columns"]
            details = json.loads(document) if document is not None else None
            original = extraction.structured_values(columns)
            if details is None:
                legacy = (
                    (category or columns.get(category_column) or "").strip().casefold()
                )
                property_type = "apartment" if legacy in _APARTMENTS else "unknown"
            else:
                property_type = details["type"]
                if property_type != "apartment":
                    original = {
                        field: {"raw": value["raw"], "normalized": value["value"]}
                        for field, value in details["attributes"].items()
                    }
            reason = (
                "record_not_accepted"
                if disposition != "accepted"
                else "unsupported_property_type"
                if property_type == "unknown"
                else "no_description"
                if not description or not description.strip()
                else "description_too_long"
                if len(description) > _MAX_DESCRIPTION
                else None
            )
            desc = None if reason else description
            conn.execute(
                """
                INSERT INTO reip.ai_target(run_id, source_row, source_listing_id, description,
                    description_sha256, original_values, status, error_code, property_type)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    row["id"],
                    source_row,
                    listing_id,
                    desc,
                    extraction.description_sha256(desc) if desc else None,
                    Jsonb(original),
                    "skipped" if reason else "pending",
                    reason,
                    property_type,
                ),
            )
    request.app.state.ai_worker.wake.set()
    return {**row, "reused": False}


@router.get("/ai/runs/{run_id}")
def run_details(request: Request, run_id: UUID) -> dict:
    with _metadata(request) as conn:
        row = _run(conn, run_id)
        targets = conn.execute(
            "SELECT * FROM reip.ai_target WHERE run_id=%s ORDER BY source_row",
            (run_id,),
        ).fetchall()
        candidates = conn.execute(
            """
            SELECT c.*, COALESCE((SELECT jsonb_agg(jsonb_build_object(
                'start',e.start_offset,'end',e.end_offset,'quote',e.quote) ORDER BY e.start_offset)
                FROM reip.ai_evidence e WHERE e.candidate_id=c.id), '[]') AS evidence,
                COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.created_at DESC,r.id DESC)
                FROM reip.ai_review r WHERE r.candidate_id=c.id),'[]') AS reviews
            FROM reip.ai_candidate c WHERE c.run_id=%s ORDER BY c.source_row,c.attribute,c.id
            """,
            (run_id,),
        ).fetchall()
    return {
        **row,
        "llm_calls": sum(target["llm_attempted"] for target in targets),
        "targets": [
            {
                **target,
                "candidates": [
                    _candidate_state(c)
                    for c in candidates
                    if c["source_row"] == target["source_row"]
                ],
            }
            for target in targets
        ],
    }


@router.get("/datasets/{version_id}/records/{source_row}/ai-runs")
def record_runs(request: Request, version_id: UUID, source_row: int) -> dict:
    with _metadata(request) as conn:
        _admitted(_version(conn, version_id))
        return {
            "items": conn.execute(
                """
            SELECT r.id,r.mode,r.status,r.created_at,r.finished_at,t.status AS target_status
            FROM reip.ai_run r JOIN reip.ai_target t ON t.run_id=r.id
            WHERE r.dataset_version_id=%s AND t.source_row=%s
            ORDER BY r.created_at DESC,r.id DESC LIMIT 20
            """,
                (version_id, source_row),
            ).fetchall()
        }


@router.post("/ai/runs/{run_id}/stop")
def stop_run(request: Request, run_id: UUID) -> dict:
    with _metadata(request) as conn:
        _run(conn, run_id)
        row = conn.execute(
            """
            UPDATE reip.ai_run
            SET status=CASE status WHEN 'queued' THEN 'stopped' WHEN 'running' THEN 'stop_requested' ELSE status END,
                finished_at=CASE WHEN status='queued' THEN now() ELSE finished_at END
            WHERE id=%s RETURNING id,status
            """,
            (run_id,),
        ).fetchone()
        if row["status"] == "stopped":
            conn.execute(
                "UPDATE reip.ai_target SET status='stopped' WHERE run_id=%s AND status='pending'",
                (run_id,),
            )
    request.app.state.ai_worker.cancel(run_id)
    return row


@router.post("/ai/runs/{run_id}/candidates/{candidate_id}/reviews", status_code=201)
def review(
    request: Request, run_id: UUID, candidate_id: UUID, body: ReviewCommand
) -> dict:
    with _metadata(request) as conn:
        conn.execute("SELECT id FROM reip.ai_run WHERE id=%s FOR UPDATE", (run_id,))
        row = _run(conn, run_id)
        if row["status"] not in {"completed", "stopped", "failed"}:
            raise _problem(
                409, "ai_run_in_progress", "Wait for the run to finish before review."
            )
        candidate = conn.execute(
            "SELECT * FROM reip.ai_candidate WHERE id=%s AND run_id=%s FOR UPDATE",
            (candidate_id, run_id),
        ).fetchone()
        if candidate is None:
            raise _problem(
                404, "ai_candidate_not_found", "No candidate has this identifier."
            )
        if (body.decision == "verify") != (body.external_source is not None):
            raise _problem(
                422,
                "ai_review_source_required",
                "External verification requires a source reference, date and evidence.",
            )
        if body.decision == "defer" and candidate["validation_status"] != "conflict":
            raise _problem(
                422, "ai_review_not_conflicting", "Only a conflict can be deferred."
            )
        value = None
        if body.decision == "accept":
            if candidate["validation_status"] == "rejected" or (
                candidate["validation_status"] == "conflict" and not body.note
            ):
                raise _problem(
                    422,
                    "ai_review_evidence",
                    "Review the conflict and supply an explanation.",
                )
            value = candidate["normalized_value"]
        elif body.decision in {"correct", "verify"}:
            if body.decision == "correct" and not body.note:
                raise _problem(
                    422, "ai_review_note_required", "Explain the correction."
                )
            try:
                chosen = (
                    candidate["normalized_value"]
                    if body.decision == "verify" and body.value is None
                    else body.value
                )
                kind = conn.execute(
                    "SELECT property_type FROM reip.ai_target WHERE run_id=%s AND source_row=%s",
                    (run_id, candidate["source_row"]),
                ).fetchone()["property_type"]
                engine = extraction if kind == "apartment" else property_ai
                value = engine.normalized(candidate["attribute"], chosen)
            except (ValueError, ValidationError):
                raise _problem(
                    422,
                    "ai_review_value",
                    "The correction is invalid for this attribute.",
                ) from None
        if (
            body.decision in {"accept", "correct", "verify"}
            and conn.execute(
                """
            SELECT 1 FROM reip.ai_candidate sibling
            JOIN LATERAL (
                SELECT decision FROM reip.ai_review WHERE candidate_id=sibling.id
                ORDER BY created_at DESC,id DESC LIMIT 1
            ) latest ON latest.decision IN ('accept','correct','verify')
            WHERE sibling.run_id=%s AND sibling.source_row=%s AND sibling.attribute=%s AND sibling.id<>%s
            LIMIT 1
            """,
                (run_id, candidate["source_row"], candidate["attribute"], candidate_id),
            ).fetchone()
        ):
            raise _problem(
                409,
                "ai_review_already_resolved",
                "Another candidate already has an effective decision.",
            )
        return conn.execute(
            """
            INSERT INTO reip.ai_review(candidate_id,decision,reviewed_value,note,external_source)
            VALUES(%s,%s,%s,%s,%s) RETURNING *
            """,
            (
                candidate_id,
                body.decision,
                Jsonb(value) if value is not None else None,
                body.note,
                Jsonb(body.external_source.model_dump(mode="json"))
                if body.external_source
                else None,
            ),
        ).fetchone()


def build_provider(
    settings: Settings, run_id: UUID, cancel: Event
) -> LocalLlamaProvider:
    exe, model = approved_files(QWEN_4, artifact_root=settings.ai_artifact_root)
    logs = settings.data_dir / "ai-logs"
    _plain_path(logs, directory=True, required=False)
    logs.mkdir(exist_ok=True)
    return LocalLlamaProvider(
        exe,
        model,
        PROFILE,
        logs / f"{run_id}.log",
        artifact=QWEN_4,
        rss_limit_bytes=RESEARCH_RSS_LIMIT,
        cancel=cancel,
    )


class AIWorker:
    """One leased run at a time, with persisted queue and bounded local work."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.url = (
            settings.database_url.get_secret_value() if settings.database_url else ""
        )
        self.store = ArtifactStore(settings.data_dir)
        self.wake = Event()
        self.shutdown = Event()
        self.lock = Lock()
        self.current: tuple[UUID, Event] | None = None
        self.thread = Thread(target=self._loop, name="reip-ai", daemon=True)

    def start(self) -> None:
        if self.url:
            self.thread.start()

    def cancel(self, run_id: UUID) -> None:
        with self.lock:
            if self.current and self.current[0] == run_id:
                self.current[1].set()
        self.wake.set()

    def close(self) -> None:
        self.shutdown.set()
        with self.lock:
            if self.current:
                self.current[1].set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join(timeout=8)

    def _loop(self) -> None:
        while not self.shutdown.is_set():
            try:
                with db.connect(self.url) as lease:
                    locked = lease.execute(
                        "SELECT pg_try_advisory_lock(%s) AS locked", (_WORKER_LOCK,)
                    ).fetchone()["locked"]
                    if locked:
                        job = self._claim(lease)
                        lease.commit()
                        if job:
                            self._run_job(job)
                            continue
            except (OSError, psycopg.Error):
                pass
            self.wake.wait(0.5)
            self.wake.clear()

    @staticmethod
    def _claim(conn: db.Connection) -> db.Row | None:
        conn.execute(
            """
            WITH abandoned AS (
                UPDATE reip.ai_run SET status=CASE status WHEN 'running' THEN 'failed' ELSE 'stopped' END,
                    error_code='interrupted', finished_at=now()
                WHERE status IN ('running','stop_requested') RETURNING id,status
            )
            UPDATE reip.ai_target t SET status=a.status, error_code='interrupted'
            FROM abandoned a WHERE t.run_id=a.id AND t.status='pending'
            """
        )
        return conn.execute(
            """
            UPDATE reip.ai_run SET status='running'
            WHERE id=(SELECT id FROM reip.ai_run WHERE status='queued'
                      ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING *
            """
        ).fetchone()

    def _may_continue(self, job: db.Row, cancel: Event) -> bool:
        if self.shutdown.is_set() or cancel.is_set():
            return False
        with db.connect(self.url) as conn:
            row = conn.execute(
                "SELECT status FROM reip.ai_run WHERE id=%s", (job["id"],)
            ).fetchone()
            version = db.get_dataset_version(conn, job["dataset_version_id"])
            return bool(
                row
                and row["status"] == "running"
                and version
                and version["quality"] is not None
            )

    def _run_job(self, job: db.Row) -> None:
        cancel = Event()
        run_id = job["id"]
        with self.lock:
            self.current = (run_id, cancel)
        status, error = "completed", None
        try:
            universal = job["catalogue_version"] == property_ai.VERSION
            prompt = _prompt_material(universal) if job["mode"] == "enhanced" else ""
            if prompt and extraction.description_sha256(prompt) != job["prompt_sha256"]:
                raise RuntimeError("Prompt version changed after queueing.")
            with db.connect(self.url) as conn:
                targets = conn.execute(
                    "SELECT * FROM reip.ai_target WHERE run_id=%s AND status='pending' ORDER BY source_row",
                    (run_id,),
                ).fetchall()
            with ExitStack() as stack:
                provider = None
                model_failure = None
                for target in targets:
                    if not self._may_continue(job, cancel):
                        status = "stopped"
                        break
                    started = perf_counter()
                    text = target["description"]
                    kind = target["property_type"]
                    original = target["original_values"]
                    enhanced = job["mode"] == "enhanced"
                    if kind == "apartment":
                        facts = extraction.rules(text)
                        rows = extraction.candidates(text, facts, original)
                        desired = (
                            extraction.llm_targets(text, facts) if enhanced else ()
                        )
                        current_prompt = extraction.prompt() if enhanced else ""
                    else:
                        facts = property_ai.rules(text, kind)
                        rows = property_ai.candidates(text, facts, original, kind)
                        desired = (
                            property_ai.llm_targets(text, facts, kind)
                            if enhanced
                            else ()
                        )
                        current_prompt = property_ai.PROMPT
                    measures = {}
                    reason = model_failure if desired else None
                    if desired and len(text) > extraction.LLM_DESCRIPTION_LIMIT:
                        reason = "description_too_long_for_model"
                    elif desired and not reason:
                        try:
                            if provider is None:
                                stack.enter_context(self.store.inference_slot())
                                provider = stack.enter_context(
                                    build_provider(self.settings, run_id, cancel)
                                )
                            if not self._may_continue(job, cancel):
                                status = "stopped"
                                break
                            with db.connect(self.url) as conn:
                                conn.execute(
                                    "UPDATE reip.ai_target SET llm_attempted=true WHERE run_id=%s AND source_row=%s",
                                    (run_id, target["source_row"]),
                                )
                            result = provider.extract(
                                current_prompt,
                                text,
                                None,
                                extraction.schema_for(text, desired)
                                if kind == "apartment"
                                else property_ai.schema_for(desired),
                            )
                            content = result.get("content")
                            if not isinstance(content, str):
                                raise TypeError("Invalid model response.")
                            rows = (
                                extraction.candidates(
                                    text, facts, original, content, desired
                                )
                                if kind == "apartment"
                                else property_ai.candidates(
                                    text, facts, original, kind, content, desired
                                )
                            )
                            measures = {
                                key: result.get(key)
                                for key in (
                                    "elapsed_ms",
                                    "ttft_ms",
                                    "input_tokens",
                                    "generated_tokens",
                                )
                            }
                            measures.update(
                                {
                                    key: provider.measurements().get(key)
                                    for key in ("load_ms", "peak_rss_bytes")
                                }
                            )
                        except StorageBusy:
                            model_failure = reason = "import_busy"
                        except LocalResourceLimit:
                            model_failure = reason = "model_resource_limit"
                        except (OSError, LocalInferenceError, StorageError):
                            model_failure = reason = (
                                "model_unavailable"
                                if provider is None
                                else "model_runtime_error"
                            )
                        except (ValueError, TypeError):
                            reason = "invalid_model_response"
                    if not self._may_continue(job, cancel):
                        status = "stopped"
                        break
                    measures["processing_ms"] = round(
                        (perf_counter() - started) * 1000, 2
                    )
                    if not self._save(target, rows, reason, measures):
                        status = "stopped"
                        break
        except (OSError, psycopg.Error, RuntimeError, ValueError):
            status, error = "failed", "processing_error"
        finally:
            with self.lock:
                self.current = None
            self._finish(run_id, status, error)

    def _save(
        self, target: db.Row, rows: list[dict], reason: str | None, measures: dict
    ) -> bool:
        resolved = {item["attribute"] for item in rows if item["status"] != "rejected"}
        kind = target["property_type"]
        expected = (
            extraction.ATTRIBUTE_NAMES
            if kind == "apartment"
            else property_ai.fields(kind)
        )
        missing = [name for name in expected if name not in resolved]
        args = (target["run_id"], target["source_row"])
        with db.connect(self.url) as conn:
            parent = conn.execute(
                "SELECT status FROM reip.ai_run WHERE id=%s FOR UPDATE",
                (target["run_id"],),
            ).fetchone()
            if parent["status"] != "running":
                return False
            for item in rows:
                candidate = conn.execute(
                    """
                    INSERT INTO reip.ai_candidate(run_id,source_row,attribute,extracted_value,
                        normalized_value,mechanisms,validation_status,reason,conflict_reasons)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                    """,
                    (
                        *args,
                        item["attribute"],
                        Jsonb(item["extracted"]),
                        Jsonb(item["value"]),
                        Jsonb(item["mechanisms"]),
                        item["status"],
                        item["reason"],
                        Jsonb(item["conflict_reasons"]),
                    ),
                ).fetchone()
                for span in item["spans"]:
                    conn.execute(
                        "INSERT INTO reip.ai_evidence VALUES(%s,%s,%s,%s)",
                        (candidate["id"], span["start"], span["end"], span["quote"]),
                    )
            conn.execute(
                """
                UPDATE reip.ai_target SET status='processed',missing_attributes=%s,error_code=%s,measurements=%s
                WHERE run_id=%s AND source_row=%s
                """,
                (Jsonb(missing), reason, Jsonb(measures), *args),
            )
            return True

    def _finish(self, run_id: UUID, status: str, error: str | None) -> None:
        with db.connect(self.url) as conn:
            row = conn.execute(
                """
                UPDATE reip.ai_run SET status=CASE WHEN status='stop_requested' THEN 'stopped' ELSE %s END,
                    error_code=%s,finished_at=now() WHERE id=%s RETURNING status
                """,
                (status, error, run_id),
            ).fetchone()
            if row["status"] != "completed":
                conn.execute(
                    "UPDATE reip.ai_target SET status=%s,error_code=%s WHERE run_id=%s AND status='pending'",
                    (row["status"], error, run_id),
                )
