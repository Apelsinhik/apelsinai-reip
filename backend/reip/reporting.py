"""Versioned local report registry and permission-checked exports."""

import csv
import io
import json
from datetime import date
from html import escape
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .feature_data import digest
from .market_monitoring import Selection
from .math_registry import _spreadsheet
from .property_model import KnownType
from .report_composition import Sources, compose
from .research import _metadata, _problem

router = APIRouter(
    prefix="/api/v1/research/reports", tags=["Reports and property passports"]
)

STATUS = {
    "available": "Доступно",
    "no_data": "Нет данных",
    "not_calculated": "Расчёт отсутствует",
    "not_applicable": "Неприменимо",
    "permission_restricted": "Ограничено допуском",
    "outdated": "Вне аналитической даты",
    "conflicting": "Противоречивые сведения",
    "not_verified": "Требуется подтверждение",
}
LABELS = {
    "type": "Тип",
    "area_m2": "Площадь, м²",
    "offer_price": "Цена предложения",
    "offer_per_m2": "Цена за м²",
    "offer_per_sotka": "Цена за сотку",
    "currency": "Валюта",
    "address": "Адрес",
    "locality": "Населённый пункт",
    "region": "Регион",
    "rooms": "Комнаты",
    "attributes": "Структурированные атрибуты",
    "raw_fields": "Исходные значения",
    "source": "Источник",
    "dataset_version": "Версия набора",
    "observed_at": "Дата наблюдения",
    "analytical_as_of": "Аналитическая дата",
    "living_area": "Жилая площадь",
    "house_area": "Площадь здания",
    "land_area": "Площадь участка",
    "land_category": "Категория земель",
    "electricity": "Электричество",
    "wall_material": "Материал стен",
    "unit": "Единица",
    "value": "Значение",
    "raw": "Исходное значение",
    "column": "Столбец",
    "observations": "Наблюдения",
    "events": "Изменения",
    "price_history": "Цены предложения",
    "id": "Идентификатор",
    "listing_id": "Идентификатор объявления",
    "source_row": "Строка источника",
    "snapshot": "Снимок",
    "price": "Цена предложения",
    "period": "Период",
    "median": "Медиана",
    "mean": "Среднее",
    "method": "Методика",
}
TYPES = {
    "apartment": "Квартира",
    "residential_house": "Жилой дом",
    "land_parcel": "Земельный участок",
    "analytical_observation": "Аналитическая запись",
    "registry_linked": "Есть ссылка в реестре",
}


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal[
        "quality", "market", "monitoring", "spatial", "ai", "ml", "math", "passport"
    ]
    title: str = Field(min_length=2, max_length=150)
    dataset_version_id: UUID | None = None
    source_row: int | None = Field(None, gt=0, le=10_000)
    as_of: date | None = None
    property_type: KnownType | None = None
    currency: str | None = Field(None, pattern=r"^[A-Z]{3}$")
    ai_run_id: UUID | None = None
    spatial_run_id: UUID | None = None
    ml_experiment_id: UUID | None = None
    math_execution_id: UUID | None = None
    selection: Selection | None = None
    comparison_period: date | None = None
    cell_m: int = Field(1000, ge=100, le=100_000)
    include_analogs: bool = False
    sections: list[
        Literal[
            "profile",
            "ai",
            "cadastral",
            "gis",
            "market_history",
            "analogs",
            "ml",
            "math",
        ]
    ] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_kind(self):
        if self.as_of and self.as_of > date.today():
            raise ValueError("The analytical date is in the future")
        temporal = self.kind == "monitoring" or (
            self.kind == "spatial" and self.selection
        )
        if temporal and not self.selection:
            raise ValueError("Provide a bounded period and market segment")
        if temporal and (self.dataset_version_id or self.source_row):
            raise ValueError("Select a series or a single observation for one report")
        if (
            self.kind == "spatial"
            and self.selection
            and (not self.selection.base_period or not self.comparison_period)
        ):
            raise ValueError("Spatial reporting requires two periods")
        if not temporal and (not self.dataset_version_id or self.selection):
            raise ValueError("Choose a dataset version for this report")
        anchored = self.kind in {"ai", "passport"} or (
            self.kind == "spatial" and not temporal
        )
        if anchored and self.source_row is None:
            raise ValueError("Choose an observation from the registry")
        if self.kind == "market" and (not self.property_type or not self.currency):
            raise ValueError("Select a segment and currency")
        return self


def _parameters(body):
    return body.model_dump(mode="json", exclude_none=True)


def _anchor(body):
    if body.kind == "passport":
        return {
            "dataset_version_id": str(body.dataset_version_id),
            "source_row": body.source_row,
        }
    return {}


def _fingerprint(document, manifest):
    return digest({"document": document, "manifest": manifest})


def _build(request, conn, body):
    document, manifest = compose(request, conn, body)
    document = {
        **document,
        "title": body.title,
        "kind": body.kind,
        "parameters": _parameters(body),
    }
    if len(json.dumps(document, ensure_ascii=False).encode()) > 3 * 1024**2:
        raise _problem(
            413,
            "report_result_limit",
            "Reduce the analysis period or number of sections.",
        )
    return document, manifest


@router.post("/preview")
def preview(request: Request, body: Command):
    with _metadata(request) as conn:
        document, manifest = _build(request, conn, body)
        return {
            "document": document,
            "manifest": manifest,
            "sha256": _fingerprint(document, manifest),
        }


def _create(request, conn, body, definition=None):
    document, manifest = _build(request, conn, body)
    hash_value = _fingerprint(document, manifest)
    if definition is None:
        definition = conn.execute(
            "INSERT INTO reip.report_definition(kind,title,anchor) VALUES (%s,%s,%s) RETURNING *",
            (body.kind, body.title, Jsonb(_anchor(body))),
        ).fetchone()
    elif definition["kind"] != body.kind or definition["anchor"] != _anchor(body):
        raise _problem(
            409,
            "report_identity_changed",
            "The new version must retain the report kind and observation identity.",
        )
    last = conn.execute(
        "SELECT * FROM reip.report_version WHERE definition_id=%s ORDER BY version DESC LIMIT 1",
        (definition["id"],),
    ).fetchone()
    if last and last["sha256"] == hash_value:
        return {**last, "reused": True}
    version = last["version"] + 1 if last else 1
    return conn.execute(
        """INSERT INTO reip.report_version(definition_id,version,document,manifest,sha256)
           VALUES (%s,%s,%s,%s,%s) RETURNING *""",
        (definition["id"], version, Jsonb(document), Jsonb(manifest), hash_value),
    ).fetchone()


@router.post("", status_code=201)
def create(request: Request, body: Command):
    with _metadata(request) as conn:
        return _create(request, conn, body)


@router.post("/{family}/versions", status_code=201)
def new_version(request: Request, family: UUID, body: Command):
    with _metadata(request) as conn:
        definition = conn.execute(
            "SELECT * FROM reip.report_definition WHERE id=%s FOR UPDATE", (family,)
        ).fetchone()
        if not definition:
            raise _problem(404, "report_not_found", "The report family is unavailable.")
        return _create(request, conn, body, definition)


def _check(conn, row):
    if _fingerprint(row["document"], row["manifest"]) != row["sha256"]:
        raise _problem(409, "report_integrity", "The saved document checksum differs.")
    source = Sources(conn)
    for item in row["manifest"]["datasets"]:
        if (
            source.dataset(UUID(item["dataset_version"]))["source_sha256"]
            != item["source_sha256"]
        ):
            raise _problem(
                409, "report_source_integrity", "The saved source checksum differs."
            )
    for item in row["manifest"]["gis_layers"]:
        source.spatial(UUID(item["dataset_version"]), [UUID(item["id"])])
        actual = source.layers[item["id"]]
        if actual["source_sha256"] != item["source_sha256"]:
            raise _problem(
                409, "report_layer_integrity", "The saved layer checksum differs."
            )
    return row["manifest"]["export_allowed"] and source.manifest()["export_allowed"]


@router.get("")
def catalogue(
    request: Request,
    kind: Literal["report", "passport"] = "report",
    family: UUID | None = None,
):
    with _metadata(request) as conn:
        rows = conn.execute(
            """
            SELECT v.* FROM reip.report_version v JOIN reip.report_definition d ON d.id=v.definition_id
            WHERE (d.kind='passport')=%s AND (%s::uuid IS NULL OR d.id=%s)
            ORDER BY v.created_at DESC,v.id LIMIT 80
            """,
            (kind == "passport", family, family),
        ).fetchall()
        result = []
        for row in rows:
            if not _available(conn, row):
                continue
            result.append(
                {
                    "id": row["id"],
                    "definition_id": row["definition_id"],
                    "version": row["version"],
                    "created_at": row["created_at"],
                    "kind": row["document"]["kind"],
                    "title": row["document"]["title"],
                    "sha256": row["sha256"],
                    "identity": row["document"].get("identity"),
                }
            )
    return {"items": result}


def _available(conn, row):
    from fastapi import HTTPException

    try:
        _check(conn, row)
    except HTTPException as exc:
        if exc.status_code == 403:
            return False
        raise
    return True


def _saved(conn, version):
    row = conn.execute(
        "SELECT * FROM reip.report_version WHERE id=%s", (version,)
    ).fetchone()
    if not row:
        raise _problem(404, "report_not_found", "The saved version is unavailable.")
    return row, _check(conn, row)


@router.get("/versions/{version}")
def details(request: Request, version: UUID):
    with _metadata(request) as conn:
        row, allowed = _saved(conn, version)
        return {**row, "export_allowed": allowed}


def _label(key):
    return LABELS.get(key, key.replace("_", " "))


def _markup(value):
    if value is None:
        return "<span>Неизвестно</span>"
    if isinstance(value, dict):
        if not value:
            return "<span>Нет данных</span>"
        return (
            "<dl>"
            + "".join(
                "<div><dt>"
                + escape(_label(key))
                + "</dt><dd>"
                + _markup(item)
                + "</dd></div>"
                for key, item in value.items()
            )
            + "</dl>"
        )
    if isinstance(value, list):
        if not value:
            return "<span>Нет данных</span>"
        return (
            "<ol>"
            + "".join("<li>" + _markup(item) + "</li>" for item in value)
            + "</ol>"
        )
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    return escape(TYPES.get(value, value) if isinstance(value, str) else str(value))


def _print_section(part):
    data = part["data"]
    if part["key"] != "monitoring" or not data:
        return _markup(data) if data is not None else ""
    rows = []
    maximum = max(
        (period["price"]["median"] or 0 for period in data["items"]), default=0
    )
    for period in data["items"]:
        median = period["price"]["median"]
        index = period.get("index", {}).get("value")
        formatted = "—" if median is None else f"{median:,.2f}".replace(",", " ")
        percent = 100 * median / maximum if median is not None and maximum else 0
        rows.append(
            f"<tr><td>{escape(period['period'])}</td><td>{period['observations']}</td>"
            f"<td>{period['listings']}</td><td>{formatted}"
            f'<div class="bar" style="width:{percent:.2f}%"></div></td>'
            f"<td>{'—' if index is None else format(index, '.2f')}</td>"
            f"<td>{'Полный' if period['complete'] else 'Ограничен'}</td></tr>"
        )
    currency = escape(data["parameters"]["currency"])
    return (
        "<p>Динамика медианных цен предложения по наблюдаемой выборке. "
        "Длины полос пропорциональны медианам внутри этого документа.</p>"
        "<table><thead><tr><th>Период</th><th>Наблюдения</th><th>Объявления</th>"
        f"<th>Медиана, {currency}</th><th>Индекс</th><th>Охват</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
        + _markup(
            {
                key: data[key]
                for key in ("method", "unknown_date_rows", "conflicting_observations")
            }
        )
    )


def html_document(row):
    doc = row["document"]
    manifest = row["manifest"]
    sections = "".join(
        f'<section><h2>{escape(part["title"])}</h2><p class="status">{STATUS[part["status"]]}</p>'
        + _print_section(part)
        + "</section>"
        for part in doc["sections"]
    )
    stylesheet = """
        @page {size:A4; margin:16mm 15mm 19mm; @bottom-right {
            content: "APELSINAI · " counter(page) " / " counter(pages);
            font: 9pt Arial; color:#4e4944;
        }}
        html {font: 10pt/1.45 Arial, sans-serif; color:#242322; background:#fff}
        body {max-width:175mm; margin:12mm auto; padding:0 6mm; overflow-wrap:anywhere}
        header {border-top:4px solid #a2481b; padding:12px 0; border-bottom:1px solid #c9c4bd}
        h1 {font-size:23pt; line-height:1.15; margin:9px 0}
        h2 {font-size:15pt; color:#843914; margin-top:22px; break-after:avoid}
        p {margin:5px 0; orphans:3; widows:3}
        dl {margin:4px 0 8px}
        dl > div {display:grid; grid-template-columns:minmax(9em,29%) minmax(0,1fr);
          gap:7px; padding:3px 0; border-bottom:1px solid #f0ece6}
        dt {font-weight:bold; color:#4e4944; break-after:avoid}
        dd {margin:0; min-width:0}
        ol {padding-left:20px; margin:4px 0} li {padding:2px 0}
        .status {font-size:9pt; color:#6c5346; margin-bottom:7px; break-after:avoid}
        .metadata {font-size:9pt; color:#4e4944}
        table {width:100%; border-collapse:collapse; font-size:9pt; margin:8px 0 16px}
        th,td {border-bottom:1px solid #d9d2c9; padding:7px 6px; text-align:left}
        th {background:#f3ede7} tr {break-inside:avoid} thead {display:table-header-group}
        .bar {height:4px; background:#a2481b; max-width:100%; margin-top:4px}
        body {-webkit-print-color-adjust:exact; print-color-adjust:exact}
        @media print {body {margin:0;padding:0;max-width:none} a {color:inherit}}
    """
    label = escape(doc["title"])
    identity = _markup(doc.get("identity")) if doc.get("identity") else ""
    return f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{label}</title><style>{stylesheet}</style></head><body><header><strong>APELSINAI · REIP</strong><h1>{label}</h1><p class="metadata">Версия {row["version"]} · сформировано {row["created_at"].isoformat()} · аналитическая дата {doc["as_of"]}</p><p class="metadata">Идентификатор {row["id"]} · SHA-256 {row["sha256"]}</p></header>{identity}{sections}<section><h2>Источники и разрешения</h2>{_markup(manifest)}</section></body></html>'


def _leaf_rows(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _leaf_rows(item, path + "/" + key)
    elif isinstance(value, list):
        for index, item in enumerate(value, start=1):
            yield from _leaf_rows(item, path + "/" + str(index))
    else:
        yield path, value


@router.get("/versions/{version}/export/{format}")
def export(request: Request, version: UUID, format: Literal["json", "csv", "html"]):
    with _metadata(request) as conn:
        row, allowed = _saved(conn, version)
        if not allowed:
            raise _problem(
                403,
                "report_export_restricted",
                "The source permissions do not allow export.",
            )
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        payload = jsonable_encoder(row)
        if format == "html":
            return HTMLResponse(
                html_document(row),
                headers={
                    **headers,
                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'",
                },
            )
        headers["Content-Disposition"] = (
            f'attachment; filename="reip-{version}.{format}"'
        )
        if format == "json":
            return JSONResponse(payload, headers=headers)
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(("Раздел", "Поле", "Значение"))
        for part in payload["document"]["sections"]:
            for path, value in _leaf_rows(part["data"]):
                writer.writerow(
                    (
                        _spreadsheet(part["title"]),
                        _spreadsheet(path),
                        _spreadsheet(value),
                    )
                )
        return Response(
            "\ufeff" + stream.getvalue(), media_type="text/csv", headers=headers
        )
