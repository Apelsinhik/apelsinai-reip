"""Local feature definitions and immutable audited Parquet datasets."""

import math
from collections import Counter
from dataclasses import asdict
from datetime import date
from statistics import StatisticsError, correlation, mean, median
from typing import Annotated, Literal
from uuid import UUID, uuid4

import polars as pl
from fastapi import APIRouter, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .feature_catalogue import BUILTINS, Definition, calculated, valid_date
from .feature_formula import (
    FormulaError,
    compile_expression,
    dependency_order,
    evaluate,
)
from .feature_sources import (
    MAX_ROWS,
    admit,
    ai_signals,
    digest,
    finite,
    groups,
    observations,
    spatial_runs,
    spatial_values,
    structured,
)
from .gis_spatial import _layers
from .property_model import KnownType
from .research import _metadata, _problem
from .storage import (
    ArtifactStore,
    StorageError,
    _duckdb,
    _fingerprint,
    _part_name,
    _validate_ancestors,
)

router = APIRouter(prefix="/api/v1/research/features", tags=["Feature Studio"])
Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,46}$")]


class FormulaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    feature_id: str = Field(pattern=r"^f_[a-z][a-z0-9_]{1,45}$")
    name: str = Field(min_length=3, max_length=100)
    expression: str = Field(min_length=1, max_length=512)
    unit: str | None = Field(default=None, max_length=32)
    property_type: KnownType


class DatasetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    dataset_version_id: UUID
    property_type: KnownType
    feature_ids: list[Id] = Field(min_length=1, max_length=24)
    versions: dict[Id, int] = Field(default_factory=dict, max_length=24)
    spatial_run_ids: list[UUID] = Field(default_factory=list, max_length=500)
    spatial_policy: Literal["as_of", "descriptive_preview"] = "as_of"
    ai_policy: Literal["structured", "verified", "reviewed", "experimental"] = (
        "structured"
    )
    ai_run_ids: list[UUID] = Field(default_factory=list, max_length=64)
    region: str | None = Field(default=None, max_length=120)
    from_date: date | None = None
    to_date: date | None = None
    min_area: float | None = Field(default=None, gt=0, le=10**9)
    max_area: float | None = Field(default=None, gt=0, le=10**9)
    anomaly: Literal["exclude", "retain_flagged"] = "exclude"

    @model_validator(mode="after")
    def coherent(self):
        if len(set(self.feature_ids)) != len(self.feature_ids) or len(
            set(self.spatial_run_ids)
        ) != len(self.spatial_run_ids):
            raise ValueError("Select unique features and spatial runs.")
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError("Invalid date interval.")
        if self.min_area and self.max_area and self.min_area > self.max_area:
            raise ValueError("Invalid area interval.")
        if len(set(self.ai_run_ids)) != len(self.ai_run_ids):
            raise ValueError("Select unique AI runs.")
        if self.ai_policy != "structured" and not self.ai_run_ids:
            raise ValueError("Select an AI run for the specified policy.")
        return self


def formula_rows(conn):
    return conn.execute(
        "SELECT feature_id,version,definition FROM reip.feature_formula ORDER BY version,feature_id"
    ).fetchall()


def resolve(rows, names, pins, property_type):
    current = {row["feature_id"]: row for row in rows}
    history = {(row["feature_id"], row["version"]): row for row in rows}
    definitions = {}
    programs = {}
    stack = set()

    def visit(name, revision=None):
        if name in stack:
            raise FormulaError("cyclic_dependency")
        if name in definitions:
            if revision is not None and definitions[name]["version"] != revision:
                raise FormulaError("version_conflict")
            return
        if name in BUILTINS:
            spec = BUILTINS[name].payload()
            if revision is not None and revision != spec["version"]:
                raise FormulaError("unknown_feature_version")
        else:
            row = (
                history.get((name, revision))
                if revision is not None
                else current.get(name)
            )
            if not row:
                raise FormulaError("unknown_feature_version")
            spec = row["definition"]
        if property_type not in spec["property_types"]:
            raise FormulaError("feature_property_type")
        stack.add(name)
        deps = spec["dependencies"]
        for key in deps:
            visit(key, spec.get("pins", {}).get(key))
        stack.remove(name)
        definitions[name] = spec
        if "expression" in spec:
            programs[name] = compile_expression(
                spec["expression"],
                {key: definitions[key]["data_type"] for key in deps},
                {
                    key: definitions[key]["unit"]
                    for key in deps
                    if definitions[key]["unit"]
                },
            )

    for key in names:
        visit(key, pins.get(key))
    return definitions, programs


def compile_new(rows, body):
    available = {
        **{key: item.payload() for key, item in BUILTINS.items()},
        **{row["feature_id"]: row["definition"] for row in rows},
    }
    name = body.feature_id
    kinds = {key: spec["data_type"] for key, spec in available.items()}
    kinds.setdefault(name, "number")
    program = compile_expression(
        body.expression,
        kinds,
        {key: spec["unit"] for key, spec in available.items() if spec["unit"]},
    )
    graph = {key: tuple(spec["dependencies"]) for key, spec in available.items()}
    graph[name] = program.dependencies
    dependency_order(graph, [name])
    defs, _ = resolve(rows, program.dependencies, {}, body.property_type)
    risk = any(
        definition["purpose"] in {"description", "target"}
        for key, definition in defs.items()
        if key != "observation_date"
    )
    version = available.get(name, {}).get("version", 0) + 1
    spec = Definition(
        name,
        body.name,
        program.kind,
        "calculated",
        "Проверяемая формула пользователя",
        (body.property_type,),
        program.unit or body.unit,
        program.dependencies,
        "description" if risk else "predictor",
        version,
        "user_formula",
        "bounded typed expression",
    ).payload()
    return {
        **spec,
        "expression": body.expression,
        "pins": {key: value["version"] for key, value in defs.items()},
    }


def _formula_problem(error):
    return _problem(
        422,
        "feature_formula_" + str(error),
        "Check formula operations, types, range and dependencies.",
    )


@router.get("/catalogue")
def catalogue(request: Request) -> dict:
    with _metadata(request) as conn:
        rows = formula_rows(conn)
    return {
        "builtins": [item.payload() for item in BUILTINS.values()],
        "formulas": [row["definition"] for row in rows],
    }


@router.post("/formulas", status_code=201)
def save_formula(request: Request, body: FormulaRequest) -> dict:
    try:
        with _metadata(request) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(82450811)")
            rows = formula_rows(conn)
            if len(rows) >= 500:
                raise _problem(
                    409, "feature_formula_capacity", "Local formula history is full."
                )
            definition = compile_new(rows, body)
            conn.execute(
                "INSERT INTO reip.feature_formula(feature_id,version,definition) VALUES (%s,%s,%s)",
                (body.feature_id, definition["version"], Jsonb(definition)),
            )
        return definition
    except FormulaError as error:
        raise _formula_problem(error) from None


def _quantile(data, p):
    offset = (len(data) - 1) * p
    low = int(offset)
    return data[low] + (data[min(low + 1, len(data) - 1)] - data[low]) * (offset - low)


def profile(rows, definitions, names):
    columns = {key: [row[key] for row in rows] for key in names}
    fields = {}
    for key in names:
        data = [value for value in columns[key] if value is not None]
        entry = {
            "valid": len(data),
            "missing": len(rows) - len(data),
            "unique": len(set(data)),
            "constant": len(set(data)) == 1,
            "distribution": [],
        }
        if data and definitions[key]["data_type"] == "number":
            ordered = sorted(data)
            lower, upper = ordered[0], ordered[-1]
            span = upper - lower
            bins = Counter(
                min(7, int((value - lower) / span * 8)) if span else 0 for value in data
            )
            entry.update(
                min=lower,
                max=upper,
                mean=mean(data),
                median=median(data),
                q1=_quantile(ordered, 0.25),
                q3=_quantile(ordered, 0.75),
                distribution=[
                    {
                        "from": lower + span * i / 8,
                        "to": lower + span * (i + 1) / 8,
                        "count": count,
                    }
                    for i, count in sorted(bins.items())
                ],
            )
        elif data:
            entry["distribution"] = [
                {"value": value, "count": count}
                for value, count in Counter(data).most_common(20)
            ]
        fields[key] = entry
    duplicates = []
    correlations = []
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            a, b = columns[left], columns[right]
            if fields[left]["valid"] and a == b:
                duplicates.append([left, right])
            if (
                definitions[left]["data_type"]
                == definitions[right]["data_type"]
                == "number"
            ):
                pairs = [
                    (x, y)
                    for x, y in zip(a, b, strict=True)
                    if x is not None and y is not None
                ]
                if len(pairs) > 2:
                    try:
                        coeff = correlation(*zip(*pairs, strict=True))
                    except StatisticsError:
                        continue
                    correlations.append(
                        {"left": left, "right": right, "pairs": len(pairs), "r": coeff}
                    )
    return {
        "rows": len(rows),
        "features": fields,
        "duplicates": duplicates,
        "correlations": correlations,
        "spatial_coverage": {
            key: fields[key]["valid"]
            for key in names
            if definitions[key]["category"] == "spatial"
        },
    }


def _prepare(request, conn, body, override=None):
    version, export = admit(conn, body.dataset_version_id)
    formulas = formula_rows(conn)
    if override:
        formulas.append(
            {
                "feature_id": override["id"],
                "version": override["version"],
                "definition": override,
            }
        )
    definitions, programs = resolve(
        formulas, body.feature_ids, body.versions, body.property_type
    )
    rows, excluded = observations(request, conn, body)
    if not rows:
        raise _problem(
            422, "feature_empty", "No observations meet the feature dataset selection."
        )
    grouping = groups(rows)
    ai, review_refs = ai_signals(conn, body)
    gis, spatial_refs, layer_ids, accuracy = spatial_runs(conn, body)
    matrix = []
    warnings = Counter()
    for row in rows:
        source = row["source_row"]
        observed = valid_date(row["observed"])
        values = structured(row)
        values.update(
            spatial_values(
                observed,
                accuracy.get(source),
                gis.get(source, {}),
                body.spatial_policy == "descriptive_preview",
                warnings,
            )
        )
        for field, (value, external) in ai.get(source, {}).items():
            if field.startswith("verified_"):
                checked = valid_date((external or {}).get("checked_on"))
                if not checked or not observed or checked > observed:
                    warnings["external_ai_date_unproven"] += 1
                    continue
            values[field] = value
        for key, spec in definitions.items():
            if key in programs:
                values[key] = evaluate(programs[key], values)
            elif spec["dependencies"]:
                values[key] = calculated(key, values)
        features = {}
        for key in body.feature_ids:
            field = values.get(key)
            expected = definitions[key]["data_type"]
            if field is not None and not (
                type(field) in (int, float) and math.isfinite(field)
                if expected == "number"
                else type(field) is (bool if expected == "boolean" else str)
            ):
                warnings["feature_type_conflict"] += 1
                field = None
            features[key] = field
        matrix.append(
            {
                "source_row": source,
                "__group": grouping[source],
                "__observed": row["observed"],
                "__latitude": row["latitude"],
                "__longitude": row["longitude"],
                "__currency": row["currency"],
                "__offer": finite(row["price"], 1, 10**13),
                "__quality": row["quality"],
                **features,
            }
        )
    recipes = {item["id"]: item["version"] for item in definitions.values()}
    manifest = {
        "layout": "feature-parquet-v1",
        "source_version": str(version["id"]),
        "source_sha256": version["source_sha256"],
        "property_type": body.property_type,
        "source_class": version["dataset_class"],
        "definitions": [definitions[key] for key in body.feature_ids],
        "resolved_definitions": list(definitions.values()),
        "versions": recipes,
        "recipe": body.model_dump(mode="json"),
        "spatial_runs": spatial_refs,
        "layer_ids": layer_ids,
        "review_ids": review_refs,
        "matrix_sha256": digest(matrix),
    }
    stats = {
        **profile(matrix, definitions, body.feature_ids),
        "warnings": dict(warnings),
        "excluded": excluded,
    }
    return (
        matrix,
        manifest,
        stats,
        export
        and (version["dataset_class"] == "synthetic" or not (layer_ids or review_refs)),
    )


def _calculate(request, conn, body, override=None):
    try:
        return _prepare(request, conn, body, override)
    except FormulaError as error:
        raise _formula_problem(error) from None


def _show(rows, manifest):
    columns = ["source_row", *[entry["id"] for entry in manifest["definitions"]]]
    return [{name: row[name] for name in columns} for row in rows]


class FormulaPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    formula: FormulaRequest
    dataset_version_id: UUID


@router.post("/formulas/preview")
def formula_preview(request: Request, body: FormulaPreview) -> dict:
    with _metadata(request) as conn:
        try:
            definition = compile_new(formula_rows(conn), body.formula)
        except FormulaError as error:
            raise _formula_problem(error) from None
        command = DatasetRequest(
            dataset_version_id=body.dataset_version_id,
            property_type=body.formula.property_type,
            feature_ids=[body.formula.feature_id],
        )
        matrix, manifest, stats, _ = _calculate(request, conn, command, definition)
    return {
        "definition": definition,
        "items": _show(matrix[:20], manifest),
        "quality": stats,
    }


@router.post("/preview")
def preview(request: Request, body: DatasetRequest) -> dict:
    with _metadata(request) as conn:
        matrix, manifest, stats, _ = _calculate(request, conn, body)
    return {
        "items": _show(matrix[:50], manifest),
        "manifest": manifest,
        "quality": stats,
    }


@router.post("/datasets", status_code=201)
def create_dataset(request: Request, body: DatasetRequest) -> dict:
    store = ArtifactStore(request.app.state.settings.data_dir)
    identity = uuid4()
    try:
        with store.writer(identity) as writer, _metadata(request) as conn:
            matrix, manifest, stats, export = _calculate(request, conn, body)
            fingerprint = digest(manifest)
            previous = conn.execute(
                "SELECT id FROM reip.feature_dataset WHERE dataset_version_id=%s AND recipe_sha256=%s",
                (body.dataset_version_id, fingerprint),
            ).fetchone()
            if previous:
                return {"id": previous["id"], "reused": True, "quality": stats}
            types = {"number": pl.Float64, "boolean": pl.Boolean, "text": pl.String}
            schema = {
                "source_row": pl.Int64,
                "__group": pl.Int64,
                "__observed": pl.String,
                "__latitude": pl.Float64,
                "__longitude": pl.Float64,
                "__currency": pl.String,
                "__offer": pl.Float64,
                "__quality": pl.String,
                **{
                    entry["id"]: types[entry["data_type"]]
                    for entry in manifest["definitions"]
                },
            }
            artifact = asdict(writer.write_frame(pl.DataFrame(matrix, schema=schema)))
            writer.promote()
            conn.execute(
                """
                INSERT INTO reip.feature_dataset(id,dataset_version_id,property_type,recipe_sha256,manifest,artifact,quality)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    identity,
                    body.dataset_version_id,
                    body.property_type,
                    fingerprint,
                    Jsonb(manifest),
                    Jsonb(artifact),
                    Jsonb(stats),
                ),
            )
    except StorageError:
        raise _problem(
            409,
            "feature_storage_busy",
            "The local writer is busy or its reserve was reached.",
        ) from None
    return {
        "id": identity,
        "reused": False,
        "manifest_sha256": fingerprint,
        "artifact": artifact,
        "quality": stats,
        "export_allowed": export,
    }


def active_dataset(conn, identity):
    row = conn.execute(
        "SELECT * FROM reip.feature_dataset WHERE id=%s", (identity,)
    ).fetchone()
    if not row:
        raise _problem(
            404, "feature_dataset_not_found", "No feature dataset has this identifier."
        )
    version, export = admit(conn, row["dataset_version_id"])
    manifest = row["manifest"]
    if manifest["layer_ids"]:
        _layers(conn, version["id"], [UUID(item) for item in manifest["layer_ids"]])
    if (
        version["source_sha256"] != manifest["source_sha256"]
        or digest(manifest) != row["recipe_sha256"]
    ):
        raise _problem(
            409, "feature_dataset_integrity", "The feature dataset manifest differs."
        )
    row["export_allowed"] = export and (
        version["dataset_class"] == "synthetic"
        or not (manifest["layer_ids"] or manifest["review_ids"])
    )
    return row


def read_matrix(data, entry, limit=MAX_ROWS, offset=0):
    artifact = entry["artifact"]
    expected = f"versions/{entry['id']}/{_part_name(1)}"
    path = data / expected
    try:
        _validate_ancestors(path.parent)
        if artifact["relative_path"] != expected or _fingerprint(path) != (
            artifact["sha256"],
            artifact["size_bytes"],
        ):
            raise StorageError("Feature checksum mismatch")
        with _duckdb() as conn:
            relation = conn.from_parquet(str(path))
            if relation.aggregate("count(*)").fetchone() != (artifact["row_count"],):
                raise StorageError("Feature count mismatch")
            subset = relation.order("source_row").limit(limit, offset=offset)
            return [
                dict(zip(subset.columns, row, strict=True)) for row in subset.fetchall()
            ]
    except (StorageError, OSError):
        raise _problem(
            409,
            "feature_dataset_integrity",
            "Feature dataset artifact failed verification.",
        ) from None


@router.get("/datasets")
def list_datasets(request: Request) -> dict:
    with _metadata(request) as conn:
        rows = conn.execute(
            """
            SELECT f.id,f.property_type,f.dataset_version_id,f.created_at,f.quality->>'rows' AS rows,d.name
            FROM reip.feature_dataset f JOIN reip.dataset_version v ON v.id=f.dataset_version_id
            JOIN reip.dataset d ON d.id=v.dataset_id JOIN reip.source_permission p ON p.id=v.permission_id
            WHERE p.allow_analytics AND p.revoked_at IS NULL AND p.granted_at<=now()
               AND (p.expires_at IS NULL OR p.expires_at>now()) ORDER BY f.created_at DESC LIMIT 150
            """,
        ).fetchall()
    return {"items": rows}


@router.get("/datasets/{identity}")
def dataset_details(
    request: Request,
    identity: UUID,
    offset: Annotated[int, Query(ge=0, le=MAX_ROWS)] = 0,
    export: bool = False,
) -> dict:
    with _metadata(request) as conn:
        dataset = active_dataset(conn, identity)
        if export and not dataset["export_allowed"]:
            raise _problem(
                403,
                "feature_export_not_permitted",
                "Export source permission is unavailable.",
            )
        rows = read_matrix(
            request.app.state.settings.data_dir,
            dataset,
            MAX_ROWS if export else 50,
            0 if export else offset,
        )
    return {**dataset, "offset": offset, "items": _show(rows, dataset["manifest"])}
