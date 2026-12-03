"""Persistent, locally governed ML studies and bounded worker lifecycle."""

import json
import os
import subprocess
import sys
from tempfile import TemporaryFile
from threading import Event, Thread
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4

import psutil
import psycopg
from fastapi import APIRouter, HTTPException, Request
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import db
from .config import PROJECT_ROOT
from .feature_data import Id, active_dataset, read_matrix
from .feature_sources import canonical, digest
from .local_llm import RAM_RESERVE
from .research import _metadata, _problem
from .storage import ArtifactStore, StorageError

router = APIRouter(
    prefix="/api/v1/research/ml/experiments", tags=["Machine Learning Lab"]
)
START_RAM = RAM_RESERVE + 512 * 1024**2
RSS_LIMIT = 768 * 1024**2
TIME_LIMIT = 60
THREADS = 2
WORKER_LOCK = 82450812
MAX_OUTPUT = 16 * 1024**2
WORKLOADS = {
    "ml_experiment": "backend.reip.ml_compute",
    "math_execution": "backend.reip.math_compute",
}


def queue_size(conn):
    return conn.execute("""SELECT
        (SELECT count(*) FROM reip.ml_experiment WHERE status IN ('queued','running')) +
        (SELECT count(*) FROM reip.math_execution WHERE status IN ('queued','running')) AS n
        """).fetchone()["n"]


class Experiment(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    feature_dataset_id: UUID
    features: list[Id] = Field(min_length=1, max_length=24)
    algorithm: Literal["kmeans", "dummy", "linear", "ridge"]
    target: Literal["offer_price"] | None = None
    seed: int = Field(42, ge=0, le=2**32 - 1)
    split: Literal["grouped", "temporal", "spatial"] = "grouped"
    clusters: int = Field(3, ge=2, le=12)
    alpha: float = Field(1, gt=0, le=10**5)

    @model_validator(mode="after")
    def valid_target(self):
        if len(set(self.features)) != len(self.features):
            raise ValueError("Choose each feature once.")
        if (self.algorithm == "kmeans") != (self.target is None):
            raise ValueError("Select an offer price target for regression.")
        return self


def eligible_definitions(entry, command):
    manifest = entry["manifest"]
    if manifest["source_class"] != "synthetic":
        raise _problem(
            403,
            "ml_synthetic_only",
            "The current research phase trains only on admitted synthetic sources.",
        )
    recipe = manifest["recipe"]
    if recipe["ai_policy"] == "experimental" or recipe["spatial_policy"] != "as_of":
        raise _problem(
            422,
            "ml_evidence_policy",
            "Predictors require reviewed AI and historical GIS evidence policies.",
        )
    resolved = {item["id"]: item for item in manifest["resolved_definitions"]}
    materialized = {item["id"] for item in manifest["definitions"]}
    unsafe = {
        "offer_price",
        "offer_price_per_m2",
        "house_offer_per_m2",
        "land_offer_per_sotka",
        "local_median_offer_price",
        "listings_within_1000m",
    }

    def check(name, seen):
        if name in unsafe or name in seen or name not in resolved:
            return False
        definition = resolved[name]
        if definition["purpose"] != "predictor" and name != "observation_date":
            return False
        return all(check(key, seen | {name}) for key in definition["dependencies"])

    if any(
        name not in materialized
        or resolved[name]["purpose"] != "predictor"
        or not check(name, set())
        for name in command["features"]
    ):
        raise _problem(
            422,
            "ml_feature_leakage",
            "Select only eligible materialized predictors without target dependencies.",
        )
    return [resolved[name] for name in command["features"]]


def _public(row):
    item = dict(row)
    artifact = item.pop("model_artifact", None)
    if artifact:
        item["artifact_manifest"] = artifact["manifest"]
    return item


def _experiment(conn, identity):
    row = conn.execute(
        "SELECT * FROM reip.ml_experiment WHERE id=%s", (identity,)
    ).fetchone()
    if not row:
        raise _problem(
            404, "ml_experiment_not_found", "No experiment has this identifier."
        )
    active_dataset(conn, row["feature_dataset_id"])
    return row


@router.post("", status_code=202)
def create(request: Request, body: Experiment):
    command = body.model_dump(mode="json")
    with _metadata(request) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(82450813)")
        entry = active_dataset(conn, body.feature_dataset_id)
        definitions = eligible_definitions(entry, command)
        if queue_size(conn) >= 5:
            raise _problem(409, "ml_queue_full", "The local ML queue is full.")
        snapshot = {
            **command,
            "dataset_version_id": str(entry["dataset_version_id"]),
            "property_type": entry["property_type"],
            "feature_manifest_sha256": entry["recipe_sha256"],
            "feature_versions": {item["id"]: item["version"] for item in definitions},
            "preprocessing": {
                "numeric": "median + StandardScaler",
                "categorical": "missing token + one-hot (20)",
                "fit": "all cluster rows"
                if body.algorithm == "kmeans"
                else "train only",
            },
        }
        row = conn.execute(
            "INSERT INTO reip.ml_experiment(id,feature_dataset_id,command) VALUES (%s,%s,%s) RETURNING *",
            (uuid4(), body.feature_dataset_id, Jsonb(snapshot)),
        ).fetchone()
    return _public(row)


@router.get("")
def history(request: Request, feature_dataset_id: UUID):
    with _metadata(request) as conn:
        active_dataset(conn, feature_dataset_id)
        return {
            "items": conn.execute(
                """
            SELECT id,command,status,progress,created_at,error_code,result->>'split_id' AS split_id,
                result->'metrics'->'test' AS test_metrics
            FROM reip.ml_experiment WHERE feature_dataset_id=%s ORDER BY created_at DESC,id DESC LIMIT 50
            """,
                (feature_dataset_id,),
            ).fetchall()
        }


@router.get("/{identity}")
def details(request: Request, identity: UUID):
    with _metadata(request) as conn:
        return _public(_experiment(conn, identity))


@router.post("/{identity}/stop")
def stop(request: Request, identity: UUID):
    with _metadata(request) as conn:
        _experiment(conn, identity)
        row = conn.execute(
            """
            UPDATE reip.ml_experiment SET stop_requested=CASE WHEN status IN ('queued','running') THEN true ELSE stop_requested END,
              finished_at=CASE WHEN status='queued' THEN now() ELSE finished_at END,
              status=CASE WHEN status='queued' THEN 'stopped' ELSE status END
            WHERE id=%s RETURNING *
            """,
            (identity,),
        ).fetchone()
    return _public(row)


class LimitReached(Exception):
    pass


def resource_check(available, rss=0, elapsed=0):
    if elapsed >= TIME_LIMIT:
        raise LimitReached("ml_time_limit")
    if available < RAM_RESERVE or rss > RSS_LIMIT:
        raise LimitReached("ml_memory_limit")


class MLWorker:
    def __init__(self, settings):
        self.settings = settings
        self.url = (
            settings.database_url.get_secret_value() if settings.database_url else None
        )
        self.halt = Event()
        self.thread = Thread(target=self._loop, name="reip-ml", daemon=True)

    def start(self):
        if self.url:
            self.thread.start()

    def close(self):
        self.halt.set()
        if self.thread.is_alive():
            self.thread.join(timeout=8)

    def _loop(self):
        pending_recovery = True
        while not self.halt.is_set():
            try:
                with db.connect(self.url) as lease:
                    if lease.execute(
                        "SELECT pg_try_advisory_lock(%s) AS held", (WORKER_LOCK,)
                    ).fetchone()["held"]:
                        if pending_recovery:
                            for table in WORKLOADS:
                                lease.execute(
                                    sql.SQL("""
                                    UPDATE reip.{}
                                    SET status=CASE WHEN stop_requested THEN 'stopped' ELSE 'failed' END,
                                      error_code=CASE WHEN stop_requested THEN NULL ELSE %s END,
                                      finished_at=now() WHERE status='running'
                                    """).format(sql.Identifier(table)),
                                    (
                                        "ml_worker_interrupted"
                                        if table == "ml_experiment"
                                        else "math_worker_interrupted",
                                    ),
                                )
                            pending_recovery = False
                        lease.commit()
                        candidate = lease.execute("""
                            SELECT id,workload FROM (
                                SELECT id,created_at,'ml_experiment' AS workload FROM reip.ml_experiment WHERE status='queued'
                                UNION ALL
                                SELECT id,created_at,'math_execution' AS workload FROM reip.math_execution WHERE status='queued'
                            ) jobs ORDER BY created_at,id LIMIT 1
                            """).fetchone()
                        lease.commit()
                        if candidate:
                            if candidate["workload"] == "math_execution":
                                from .math_registry import execute_worker

                                execute_worker(self, candidate["id"])
                            else:
                                self._execute(candidate["id"])
                        else:
                            self.halt.wait(1)
                    else:
                        self.halt.wait(1)
            except psycopg.Error:
                pending_recovery = True
                self.halt.wait(1)
            except StorageError:
                self.halt.wait(1)
            self.halt.wait(0.25)

    def _cancelled(self, identity, table="ml_experiment"):
        if self.halt.is_set():
            return True
        with db.connect(self.url) as conn:
            row = conn.execute(
                sql.SQL("SELECT stop_requested FROM reip.{} WHERE id=%s").format(
                    sql.Identifier(table)
                ),
                (identity,),
            ).fetchone()
        return not row or row["stop_requested"]

    def _process(self, identity, payload, table="ml_experiment"):
        started, peak = monotonic(), 0
        usage = {
            "seconds": 0.0,
            "peak_rss_bytes": 0,
            "rss_scope": "worker process tree",
            "threads": THREADS,
            "available_at_start_bytes": psutil.virtual_memory().available,
            "rss_limit_bytes": RSS_LIMIT,
            "timeout_seconds": TIME_LIMIT,
        }
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("REIP_", "PG", "PYTHONPATH", "PYTHONSTARTUP"))
        }
        env.update(
            {
                key: str(THREADS)
                for key in (
                    "OMP_NUM_THREADS",
                    "OPENBLAS_NUM_THREADS",
                    "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS",
                )
            }
        )
        try:
            if usage["available_at_start_bytes"] < START_RAM:
                raise LimitReached("ml_memory_reserve")
            with TemporaryFile() as source, TemporaryFile() as output:
                source.write(canonical(payload))
                source.seek(0)
                with subprocess.Popen(
                    [sys.executable, "-m", WORKLOADS[table]],
                    cwd=PROJECT_ROOT,
                    env=env,
                    stdin=source,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ) as child:
                    process = psutil.Process(child.pid)
                    descendants = {}
                    try:
                        while child.poll() is None:
                            if self._cancelled(identity, table):
                                raise LimitReached("ml_stop_requested")
                            try:
                                descendants.update(
                                    (worker.pid, worker)
                                    for worker in process.children(recursive=True)
                                )
                            except psutil.NoSuchProcess:
                                break
                            rss = 0
                            for worker in (process, *descendants.values()):
                                try:
                                    sample = worker.memory_info()
                                    rss += max(
                                        sample.rss, getattr(sample, "peak_wset", 0)
                                    )
                                except psutil.NoSuchProcess:
                                    continue
                            peak = max(peak, rss)
                            resource_check(
                                psutil.virtual_memory().available,
                                peak,
                                monotonic() - started,
                            )
                            self.halt.wait(0.15)
                    finally:
                        if child.poll() is None:
                            try:
                                descendants.update(
                                    (worker.pid, worker)
                                    for worker in process.children(recursive=True)
                                )
                            except psutil.NoSuchProcess:
                                pass
                            for worker in reversed(list(descendants.values())):
                                try:
                                    worker.kill()
                                except psutil.NoSuchProcess:
                                    continue
                            child.kill()
                            psutil.wait_procs(list(descendants.values()), timeout=3)
                        child.wait()
                    if child.returncode:
                        raise LimitReached("ml_compute_failed")
                output.seek(0)
                content = output.read(MAX_OUTPUT + 1)
                if len(content) > MAX_OUTPUT:
                    raise LimitReached("ml_artifact_limit")
                return json.loads(content), usage
        except LimitReached as error:
            return {"error": str(error)}, usage
        except (OSError, ValueError, psycopg.Error, psutil.Error):
            return {"error": "ml_compute_failed"}, usage
        finally:
            usage.update(seconds=round(monotonic() - started, 3), peak_rss_bytes=peak)

    def _execute(self, identity):
        with ArtifactStore(self.settings.data_dir).inference_slot():
            with db.connect(self.url) as conn:
                row = conn.execute(
                    """
                    UPDATE reip.ml_experiment SET status='running',progress=10,started_at=now()
                    WHERE id=%s AND status='queued' RETURNING *
                    """,
                    (identity,),
                ).fetchone()
            if not row:
                return
            result = artifact = usage = error = None
            try:
                with db.connect(self.url) as conn:
                    entry = active_dataset(conn, row["feature_dataset_id"])
                    command = row["command"]
                    definitions = eligible_definitions(entry, command)
                    if entry["recipe_sha256"] != command["feature_manifest_sha256"]:
                        raise LimitReached("ml_manifest_changed")
                    rows = read_matrix(self.settings.data_dir, entry)
                    conn.execute(
                        "UPDATE reip.ml_experiment SET progress=30 WHERE id=%s",
                        (identity,),
                    )
                output, usage = self._process(
                    identity,
                    {"rows": rows, "definitions": definitions, "command": command},
                )
                error = output.get("error")
                if not error:
                    result = output["result"]
                    state = output["state"]
                    artifact = {
                        "state": state,
                        "manifest": {
                            "version": state["format"],
                            "sha256": digest(state),
                            "libraries": output["libraries"],
                            "feature_dataset_sha256": command[
                                "feature_manifest_sha256"
                            ],
                            "command_sha256": digest(command),
                            "result_sha256": digest(result),
                        },
                    }
            except LimitReached as failure:
                error = str(failure)
            except (HTTPException, StorageError, psycopg.Error, ValueError):
                error = "ml_source_unavailable"
            self._finish(row, result, artifact, usage, error)

    def _finish(self, row, result, artifact, usage, error):
        with db.connect(self.url) as conn:
            if artifact:
                try:
                    active_dataset(conn, row["feature_dataset_id"])
                except HTTPException:
                    error = "ml_source_unavailable"
            conn.execute(
                """
                UPDATE reip.ml_experiment SET
                  status=CASE WHEN stop_requested OR %s THEN 'stopped' WHEN %s::text IS NOT NULL THEN 'failed' ELSE 'completed' END,
                  progress=100,finished_at=now(),resource_usage=%s,
                  result=CASE WHEN stop_requested THEN NULL ELSE %s::jsonb END,
                  model_artifact=CASE WHEN stop_requested THEN NULL ELSE %s::jsonb END,
                  error_code=CASE WHEN stop_requested OR %s THEN NULL ELSE %s END WHERE id=%s AND status='running'
                """,
                (
                    error == "ml_stop_requested",
                    error,
                    Jsonb(usage) if usage else None,
                    Jsonb(result) if not error else None,
                    Jsonb(artifact) if not error else None,
                    error == "ml_stop_requested",
                    error,
                    row["id"],
                ),
            )
