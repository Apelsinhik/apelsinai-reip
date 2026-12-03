"""Compose static research documents from verified, already available results."""

from datetime import date, datetime
from uuid import UUID

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from . import (
    ai,
    gis_cadastral,
    gis_spatial,
    math_registry,
    ml_registry,
    research,
    semantic,
)
from . import market_monitoring as monitoring
from .feature_data import active_dataset, read_matrix
from .market_observation import listing_key, timestamp

PASSPORT_NOTICE = (
    "Аналитический паспорт APELSINAI является исследовательским "
    "информационно-аналитическим документом и не заменяет официальные кадастровые "
    "документы, выписку ЕГРН или профессиональный отчёт об оценке."
)
REPORT_LIMITS = [
    "Данные относятся к наблюдаемой выборке и ценам предложения.",
    "Доказательство AI связывает кандидата с цитатой. Истинность утверждения требует независимой сверки.",
    "Синтетические ML-оценки имеют инженерное назначение.",
]


def section(key, title, data=None, status=None):
    return {
        "key": key,
        "title": title,
        "status": status or ("available" if data is not None else "no_data"),
        "data": data,
    }


class Sources:
    """Track data and layer permissions used by a document."""

    def __init__(self, conn):
        self.conn = conn
        self.datasets = {}
        self.layers = {}
        self.component_export = True

    def dataset(self, identity):
        version, rights = monitoring.permission(self.conn, identity)
        self.datasets[str(version["id"])] = {
            "dataset_version": version["id"],
            "source": version["source_name"],
            "class": version["dataset_class"],
            "source_sha256": version["source_sha256"],
            "imported_at": version["committed_at"],
            "local_export": version["dataset_class"] == "synthetic"
            or (rights["allow_export"] and rights["public_distribution"] == "attested"),
        }
        return version

    def spatial(self, dataset, identities, *, as_of=None):
        authorized = gis_spatial._layers(self.conn, dataset, list(identities))
        if as_of and any(
            not row["observed_on"] or row["observed_on"] > as_of for row in authorized
        ):
            return False
        for row in authorized:
            self.layers[str(row["id"])] = {"dataset_version": dataset, **row}
        return True

    def manifest(self):
        return {
            "datasets": [self.datasets[key] for key in sorted(self.datasets)],
            "gis_layers": [self.layers[key] for key in sorted(self.layers)],
            "export_allowed": self.component_export
            and all(item["local_export"] for item in self.datasets.values())
            and all(item["synthetic"] for item in self.layers.values()),
        }


def _check_row(request, source, version, row):
    source.dataset(version)
    record = research.record(request, version, row)
    if record.disposition != "accepted" or record.property_type == "unknown":
        raise research._problem(
            422,
            "passport_ineligible_observation",
            "Choose an accepted observation with a known type.",
        )
    return record


def _known_by(value, as_of):
    return (
        value is not None
        and (timestamp(value).date() if isinstance(value, (datetime, str)) else value)
        <= as_of
    )


def _snapshot(conn, version):
    return conn.execute(
        "SELECT * FROM reip.market_snapshot WHERE dataset_version_id=%s", (version,)
    ).fetchone()


def _saved_analogs(request, body, record, cutoff, snapshot):
    common = (record.property_data or {}).get("common", {})
    filters = semantic.Filters(
        property_type=record.property_type,
        region=common.get("region"),
        currency=record.currency,
    )
    try:
        result = semantic.search(
            request,
            body.dataset_version_id,
            semantic.SearchCommand(
                mode="analogs", source_row=body.source_row, filters=filters, limit=12
            ),
        )
    except HTTPException as exc:
        if exc.status_code in (404, 409):
            return None, "not_calculated"
        if exc.status_code == 403:
            return None, "permission_restricted"
        raise
    candidates = []
    for item in result["items"]:
        reference = research.record(
            request, body.dataset_version_id, item["source_row"]
        )
        attrs = (reference.property_data or {}).get("common", {})
        when = timestamp(attrs.get("observed_at")) or (
            snapshot and snapshot["observed_at"]
        )
        if when and when.date() <= cutoff:
            candidates.append({**item, "observed_at": when})
        if len(candidates) == 5:
            break
    return {
        "profile": result["profile"],
        "candidates": candidates,
        "method": "Тот же тип, регион, валюта, диапазон площади и сохранённое сходство описаний.",
        "status": "Кандидаты для проверки сопоставимости.",
    }, "available" if candidates else "no_data"


def _actual_ai(request, conn, body, cutoff):
    ids = conn.execute(
        """SELECT r.id,r.finished_at FROM reip.ai_run r JOIN reip.ai_target t ON r.id=t.run_id
           WHERE r.dataset_version_id=%s AND t.source_row=%s AND r.status='completed'
           AND (%s::uuid IS NULL OR r.id=%s)
           ORDER BY r.finished_at DESC,r.id LIMIT 12""",
        (body.dataset_version_id, body.source_row, body.ai_run_id, body.ai_run_id),
    ).fetchall()
    runs = []
    for identity in ids:
        if not _known_by(identity["finished_at"], cutoff):
            continue
        run = ai.run_details(request, identity["id"])
        target = next(
            target
            for target in run["targets"]
            if target["source_row"] == body.source_row
        )
        candidates = []
        for candidate in target["candidates"]:
            allowed = [
                r
                for r in candidate["reviews"]
                if _known_by(r["created_at"], cutoff)
                and (not r.get("checked_on") or _known_by(r["checked_on"], cutoff))
            ]
            candidates.append(ai._candidate_state({**candidate, "reviews": allowed}))
        runs.append(
            {
                "id": run["id"],
                "mode": run["mode"],
                "prompt_version": run["prompt_version"],
                "model_version": run["model_version"],
                "computed_at": run["finished_at"],
                "llm_attempted": target["llm_attempted"],
                "target_status": target["status"],
                "error_code": target.get("error_code"),
                "candidates": candidates,
            }
        )
    return runs, "outdated" if ids else "not_calculated"


def _spatial_records(request, source, body, cutoff):
    if not monitoring.db.spatial_ready(source.conn):
        return [], "not_calculated"
    rows = source.conn.execute(
        """SELECT * FROM reip.gis_spatial_run WHERE dataset_version_id=%s
           AND source_row=%s AND (%s::uuid IS NULL OR id=%s)
           ORDER BY computed_at DESC,id LIMIT 8""",
        (
            body.dataset_version_id,
            body.source_row,
            body.spatial_run_id,
            body.spatial_run_id,
        ),
    ).fetchall()
    output = []
    status = "outdated" if rows else "not_calculated"
    for row in rows:
        if not _known_by(row["computed_at"], cutoff):
            continue
        try:
            if not source.spatial(
                body.dataset_version_id, row["layer_ids"], as_of=cutoff
            ):
                continue
            spatial = gis_spatial.saved_features(
                request, body.dataset_version_id, row["id"]
            )
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            status = "permission_restricted"
            continue
        source.component_export &= spatial["export_allowed"]
        output.append({"computed_at": row["computed_at"], **spatial})
    return output, status


def _cadastral(request, source, body, record, cutoff):
    data = record.property_data or {}
    result = {
        "mentions": data.get("cadastral", []),
        "structured_checks": [
            r for r in record.cadastral_reviews if _known_by(r["checked_on"], cutoff)
        ],
        "document_relationships": [
            r
            for r in record.relationships
            if _known_by(r["checked_on"], cutoff)
            and r["status"] == "externally_verified"
        ],
        "layer_reviews": [],
        "layer_relationships": [],
    }
    if not monitoring.db.spatial_ready(source.conn):
        return result
    for table, years, key in (
        ("gis_cadastral_review", ("layer_id",), "layer_reviews"),
        (
            "gis_cadastral_relationship",
            ("building_layer_id", "parcel_layer_id"),
            "layer_relationships",
        ),
    ):
        # Fixed managed table names and parameterized observation/date.
        rows = source.conn.execute(
            f"""SELECT * FROM reip.{table} WHERE listing_version_id=%s
                AND checked_on<=%s AND (created_at AT TIME ZONE 'UTC')::date<=%s
                ORDER BY checked_on,id LIMIT 30""",
            (record.listing_version_id, cutoff, cutoff),
        ).fetchall()
        for item in rows:
            try:
                if not source.spatial(
                    body.dataset_version_id, [item[col] for col in years], as_of=cutoff
                ):
                    continue
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                continue
            if key == "layer_reviews" and item["status"] == "operator_confirmed":
                feature = gis_cadastral._active_feature(
                    source.conn,
                    body.dataset_version_id,
                    item["layer_id"],
                    item["ordinal"],
                )
                item["admitted_attributes"] = feature
            result[key].append(item)
    return result


def _feature_lineage(request, source, entry, body, cutoff):
    if entry["dataset_version_id"] != body.dataset_version_id or not _known_by(
        entry["created_at"], cutoff
    ):
        return False
    layer_ids = [UUID(key) for key in entry["manifest"]["layer_ids"]]
    if not source.spatial(body.dataset_version_id, layer_ids, as_of=cutoff):
        return False
    if body.source_row is not None:
        matrix = read_matrix(request.app.state.settings.data_dir, entry)
        if not any(row["source_row"] == body.source_row for row in matrix):
            return False
    source.component_export &= entry["export_allowed"]
    return True


def _experiments(request, source, body, cutoff):
    candidates = source.conn.execute(
        """SELECT m.id,m.finished_at FROM reip.ml_experiment m
           JOIN reip.feature_dataset f ON f.id=m.feature_dataset_id
           WHERE f.dataset_version_id=%s AND m.status='completed'
           AND (%s::uuid IS NULL OR m.id=%s)
           ORDER BY m.finished_at DESC,m.id LIMIT 8""",
        (body.dataset_version_id, body.ml_experiment_id, body.ml_experiment_id),
    ).fetchall()
    result = []
    for item in candidates:
        if not _known_by(item["finished_at"], cutoff):
            continue
        row = ml_registry._experiment(source.conn, item["id"])
        dataset = active_dataset(source.conn, row["feature_dataset_id"])
        if not _feature_lineage(request, source, dataset, body, cutoff):
            continue
        stored = row["result"] or {}
        predictions = stored.get("predictions", [])
        value = next((v for v in predictions if v.get("row") == body.source_row), None)
        result.append(
            {
                "id": row["id"],
                "feature_dataset": dataset["id"],
                "version": dataset["recipe_sha256"],
                "parameters": row["command"],
                "computed_at": row["finished_at"],
                "split": stored.get("split_id"),
                "split_counts": stored.get("split_counts"),
                "metrics": stored.get("metrics"),
                "cluster_profiles": stored.get("profiles"),
                "listing_prediction": value,
                "artifact_manifest": (row["model_artifact"] or {}).get("manifest"),
                "market_validation": "open",
            }
        )
    return result


def _math(request, source, body, cutoff):
    rows = source.conn.execute(
        """SELECT m.id,m.finished_at FROM reip.math_execution m
           JOIN reip.feature_dataset f ON f.id=m.feature_dataset_id
           WHERE f.dataset_version_id=%s AND m.status='completed'
           AND (%s::uuid IS NULL OR m.id=%s)
           ORDER BY m.finished_at DESC,m.id LIMIT 8""",
        (body.dataset_version_id, body.math_execution_id, body.math_execution_id),
    ).fetchall()
    result = []
    for item in rows:
        if not _known_by(item["finished_at"], cutoff):
            continue
        row, entry = math_registry._execution(source.conn, item["id"])
        if not _feature_lineage(request, source, entry, body, cutoff):
            continue
        material = math_registry.result_rows(request.app.state.settings.data_dir, row)
        material = (
            [r for r in material if r["source_row"] == body.source_row]
            if body.source_row is not None
            else material[:30]
        )
        if body.source_row is not None and not material:
            continue
        definition = source.conn.execute(
            "SELECT model_id,version,definition,definition_sha256 FROM reip.math_definition WHERE id=%s",
            (row["definition_id"],),
        ).fetchone()
        report = row["result"]["report"]
        if body.source_row is not None:
            report = {
                key: report[key]
                for key in ("sensitivity", "comparison")
                if key in report
            }
            if "comparison" in report:
                report["comparison"] = {
                    "sample": [
                        r
                        for r in report["comparison"].get("sample", [])
                        if r["source_row"] == body.source_row
                    ]
                }
        result.append(
            {
                "id": row["id"],
                "feature_dataset": entry["id"],
                "computed_at": row["finished_at"],
                "definition": definition,
                "command": row["command"],
                "report": report,
                "result_manifest": row["result"]["manifest"],
                "items": material,
            }
        )
    return result


def build_passport(request, source, body, cutoff):
    conn = source.conn
    record = _check_row(request, source, body.dataset_version_id, body.source_row)
    profile = record.property_data or {}
    common = profile.get("common", {})
    snapshot = _snapshot(conn, body.dataset_version_id)
    observed = timestamp(common.get("observed_at")) or (
        snapshot and snapshot["observed_at"]
    )
    if observed and not _known_by(observed, cutoff):
        raise research._problem(
            422,
            "passport_future_observation",
            "The selected observation is later than the analytical date.",
        )
    linked = conn.execute(
        "SELECT property_id FROM reip.listing WHERE id=%s", (record.listing_id,)
    ).fetchone()
    property_id = linked and linked["property_id"]
    latest_review = max(
        (
            r["checked_on"]
            for r in record.cadastral_reviews
            if _known_by(r["checked_on"], cutoff)
        ),
        default=None,
    )
    identity = {
        "property_id": property_id,
        "listing_id": record.listing_id,
        "observation_id": record.listing_version_id,
        "dataset_version": body.dataset_version_id,
        "source_row": body.source_row,
        "source_listing_id": record.source_listing_id,
        "property_type": record.property_type,
        "analytical_as_of": cutoff,
        "observed_at": observed,
        "last_review_date": latest_review,
        "identity_status": "registry_linked"
        if property_id
        else "analytical_observation",
    }
    raw = record.raw.columns
    area = record.area
    price = record.price
    market = None
    requested = set(
        body.sections
        or (
            "profile",
            "ai",
            "cadastral",
            "gis",
            "market_history",
            "analogs",
            "ml",
            "math",
        )
    )
    if "market_history" in requested and snapshot and observed:
        key = UUID(
            listing_key(
                snapshot["series"],
                snapshot["dataset_class"],
                record.source_listing_id,
                record.listing_version_id,
            )
        )
        market = monitoring.listing_history(
            request, conn, snapshot["series"], snapshot["dataset_class"], key, cutoff
        )
        for dependency in market.pop("dependencies"):
            source.dataset(dependency["dataset_version"])
        market["events"] = [
            e for e in market["events"] if e["observed_at"].date() <= cutoff
        ]
        currency, operation = (
            common.get("currency"),
            common.get("operation") or snapshot["scope"]["operation"],
        )
        if currency:
            day = observed.date()
            result, _ = monitoring.temporal(
                request,
                conn,
                monitoring.Selection(
                    series=snapshot["series"],
                    dataset_class=snapshot["dataset_class"],
                    property_type=record.property_type,
                    currency=currency,
                    operation=operation,
                    from_date=day,
                    to_date=day,
                    unit="day",
                    region=common.get("region"),
                ),
            )
            row = result["items"][0]
            median = row["price"]["median"]
            market["position"] = {
                "period": day,
                "segment": record.property_type,
                "currency": currency,
                "median": median,
                "sample_size": row["price"]["valid"],
                "complete": row["complete"],
                "difference": price - median
                if price is not None and median is not None
                else None,
            }
    ai_runs, ai_status = (
        _actual_ai(request, conn, body, cutoff)
        if "ai" in requested
        else ([], "not_applicable")
    )
    gis, gis_status = (
        _spatial_records(request, source, body, cutoff)
        if "gis" in requested
        else ([], "not_applicable")
    )
    cadastral = (
        _cadastral(request, source, body, record, cutoff)
        if "cadastral" in requested
        else {
            "structured_checks": [],
            "layer_reviews": [],
        }
    )
    ml = _experiments(request, source, body, cutoff) if "ml" in requested else []
    calculations = _math(request, source, body, cutoff) if "math" in requested else []
    analogs, analog_status = (
        _saved_analogs(request, body, record, cutoff, snapshot)
        if body.include_analogs and "analogs" in requested
        else (None, "not_calculated")
    )
    district = common.get("region")
    profile_data = {
        "type": record.property_type,
        "address": common.get("address"),
        "region": district,
        "locality": common.get("locality"),
        "offer_price": price,
        "currency": record.currency,
        "area_m2": area,
        "rooms": record.rooms,
        "attributes": profile.get("attributes", {}),
        "offer_scope": common.get("offer_scope"),
        "offer_per_m2": price / area if price is not None and area else None,
        "offer_per_sotka": 100 * price / area
        if record.property_type == "land_parcel" and price is not None and area
        else None,
        "raw_fields": {
            label: raw.get(column)
            for label, column in record.provenance.attributes.items()
            if label not in {"description", "source_url"}
        },
    }
    geographic = {
        "coordinates": (profile.get("spatial") or {})
        .get("geometry", {})
        .get("coordinates"),
        "accuracy": (profile.get("spatial") or {}).get("accuracy"),
        "spatial_status": profile.get("spatial_status"),
        "saved_runs": gis,
        "map_url": f"/research/gis?version={body.dataset_version_id}",
    }
    sections = [
        section("profile", "Характеристики", profile_data),
        section(
            "quality",
            "Происхождение и качество",
            {
                "source": record.provenance,
                "issues": record.issues,
                "published_at": record.published_at,
                "observed_at": observed,
                "disposition": record.disposition,
                "admission": "local_active",
            },
        ),
        section(
            "ai", "AI и доказательства", ai_runs or None, None if ai_runs else ai_status
        ),
        section(
            "cadastral",
            "Кадастровые сведения",
            cadastral,
            "available"
            if cadastral["layer_reviews"] or cadastral["structured_checks"]
            else "not_verified",
        ),
        section(
            "gis",
            "Пространственные характеристики",
            geographic if geographic["coordinates"] or gis else None,
            None if gis else gis_status,
        ),
        section(
            "market_history",
            "История цен предложения",
            market,
            "no_data" if market is None else None,
        ),
        {
            **section("analogs", "Похожие объявления", analogs, analog_status),
            "workspace_url": f"/research/semantic?version={body.dataset_version_id}&row={body.source_row}",
        },
        section(
            "ml",
            "Сохранённые эксперименты",
            ml or None,
            None if ml else "not_calculated",
        ),
        section(
            "math",
            "Сохранённые математические результаты",
            calculations or None,
            None if calculations else "not_calculated",
        ),
        section(
            "limitations",
            "Доказательства и ограничения",
            [
                PASSPORT_NOTICE,
                *REPORT_LIMITS,
                "Кадастровый реестр и цены сделок требуют самостоятельных допущенных сведений.",
            ],
        ),
    ]
    if body.sections:
        sections = [
            part
            for part in sections
            if part["key"] in {"limitations", "quality"} | set(body.sections)
        ]
    return {
        "identity": identity,
        "sections": sections,
        "limitations": [PASSPORT_NOTICE, *REPORT_LIMITS],
    }


def compose(request, conn, body):
    source = Sources(conn)
    cutoff = body.as_of or date.today()
    version = (
        source.dataset(body.dataset_version_id) if body.dataset_version_id else None
    )
    kind = body.kind
    if kind == "passport":
        value = build_passport(request, source, body, cutoff)
    elif kind in {"monitoring", "spatial"} and body.selection:
        if body.selection.to_date > cutoff:
            raise research._problem(
                422,
                "report_future_period",
                "The observation period extends beyond the analytical date.",
            )
        if kind == "monitoring":
            data, _ = monitoring.temporal(request, conn, body.selection)
        else:
            data = monitoring.spatial_result(
                request,
                conn,
                monitoring.SpatialSelection(
                    **body.selection.model_dump(),
                    comparison_period=body.comparison_period,
                    cell_m=body.cell_m,
                ),
            )
        for item in data.pop("dependencies"):
            source.dataset(item["dataset_version"])
        if not source.datasets:
            raise research._problem(
                422, "report_no_sources", "Choose an admitted snapshot series."
            )
        value = {
            "sections": [section(kind, body.title, data)],
            "limitations": REPORT_LIMITS,
        }
    else:
        data = None
        if kind == "quality":
            data = {
                "quality": research.data_quality(request, body.dataset_version_id),
                "dataset": version["name"],
                "admission": "local_active",
            }
        elif kind == "market":
            data = research.analytics(
                request,
                body.dataset_version_id,
                property_type=body.property_type,
                currency=body.currency,
            )
        elif kind == "ai":
            _check_row(request, source, body.dataset_version_id, body.source_row)
            data, _ = _actual_ai(request, conn, body, cutoff)
            source.component_export &= version["dataset_class"] == "synthetic"
        elif kind == "spatial":
            _check_row(request, source, body.dataset_version_id, body.source_row)
            data, _ = _spatial_records(request, source, body, cutoff)
        elif kind == "ml":
            data = _experiments(request, source, body, cutoff)
        elif kind == "math":
            data = _math(request, source, body, cutoff)
        value = {
            "sections": [section(kind, body.title, data or None)],
            "limitations": REPORT_LIMITS,
        }
    return jsonable_encoder(
        {"template": "reip-research-document-v1", "as_of": cutoff, **value}
    ), jsonable_encoder(source.manifest())
