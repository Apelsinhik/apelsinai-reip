"""Governed definitions, scenarios, execution requests and result access."""

import csv
import io
import json
from dataclasses import asdict
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID, uuid4

import polars as pl
from fastapi import APIRouter, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from . import db
from .feature_data import Id, active_dataset, read_matrix
from .feature_sources import MAX_ROWS, canonical, digest
from .math_compute import (
    ENGINE,
    MAX_WORK,
    calculate,
    compiled,
    empty_scenario,
    grid,
    reference,
    summary,
)
from .math_models import (
    OVERRIDES,
    Contract,
    Model,
    Name,
    Number,
    Scenario,
    Text,
    formula_reason,
    input_spec,
    prepare_programs,
    validate_scenario,
)
from .math_units import unit
from .ml_registry import LimitReached, eligible_definitions, queue_size
from .research import _metadata, _problem
from .storage import ArtifactStore, StorageError

router = APIRouter(prefix="/api/v1/research/math", tags=["Mathematical Model Builder"])
MAX_DEFINITIONS = 500
META_LOCK = 82450825
QUEUE_LOCK = 82450813


class Revision(Contract):
    definition: Model
    draft: bool = False


class Transition(Contract):
    status: Literal["validated", "reviewed", "archived"]
    author: Name
    note: Text


class ScenarioRevision(Contract):
    definition_id: UUID
    scenario: Scenario


class Sweep(Contract):
    field: Literal[
        "parameters", "coefficients", "weights", "thresholds", "inputs", "normalised"
    ]
    key: Id
    minimum: Number
    maximum: Number
    step: Number = Field(gt=0)


class Execution(Contract):
    definition_id: UUID
    scenario_id: UUID | None = None
    alternative_id: UUID | None = None
    source_rows: list[Annotated[int, Field(ge=1, le=2**63 - 1)]] = Field(
        default_factory=list, max_length=MAX_ROWS
    )
    sweeps: list[Sweep] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def unique(self):
        if len(self.source_rows) != len(set(self.source_rows)) or len(
            self.sweeps
        ) != len({(item.field, item.key) for item in self.sweeps}):
            raise ValueError("Choose each row or sensitivity factor once.")
        if self.alternative_id and (
            self.sweeps or self.alternative_id == self.scenario_id
        ):
            raise ValueError("Choose distinct scenarios or a sensitivity analysis.")
        return self


def _invalid(error):
    return _problem(
        422,
        "math_" + formula_reason(error),
        "Check formula units, model inputs, scenario bounds and data coverage.",
    )


def definition_record(conn, identity):
    row = conn.execute(
        """
        SELECT d.*,e.status,e.author AS status_author,e.note AS status_note
        FROM reip.math_definition d LEFT JOIN LATERAL (
            SELECT status,author,note FROM reip.math_event WHERE definition_id=d.id ORDER BY created_at DESC,id DESC LIMIT 1
        ) e ON true WHERE d.id=%s
        """,
        (identity,),
    ).fetchone()
    if not row:
        raise _problem(
            404,
            "math_definition_not_found",
            "No mathematical definition has this identifier.",
        )
    if digest(row["definition"]) != row["definition_sha256"]:
        raise _problem(
            409, "math_definition_integrity", "Model definition checksum differs."
        )
    return row


def _event(conn, identity, status, author, note=None):
    conn.execute(
        "INSERT INTO reip.math_event(id,definition_id,status,author,note) VALUES (%s,%s,%s,%s,%s)",
        (uuid4(), identity, status, author, note),
    )


def _chain(conn, model, entry, root_id, model_id):
    nodes = {}
    aliases = {}

    def visit(identity, parents):
        if identity in parents or len(parents) > 7:
            raise ValueError("cyclic_or_deep_dependency")
        if identity in nodes:
            return nodes[identity]
        if len(nodes) >= 7:
            raise ValueError("dependency_limit")
        row = definition_record(conn, UUID(identity))
        if row["model_id"] == model_id:
            raise ValueError("cyclic_model_family")
        if (
            row["feature_dataset_id"] != entry["id"]
            or row["definition"]["feature_manifest_sha256"] != entry["recipe_sha256"]
        ):
            raise ValueError("dependency_dataset_mismatch")
        if row["status"] in {"draft", "archived"}:
            raise ValueError("dependency_ineligible")
        saved = row["definition"]
        item = saved["node"]
        for child in item["definition"]["dependencies"].values():
            visit(child, parents | {identity})
        nodes[identity] = item
        return item

    for alias, identity in model["dependencies"].items():
        node = visit(identity, {root_id})
        if node["definition"]["result_type"] == "rank":
            raise ValueError("rank_dependency_requires_fixed_cohort")
        aliases[alias] = node["definition"]
    return list(nodes.values()), aliases


def _basis_rows(conn, entry, model, rows):
    if model["purpose"] != "predictive":
        if model["training_experiment_id"]:
            raise ValueError("training_reference_requires_predictive_model")
        return rows, {
            "kind": "feature_dataset",
            "id": str(entry["id"]),
            "sha256": entry["recipe_sha256"],
        }
    if not model["training_experiment_id"]:
        if any(
            factor["enabled"] and factor["method"] in {"min_max", "z_score"}
            for factor in model["factors"].values()
        ):
            raise ValueError("training_reference_required")
        return [], {"kind": "explicit_scales"}
    from .ml_compute import split_rows

    experiment = conn.execute(
        "SELECT * FROM reip.ml_experiment WHERE id=%s AND feature_dataset_id=%s AND status='completed'",
        (UUID(model["training_experiment_id"]), entry["id"]),
    ).fetchone()
    if not experiment or "split_id" not in experiment["result"]:
        raise ValueError("training_reference_required")
    command = experiment["command"]
    artifact = experiment["model_artifact"]["manifest"]
    result = experiment["result"]
    if (
        command["feature_manifest_sha256"] != entry["recipe_sha256"]
        or digest(command) != artifact["command_sha256"]
        or digest(result) != artifact["result_sha256"]
    ):
        raise ValueError("training_reference_integrity")
    eligible = [
        row
        for row in rows
        if row["__quality"] == "accepted" and row["__offer"] is not None
    ]
    parts = split_rows(eligible, command["split"], command["seed"])
    members = [[eligible[i]["source_row"] for i in part] for part in parts]
    if digest(members) != result["split_id"]:
        raise ValueError("training_split_changed")
    return [eligible[i] for i in parts[0]], {
        "kind": "train",
        "id": str(experiment["id"]),
        "sha256": result["split_id"],
        "rows": len(parts[0]),
    }


def _prepare(request, conn, model: Model, identity, model_id):
    entry = active_dataset(conn, model.feature_dataset_id)
    document = model.model_dump(mode="json")
    if entry["property_type"] != model.property_type:
        raise ValueError("property_type_mismatch")
    manifest = entry["manifest"]
    nodes, dependencies = _chain(conn, document, entry, str(identity), model_id)
    types, units = input_spec(document, manifest["definitions"], dependencies)
    program, conditions = prepare_programs(document, types, units)
    used = set(program.dependencies if program else ())
    for condition in conditions.values():
        used.update(condition.dependencies)
    used.update(
        factor["input"] for factor in document["factors"].values() if factor["enabled"]
    )
    currency_tags = {
        key.removeprefix("money:")
        for name in [
            document["output_unit"],
            *(units[key] for key in used if key in units),
        ]
        for key, _ in unit(name, document["currency"]).dimensions
        if key.startswith("money:")
    }
    if currency_tags and currency_tags != {document["currency"]}:
        raise ValueError("currency_mismatch")
    if any(
        factor["enabled"]
        and factor["method"] in {"min_max", "z_score"}
        and factor["input"] not in document["features"]
        for factor in document["factors"].values()
    ):
        raise ValueError("normalization_reference_requires_feature")
    predictor = document["purpose"] == "predictive"
    if predictor:
        if any(node["definition"]["purpose"] != "predictive" for node in nodes):
            raise ValueError("predictive_dependency_required")
        eligible_definitions(entry, {"features": document["features"]})
        if not document["features"] and not nodes:
            raise ValueError("predictive_feature_required")
    rows = read_matrix(request.app.state.settings.data_dir, entry)
    if not rows:
        raise ValueError("empty_feature_dataset")
    baseline, cohort = _basis_rows(conn, entry, document, rows)
    node = {
        "id": str(identity),
        "definition": document,
        "types": types,
        "units": units,
        "basis": reference(document, baseline, cohort),
        "requires_currency": bool(currency_tags),
    }
    stored = {
        "engine": ENGINE,
        "node": node,
        "feature_manifest_sha256": entry["recipe_sha256"],
        "feature_versions": {
            name: manifest["versions"][name] for name in document["features"]
        },
        "dependency_versions": {
            item["id"]: definition_record(conn, UUID(item["id"]))["definition_sha256"]
            for item in nodes
        },
        "source_version": manifest["source_version"],
        "source_sha256": manifest["source_sha256"],
        "source_class": manifest["source_class"],
        "permissions_at_definition": {
            "analytics": True,
            "export": entry["export_allowed"],
        },
        "spatial_runs": manifest["spatial_runs"],
        "review_ids": manifest["review_ids"],
        "training_basis": cohort,
    }
    return stored, [*nodes, node], rows


@router.post("/definitions/preview")
def preview(request: Request, body: Model):
    started = perf_counter()
    try:
        with _metadata(request) as conn:
            stored, nodes, rows = _prepare(request, conn, body, uuid4(), None)
            result = calculate(rows[:12], nodes, compiled(nodes), empty_scenario())
    except ValueError as error:
        raise _invalid(error) from None
    return {
        "items": result,
        "quality": summary(result),
        "lineage": stored,
        "validation_ms": round((perf_counter() - started) * 1000, 2),
    }


def _save(request, body, family=None):
    try:
        with _metadata(request) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (META_LOCK,))
            if (
                conn.execute(
                    "SELECT count(*) AS count FROM reip.math_definition"
                ).fetchone()["count"]
                >= MAX_DEFINITIONS
            ):
                raise _problem(
                    409, "math_registry_capacity", "The local model registry is full."
                )
            version = 1
            if family:
                version = conn.execute(
                    "SELECT max(version) AS version FROM reip.math_definition WHERE model_id=%s",
                    (family,),
                ).fetchone()["version"]
                if version is None:
                    raise _problem(
                        404,
                        "math_definition_not_found",
                        "No model has this identifier.",
                    )
                version += 1
            else:
                family = uuid4()
            identity = uuid4()
            stored, _, _ = _prepare(request, conn, body.definition, identity, family)
            conn.execute(
                """INSERT INTO reip.math_definition(id,model_id,version,feature_dataset_id,definition,definition_sha256)
                            VALUES (%s,%s,%s,%s,%s,%s)""",
                (
                    identity,
                    family,
                    version,
                    body.definition.feature_dataset_id,
                    Jsonb(stored),
                    digest(stored),
                ),
            )
            _event(
                conn,
                identity,
                "draft" if body.draft else "validated",
                body.definition.author,
            )
            return definition_record(conn, identity)
    except ValueError as error:
        raise _invalid(error) from None


@router.post("/definitions", status_code=201)
def save(request: Request, body: Revision):
    return _save(request, body)


@router.post("/definitions/{family}/versions", status_code=201)
def save_version(request: Request, family: UUID, body: Revision):
    return _save(request, body, family)


@router.get("/definitions")
def definitions(request: Request):
    with _metadata(request) as conn:
        candidates = conn.execute(
            "SELECT id,feature_dataset_id FROM reip.math_definition ORDER BY created_at DESC,id LIMIT 150"
        ).fetchall()
        permitted = {}
        result = []
        for row in candidates:
            feature_id = row["feature_dataset_id"]
            if feature_id not in permitted:
                try:
                    active_dataset(conn, feature_id)
                except HTTPException:
                    permitted[feature_id] = False
                else:
                    permitted[feature_id] = True
            if permitted[feature_id]:
                item = definition_record(conn, row["id"])
                model = item.pop("definition")["node"]["definition"]
                result.append(
                    {
                        **item,
                        **{
                            key: model[key]
                            for key in (
                                "name",
                                "description",
                                "model_type",
                                "purpose",
                                "property_type",
                            )
                        },
                    }
                )
        return {"items": result}


@router.get("/definitions/{identity}")
def details(request: Request, identity: UUID):
    with _metadata(request) as conn:
        row = definition_record(conn, identity)
        active_dataset(conn, row["feature_dataset_id"])
        events = conn.execute(
            "SELECT status,author,note,created_at FROM reip.math_event WHERE definition_id=%s ORDER BY created_at,id",
            (identity,),
        ).fetchall()
        return {**row, "events": events}


@router.post("/definitions/{identity}/status")
def transition(request: Request, identity: UUID, body: Transition):
    transitions = {
        "draft": {"validated", "archived"},
        "validated": {"archived"},
        "calculated": {"reviewed", "archived"},
        "reviewed": {"archived"},
        "archived": set(),
    }
    with _metadata(request) as conn:
        conn.execute(
            "SELECT 1 FROM reip.math_definition WHERE id=%s FOR UPDATE", (identity,)
        )
        row = definition_record(conn, identity)
        active_dataset(conn, row["feature_dataset_id"])
        if body.status not in transitions[row["status"]]:
            raise _problem(
                409,
                "math_status_transition",
                "The requested status transition is unavailable.",
            )
        _event(conn, identity, body.status, body.author, body.note)
        return definition_record(conn, identity)


def scenario_record(conn, identity, definition_id):
    row = conn.execute(
        "SELECT * FROM reip.math_scenario WHERE id=%s AND definition_id=%s",
        (identity, definition_id),
    ).fetchone()
    if not row:
        raise _problem(
            404, "math_scenario_not_found", "Select a scenario of this model version."
        )
    return row


def _save_scenario(request, body, family=None):
    try:
        with _metadata(request) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (META_LOCK,))
            row = definition_record(conn, body.definition_id)
            active_dataset(conn, row["feature_dataset_id"])
            if row["status"] in {"draft", "archived"}:
                raise _problem(
                    409,
                    "math_definition_ineligible",
                    "Validate an active model version first.",
                )
            node = row["definition"]["node"]
            changes = body.scenario.model_dump(mode="json")
            validate_scenario(node["definition"], node["types"], changes)
            if node["definition"]["purpose"] == "predictive" and any(
                changes[field] for field in OVERRIDES
            ):
                raise ValueError("predictive_scenario_changes")
            version = 1
            if family:
                previous = conn.execute(
                    """SELECT version FROM reip.math_scenario WHERE scenario_id=%s AND definition_id=%s
                                       ORDER BY version DESC LIMIT 1""",
                    (family, body.definition_id),
                ).fetchone()
                if not previous:
                    raise _problem(
                        404,
                        "math_scenario_not_found",
                        "Select a scenario of this model version.",
                    )
                version = previous["version"] + 1
            else:
                family = uuid4()
            return conn.execute(
                """INSERT INTO reip.math_scenario(id,scenario_id,version,definition_id,command)
                                   VALUES (%s,%s,%s,%s,%s) RETURNING *""",
                (uuid4(), family, version, body.definition_id, Jsonb(changes)),
            ).fetchone()
    except ValueError as error:
        raise _invalid(error) from None


@router.post("/scenarios", status_code=201)
def save_scenario(request: Request, body: ScenarioRevision):
    return _save_scenario(request, body)


@router.post("/scenarios/{family}/versions", status_code=201)
def save_scenario_version(request: Request, body: ScenarioRevision, family: UUID):
    return _save_scenario(request, body, family)


@router.get("/scenarios")
def scenarios(request: Request, definition_id: UUID):
    with _metadata(request) as conn:
        model = definition_record(conn, definition_id)
        active_dataset(conn, model["feature_dataset_id"])
        items = conn.execute(
            """SELECT s.*,COALESCE((SELECT jsonb_agg(jsonb_build_object('id',j.id,'status',j.status,
                   'calculated_at',j.finished_at) ORDER BY j.created_at DESC)
                   FROM (SELECT id,status,finished_at,created_at FROM reip.math_execution e
                         WHERE e.scenario_id=s.id ORDER BY e.created_at DESC LIMIT 15) j),'[]'::jsonb) AS executions
                   FROM reip.math_scenario s WHERE definition_id=%s ORDER BY created_at DESC LIMIT 120""",
            (definition_id,),
        ).fetchall()
    return {"items": items}


def _intention(conn, body: Execution):
    row = definition_record(conn, body.definition_id)
    if row["status"] in {"draft", "archived"}:
        raise _problem(
            409, "math_definition_ineligible", "Validate an active model version first."
        )
    entry = active_dataset(conn, row["feature_dataset_id"])
    stored = row["definition"]
    node = stored["node"]
    model = node["definition"]
    if stored["feature_manifest_sha256"] != entry["recipe_sha256"]:
        raise ValueError("feature_manifest_changed")
    nodes, _ = _chain(conn, model, entry, str(row["id"]), row["model_id"])
    if {
        item["id"]: definition_record(conn, UUID(item["id"]))["definition_sha256"]
        for item in nodes
    } != stored["dependency_versions"]:
        raise ValueError("dependency_version_changed")
    scenario = (
        scenario_record(conn, body.scenario_id, row["id"])["command"]
        if body.scenario_id
        else empty_scenario()
    )
    alternative = (
        scenario_record(conn, body.alternative_id, row["id"])["command"]
        if body.alternative_id
        else None
    )
    for option in (scenario, alternative):
        if option:
            validate_scenario(model, node["types"], option)
    if body.sweeps:
        if model["purpose"] == "predictive" or model["result_type"] == "category":
            raise ValueError("sensitivity_model_ineligible")
        points = 0
        for sweep in body.sweeps:
            spec = sweep.model_dump()
            steps = grid(spec)
            points += len(steps)
            for value in (steps[0], steps[-1]):
                validate_scenario(
                    model,
                    node["types"],
                    {
                        **scenario,
                        "kind": "user",
                        sweep.field: {**scenario[sweep.field], sweep.key: value},
                    },
                )
        if (len(body.source_rows) or int(entry["quality"]["rows"])) * points * (
            len(nodes) + 1
        ) > MAX_WORK:
            raise ValueError("sensitivity_budget")
    command = {
        **body.model_dump(mode="json"),
        "source_rows": sorted(body.source_rows),
        "definition_sha256": row["definition_sha256"],
        "definition_version": row["version"],
        "model_id": str(row["model_id"]),
        "engine": ENGINE,
        "feature_dataset_sha256": entry["recipe_sha256"],
        "source_version": stored["source_version"],
        "scenario_sha256": digest(scenario),
        "alternative_sha256": digest(alternative) if alternative else None,
    }
    return command, entry, [*nodes, node], scenario, alternative


@router.post("/executions", status_code=202)
def launch(request: Request, body: Execution):
    try:
        with _metadata(request) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (QUEUE_LOCK,))
            command, entry, _, _, _ = _intention(conn, body)
            key = digest(command)
            previous = conn.execute(
                """SELECT id,status,progress FROM reip.math_execution WHERE request_sha256=%s
                                  AND status IN ('queued','running','completed')""",
                (key,),
            ).fetchone()
            if previous:
                return {**previous, "reused": True}
            if queue_size(conn) >= 5:
                raise _problem(
                    409, "math_queue_full", "The shared local experiment queue is full."
                )
            row = conn.execute(
                """INSERT INTO reip.math_execution(id,definition_id,scenario_id,feature_dataset_id,command,request_sha256)
                              VALUES (%s,%s,%s,%s,%s,%s) RETURNING id,status,progress""",
                (
                    uuid4(),
                    body.definition_id,
                    body.scenario_id,
                    entry["id"],
                    Jsonb(command),
                    key,
                ),
            ).fetchone()
            return {**row, "reused": False}
    except ValueError as error:
        raise _invalid(error) from None


@router.get("/executions")
def executions(request: Request, definition_id: UUID):
    with _metadata(request) as conn:
        model = definition_record(conn, definition_id)
        active_dataset(conn, model["feature_dataset_id"])
        result = conn.execute(
            """SELECT id,status,progress,scenario_id,command,created_at,finished_at,error_code
                            FROM reip.math_execution WHERE definition_id=%s ORDER BY created_at DESC LIMIT 70""",
            (definition_id,),
        ).fetchall()
    return {"items": result}


def _execution(conn, identity):
    row = conn.execute(
        "SELECT * FROM reip.math_execution WHERE id=%s", (identity,)
    ).fetchone()
    if not row:
        raise _problem(
            404,
            "math_execution_not_found",
            "No mathematical execution has this identifier.",
        )
    entry = active_dataset(conn, row["feature_dataset_id"])
    if (
        digest(row["command"]) != row["request_sha256"]
        or row["command"]["feature_dataset_sha256"] != entry["recipe_sha256"]
    ):
        raise _problem(
            409, "math_execution_integrity", "The execution request checksum differs."
        )
    return row, entry


@router.get("/executions/{identity}")
def execution(request: Request, identity: UUID):
    with _metadata(request) as conn:
        row, entry = _execution(conn, identity)
        return {**row, "export_allowed": entry["export_allowed"]}


@router.post("/executions/{identity}/stop")
def stop(request: Request, identity: UUID):
    with _metadata(request) as conn:
        _execution(conn, identity)
        return conn.execute(
            """
            UPDATE reip.math_execution SET stop_requested=CASE WHEN status IN ('queued','running') THEN true ELSE stop_requested END,
              finished_at=CASE WHEN status='queued' THEN now() ELSE finished_at END,
              status=CASE WHEN status='queued' THEN 'stopped' ELSE status END
            WHERE id=%s RETURNING id,status,progress,stop_requested
            """,
            (identity,),
        ).fetchone()


def result_rows(data, row, limit=MAX_ROWS, offset=0):
    if (
        not row["artifact"]
        or digest(row["result"]["report"]) != row["result"]["manifest"]["report_sha256"]
    ):
        raise StorageError("Math result manifest integrity differs")
    material = read_matrix(data, row, limit, offset)
    return [json.loads(item["payload_json"]) for item in material]


def _spreadsheet(value):
    if isinstance(value, str) and value.lstrip().startswith(
        ("=", "+", "-", "@", "\t", "\r", "\n")
    ):
        return "'" + value
    return value


@router.get("/executions/{identity}/rows")
def rows(
    request: Request,
    identity: UUID,
    offset: Annotated[int, Query(ge=0, le=MAX_ROWS)] = 0,
    export: Literal["json", "csv"] | None = None,
):
    with _metadata(request) as conn:
        row, entry = _execution(conn, identity)
        if export and not entry["export_allowed"]:
            raise _problem(
                403,
                "math_export_not_permitted",
                "The source permission does not allow export.",
            )
        if row["status"] != "completed":
            raise _problem(
                409,
                "math_execution_incomplete",
                "The mathematical result is not available.",
            )
        try:
            material = result_rows(
                request.app.state.settings.data_dir,
                row,
                MAX_ROWS if export else 60,
                0 if export else offset,
            )
        except StorageError:
            raise _problem(
                409, "math_result_integrity", "Result checksum differs."
            ) from None
    if export == "csv":
        stream = io.StringIO(newline="")
        fields = (
            "source_row",
            "value",
            "score",
            "baseline",
            "absolute",
            "relative_pct",
            "coverage",
            "contributions",
            "issues",
        )
        result = csv.writer(stream)
        result.writerow(fields)
        for item in material:
            values = [item.get(key) for key in fields]
            result.writerow(
                [
                    _spreadsheet(
                        json.dumps(value, ensure_ascii=False)
                        if isinstance(value, list)
                        else value
                    )
                    for value in values
                ]
            )
        return Response(
            stream.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="reip-math-{identity}.csv"'
            },
        )
    return {"offset": 0 if export else offset, "items": material}


def _finish(worker, identity, usage, error, output=None, writer=None):
    with db.connect(worker.url) as conn:
        row = conn.execute(
            "SELECT * FROM reip.math_execution WHERE id=%s AND status='running' FOR UPDATE",
            (identity,),
        ).fetchone()
        if not row:
            return
        artifact = result = None
        status = "failed"
        if row["stop_requested"] or error == "math_stop_requested":
            status, error = "stopped", None
        elif not error:
            try:
                active_dataset(conn, row["feature_dataset_id"])
                conn.execute(
                    "SELECT 1 FROM reip.math_definition WHERE id=%s FOR UPDATE",
                    (row["definition_id"],),
                )
                definition = definition_record(conn, row["definition_id"])
                if definition["status"] in {"draft", "archived"}:
                    raise LimitReached("math_definition_ineligible")
                if output["engine"] != ENGINE:
                    raise LimitReached("math_engine_changed")
                material = output["rows"]
                payload = pl.DataFrame(
                    [
                        {
                            "source_row": item["source_row"],
                            "value_number": float(item["value"])
                            if type(item["value"]) in (float, int)
                            else None,
                            "value_category": item["value"]
                            if type(item["value"]) is str
                            else None,
                            "payload_json": canonical(item).decode(),
                        }
                        for item in material
                    ],
                    schema={
                        "source_row": pl.Int64,
                        "value_number": pl.Float64,
                        "value_category": pl.String,
                        "payload_json": pl.String,
                    },
                )
                artifact = asdict(writer.write_frame(payload))
                manifest = {
                    "engine": ENGINE,
                    "request_sha256": row["request_sha256"],
                    "definition_sha256": row["command"]["definition_sha256"],
                    "feature_dataset_sha256": row["command"]["feature_dataset_sha256"],
                    "rows_sha256": digest(material),
                    "report_sha256": digest(output["report"]),
                    "artifact_sha256": artifact["sha256"],
                }
                result = {"report": output["report"], "manifest": manifest}
                writer.promote()
                status = "completed"
                if definition["status"] == "validated":
                    _event(
                        conn, row["definition_id"], "calculated", "REIP local worker"
                    )
            except LimitReached as failure:
                error = str(failure)
            except HTTPException:
                error = "math_source_unavailable"
            except (OSError, ValueError, StorageError, pl.exceptions.PolarsError):
                error = "math_artifact_failed"
        conn.execute(
            """UPDATE reip.math_execution SET status=%s, progress=100,finished_at=now(),
                        result=%s,artifact=%s,resource_usage=%s,error_code=%s WHERE id=%s""",
            (
                status,
                Jsonb(result) if status == "completed" else None,
                Jsonb(artifact) if status == "completed" else None,
                Jsonb(usage) if usage else None,
                error,
                identity,
            ),
        )


def execute_worker(worker, identity):
    started = perf_counter()
    with ArtifactStore(worker.settings.data_dir).writer(identity) as writer:
        with db.connect(worker.url) as conn:
            row = conn.execute(
                """UPDATE reip.math_execution SET status='running',progress=10,started_at=now()
                            WHERE id=%s AND status='queued' RETURNING *""",
                (identity,),
            ).fetchone()
        if not row:
            return
        try:
            body = Execution.model_validate(
                {name: row["command"][name] for name in Execution.model_fields}
            )
            with db.connect(worker.url) as conn:
                command, entry, nodes, scenario, alternative = _intention(conn, body)
                if digest(command) != row["request_sha256"]:
                    raise LimitReached("math_manifest_changed")
                data = read_matrix(worker.settings.data_dir, entry)
                conn.execute(
                    "UPDATE reip.math_execution SET progress=30 WHERE id=%s",
                    (identity,),
                )
            output, usage = worker._process(
                identity,
                {
                    "rows": data,
                    "nodes": nodes,
                    "command": command,
                    "scenario": scenario,
                    "alternative": alternative,
                },
                "math_execution",
            )
            error = output.get("error")
            if error and error.startswith("ml_"):
                error = "math_" + error[3:]
            usage["child_cpu_seconds"] = output.get("cpu_seconds")
            usage["input_and_compute_seconds"] = round(perf_counter() - started, 3)
        except LimitReached as failure:
            output, usage, error = None, None, str(failure)
        except (HTTPException, StorageError, ValueError):
            output, usage, error = None, None, "math_source_unavailable"
        _finish(worker, identity, usage, error, output, writer)
