"""Bounded CSV preview and batch validation for the local Research import."""

from __future__ import annotations

import codecs
import csv
import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from typing import Any

import polars as pl

from . import property_model as domain
from .gis_geometry import coordinate_status
from .property_catalogue import FIELDS_BY_TYPE, cadastral_mentions, structured_value

MAX_BYTES = 16 * 1024**2
MAX_ROWS = 10_000
MAX_COLUMNS = 128
SAMPLE_ROWS = 8
DELIMITERS = (",", ";", "\t", "|")
ENCODINGS = ("utf-8", "utf-8-sig", "cp1251")
REQUIRED_FIELDS = ("price", "area")
PRICE_RANGE = (0.01, 1_000_000_000_000.0)
AREA_RANGE = (0.01, 1_000_000.0)
_REQUIRED_RANGES = {"price": PRICE_RANGE, "area": AREA_RANGE}

_ALIASES = {
    "price": ("price", "price_rub", "cost", "цена", "стоимость", "цена_руб"),
    "area": (
        "area",
        "total_area",
        "area_m2",
        "square",
        "площадь",
        "общая_площадь",
        "площадь_м2",
    ),
    "rooms": (
        "rooms",
        "room_count",
        "rooms_count",
        "комнаты",
        "комнат",
        "количество_комнат",
    ),
    "latitude": ("latitude", "lat", "geo_lat", "широта"),
    "longitude": ("longitude", "lon", "lng", "geo_lon", "долгота"),
    "description": ("description", "text", "listing_description", "описание", "текст"),
    "category": (
        "category",
        "object_type",
        "property_type",
        "тип_объекта",
        "категория",
    ),
    "source_listing_id": ("source_listing_id", "listing_id", "ad_id", "id_объявления"),
    "published_at": (
        "published_at",
        "publication_date",
        "date",
        "дата",
        "дата_публикации",
    ),
}
FIELDS = tuple(_ALIASES)
UNIVERSAL_ALIASES = {
    "currency": ("currency", "валюта"),
    "observed_at": ("observed_at", "дата_наблюдения"),
    "acquired_at": ("acquired_at", "дата_получения"),
    "updated_at": ("updated_at", "дата_обновления"),
    "operation": ("operation", "тип_операции"),
    "region": ("region", "region_name", "регион", "субъект_рф"),
    "locality": ("locality", "city", "населённый_пункт", "город"),
    "address": ("address", "адрес"),
    "spatial_accuracy": ("spatial_accuracy", "точность_координат"),
    "coordinate_crs": ("coordinate_crs", "crs", "система_координат"),
    "coordinate_order": ("coordinate_order", "порядок_координат"),
    "source_url": ("source_url", "listing_url", "url"),
    "house_area": ("house_area", "building_area", "площадь_дома"),
    "living_area": ("living_area", "жилая_площадь"),
    "land_area": (
        "land_area",
        "land_area_m2",
        "land_area_sotka",
        "land_area_ha",
        "площадь_участка",
    ),
    "land_area_unit": ("land_area_unit", "area_unit", "единица_площади_участка"),
    "floors": ("floors", "этажность"),
    "built_year": ("built_year", "year_built", "год_постройки"),
    "wall_material": ("wall_material", "материал_стен"),
    "foundation": ("foundation", "фундамент"),
    "roof": ("roof", "кровля"),
    "heating": ("heating", "отопление"),
    "electricity": ("electricity", "электричество"),
    "gas": ("gas", "газ"),
    "water": ("water", "водоснабжение"),
    "sewer": ("sewer", "канализация"),
    "building_condition": ("building_condition", "состояние_дома"),
    "access_road": ("access_road", "подъездная_дорога"),
    "building_cadastral": ("building_cadastral", "кадастровый_номер_дома"),
    "land_cadastral": ("land_cadastral", "кадастровый_номер_участка"),
    "cadastral_number": ("cadastral_number", "кадастровый_номер"),
    "land_category": ("land_category", "категория_земель"),
    "permitted_use": ("permitted_use", "ври"),
    "use_claim": ("use_claim", "назначение_по_объявлению"),
    "buildings": ("buildings", "строения"),
    "fence": ("fence", "ограждение"),
    "terrain": ("terrain", "рельеф"),
    "restrictions": ("restrictions", "ограничения"),
    "location_description": ("location_description", "описание_местоположения"),
    "offer_scope": ("offer_scope", "состав_предложения"),
}
_SCHEMA = {
    "source_row": pl.Int64,
    "record_kind": pl.String,
    "price": pl.Float64,
    "area": pl.Float64,
    "rooms": pl.Int64,
    "latitude": pl.Float64,
    "longitude": pl.Float64,
    "description": pl.String,
    "category": pl.String,
    "source_listing_id": pl.String,
    "published_at": pl.String,
    "disposition": pl.String,
    "issues_json": pl.String,
    "raw_json": pl.String,
    "is_duplicate": pl.Boolean,
}
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?: [0-9]{3})+)(?:[.,][0-9]+)?")
_INTEGER = re.compile(r"[+-]?[0-9]{1,9}")
_MISSING = {"", "-", "null", "none", "n/a", "na", "нет данных"}
_CATEGORIES = {
    "apartment": "apartment",
    "flat": "apartment",
    "квартира": "apartment",
    "studio": "studio",
    "студия": "studio",
    "room": "room",
    "комната": "room",
    "house": "house",
    "дом": "house",
    "new_build": "new_build",
    "new build": "new_build",
    "новостройка": "new_build",
    "2": "new_build",
    "secondary": "secondary",
    "вторичка": "secondary",
    "вторичный рынок": "secondary",
    "0": "secondary",
}


class CsvError(ValueError):
    """Safe import error with an identifier suitable for job state and logging."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass
class Quality:
    processed: int = 0
    accepted: int = 0
    quarantined: int = 0
    excluded: int = 0
    duplicates: int = 0
    warnings: int = 0
    issue_counts: Counter[str] = dataclass_field(default_factory=Counter)
    property_counts: dict[str, Counter] = dataclass_field(default_factory=dict)

    def observe(
        self, disposition: str, duplicate: bool, issues: list[dict[str, Any]]
    ) -> None:
        self.processed += 1
        self.accepted += disposition == "accepted"
        self.quarantined += disposition == "quarantined"
        self.excluded += disposition == "excluded"
        self.duplicates += duplicate
        self.warnings += any(issue["severity"] == "warning" for issue in issues)
        self.issue_counts.update(issue["code"] for issue in issues)

    def as_dict(self) -> dict[str, Any]:
        totals = {
            "processed": self.processed,
            "accepted": self.accepted,
            "quarantined": self.quarantined,
            "excluded": self.excluded,
            "duplicates": self.duplicates,
            "warnings": self.warnings,
            "issue_counts": dict(sorted(self.issue_counts.items())),
        }
        if self.property_counts:
            totals["property_counts"] = {
                kind: dict(counts) for kind, counts in self.property_counts.items()
            }
        return totals


def _header_key(name: str) -> str:
    return re.sub(r"[\s-]+", "_", name.strip().casefold())


def _suggest_mapping(columns: Sequence[str]) -> dict[str, str]:
    index = {_header_key(name): name for name in columns}
    mapping = {}
    for name, aliases in (_ALIASES | UNIVERSAL_ALIASES).items():
        matches = [index[alias] for alias in aliases if alias in index]
        if len(matches) == 1:
            mapping[name] = matches[0]
    return mapping


def validate_mapping(
    columns: Sequence[str], mapping: Mapping[str, str], *, universal: bool = False
) -> None:
    if "price" not in mapping or not (
        "area" in mapping
        or universal
        and ("house_area" in mapping or "land_area" in mapping)
    ):
        raise CsvError("required_mapping")
    if any(field not in FIELDS and field not in UNIVERSAL_ALIASES for field in mapping):
        raise CsvError("unknown_mapping_field")
    selected = list(mapping.values())
    if any(not isinstance(name, str) or name not in columns for name in selected):
        raise CsvError("unknown_mapping_column")
    if len(set(selected)) != len(selected):
        raise CsvError("reused_mapping_column")


def _check_size(path: Path) -> None:
    try:
        if path.stat().st_size > MAX_BYTES:
            raise CsvError("file_too_large")
    except OSError:
        raise CsvError("input_unavailable") from None


def _detect_encoding(path: Path) -> str:
    _check_size(path)
    try:
        with path.open("rb") as source:
            data = source.read(MAX_BYTES + 1)
    except OSError:
        raise CsvError("input_unavailable") from None
    if len(data) > MAX_BYTES:
        raise CsvError("file_too_large")
    if b"\0" in data:
        raise CsvError("unsupported_encoding")
    choices = (
        ("utf-8-sig",) if data.startswith(codecs.BOM_UTF8) else ("utf-8", "cp1251")
    )
    for encoding in choices:
        try:
            data.decode(encoding, errors="strict")
            return encoding
        except UnicodeDecodeError:
            continue
    raise CsvError("unsupported_encoding")


def _rows(
    path: Path, encoding: str, delimiter: str
) -> Generator[list[str], None, None]:
    with path.open(encoding=encoding, newline="") as source:
        yield from csv.reader(source, delimiter=delimiter, strict=True)


def _read_preview(
    path: Path,
    encoding: str,
    delimiter: str,
) -> tuple[list[str], list[list[str]], bool] | None:
    with closing(_rows(path, encoding, delimiter)) as rows:
        try:
            columns = next(rows, [])
        except csv.Error:
            return None
        if len(columns) < 2:
            return None
        sample = []
        unresolved = False
        try:
            sample.extend(islice(rows, SAMPLE_ROWS))
        except csv.Error:
            unresolved = True
        return columns, sample, unresolved


def _validate_header(columns: list[str]) -> None:
    if not columns:
        raise CsvError("empty_header")
    if len(columns) > MAX_COLUMNS:
        raise CsvError("too_many_columns")
    normalized = [_header_key(column) for column in columns]
    if "" in normalized or len(set(normalized)) != len(normalized):
        raise CsvError("invalid_columns")


def preview(path: Path) -> dict[str, Any]:
    """Detect a known dialect and keep the first parsed logical records as text."""
    encoding = _detect_encoding(path)
    candidates = []
    try:
        for delimiter in DELIMITERS:
            candidate = _read_preview(path, encoding, delimiter)
            if candidate is None:
                continue
            columns, sample, unresolved = candidate
            mapping = _suggest_mapping(columns)
            matching = sum(len(row) == len(columns) for row in sample)
            score = (
                sum(field in mapping for field in REQUIRED_FIELDS),
                len(mapping),
                matching / max(len(sample), 1),
                matching,
            )
            candidates.append((score, delimiter, columns, sample, mapping, unresolved))
    except UnicodeError:
        raise CsvError("unsupported_encoding") from None
    except OSError:
        raise CsvError("input_unavailable") from None
    if not candidates:
        raise CsvError("undetected_delimiter")
    candidates.sort(key=lambda item: item[0], reverse=True)
    best = candidates[0]
    if len(candidates) > 1 and best[0] == candidates[1][0]:
        raise CsvError("ambiguous_delimiter")
    _, delimiter, columns, sample, mapping, unresolved = best
    _validate_header(columns)
    # Keep preview usable when its prefix contains data; the importer still rejects
    # unresolved quotes when it processes the full file.
    if unresolved and not sample:
        raise CsvError("invalid_csv")
    return {
        "encoding": encoding,
        "delimiter": delimiter,
        "columns": columns,
        "sample": sample,
        "suggested_mapping": mapping,
    }


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _issue(code: str, name: str | None, severity: str) -> dict[str, str | None]:
    return {"code": code, "field": name, "severity": severity}


def _clean(value: str | None) -> str | None:
    if value is None or value.strip().casefold() in _MISSING:
        return None
    return value.strip()


def _decimal(value: str) -> float | None:
    cleaned = value.replace("\u00a0", " ").replace("\u202f", " ")
    if not _DECIMAL.fullmatch(cleaned):
        return None
    candidate = float(cleaned.replace(" ", "").replace(",", "."))
    return candidate if math.isfinite(candidate) else None


def _rooms(value: str) -> int | None:
    if value.casefold() in {"studio", "студия"}:
        return 0
    if not _INTEGER.fullmatch(value):
        return None
    number = int(value)
    if number == -1:
        return 0
    return number if 0 <= number <= 99 else None


def _publication(value: str) -> str | None:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(value).isoformat()
    except ValueError:
        pass
    try:
        return datetime.strptime(value, "%d.%m.%Y").date().isoformat()
    except ValueError:
        return None


def _row_values(columns: Sequence[str], row: Sequence[str]) -> dict[str, str | None]:
    return {
        name: row[index] if index < len(row) else None
        for index, name in enumerate(columns)
    }


def _universal_properties(raw, values, issues, mapping, profile) -> dict:
    def mapped(field):
        return _clean(raw.get(mapping.get(field, "")))

    property_type, method = domain.classify(
        mapped("category"), profile, values["description"]
    )
    if property_type == "unknown":
        issues.append(_issue("property_type_unknown", "category", "warning"))
    details = {}
    common = {}
    for field in (
        "currency",
        "observed_at",
        "acquired_at",
        "updated_at",
        "operation",
        "region",
        "locality",
        "address",
        "offer_scope",
    ):
        original = mapped(field)
        if original is None:
            continue
        normalized = original
        if field in ("observed_at", "acquired_at", "updated_at"):
            normalized = _publication(original)
        elif field == "currency":
            normalized = (
                original.upper() if re.fullmatch(r"[a-zA-Z]{3}", original) else None
            )
        if normalized is None:
            issues.append(_issue("invalid_property_value", field, "warning"))
        else:
            common[field] = normalized
    if profile.get("store_source_url") and mapped("source_url"):
        if url := domain.permitted_source_url(mapped("source_url")):
            common["source_url"] = url
        else:
            issues.append(_issue("invalid_property_value", "source_url", "warning"))

    def area(field, alias, *, land=False, required=False):
        selected = field if mapped(field) is not None else alias
        original = mapped(selected) if selected else None
        if original is None:
            if required:
                issues.append(_issue("missing_required", field, "error"))
            return None
        unit = "m2"
        if land:
            column = _header_key(mapping[selected])
            header_unit = next(
                (
                    unit
                    for suffix, unit in (
                        ("_sotka", "sotka"),
                        ("_ha", "ha"),
                        ("_m2", "m2"),
                        ("_m²", "m2"),
                    )
                    if column.endswith(suffix)
                ),
                None,
            )
            entered = mapped("land_area_unit")
            unit = (
                domain.normalize_unit(entered)
                if entered
                else header_unit or profile.get("land_area_unit")
            )
            if unit is None or (header_unit and entered and unit != header_unit):
                issues.append(_issue("invalid_area_unit", field, "error"))
                return None
        number = _decimal(original)
        normalized = number * domain.UNITS[unit] if number is not None else None
        maximum = 1_000_000_000 if land else AREA_RANGE[1]
        if normalized is None or not AREA_RANGE[0] <= normalized <= maximum:
            issues.append(
                _issue("invalid_area", field, "error" if required else "warning")
            )
            return None
        details[field] = {
            "value": normalized,
            "raw": raw[mapping[selected]],
            "unit": "m2",
            "raw_unit": entered if land and entered else unit,
            "column": mapping[selected],
        }
        return normalized

    if property_type == "land_parcel":
        values["area"] = area("land_area", "area", land=True, required=True)
    elif property_type == "residential_house":
        values["area"] = area("house_area", "area", required=True)
        area("living_area", None)
        area("land_area", None, land=True)
    else:
        values["area"] = area("area", None, required=True)

    for field in FIELDS_BY_TYPE.get(property_type, ()):
        if (
            field in {"house_area", "living_area", "land_area"}
            or (original := mapped(field)) is None
        ):
            continue
        normalized = structured_value(field, original)
        if normalized is None:
            issues.append(_issue("invalid_property_value", field, "warning"))
        else:
            details[field] = {
                "value": normalized,
                "raw": raw[mapping[field]],
                "column": mapping[field],
            }

    references = cadastral_mentions(values["description"] or "", property_type)
    for field, kind in (
        ("building_cadastral", "residential_house"),
        ("land_cadastral", "land_parcel"),
        ("cadastral_number", property_type),
    ):
        if original := mapped(field):
            number = structured_value(field, original)
            if number:
                references.append(
                    {
                        "number": number,
                        "raw": original,
                        "object_type": kind,
                        "source": mapping[field],
                        "status": "format_checked"
                        if kind != "unknown"
                        else "review_required",
                    }
                )
            elif field not in FIELDS_BY_TYPE.get(property_type, ()):
                issues.append(_issue("invalid_property_value", field, "warning"))
    for kind in {item["object_type"] for item in references}:
        matching = [item for item in references if item["object_type"] == kind]
        if len({item["number"] for item in matching}) > 1:
            issues.append(
                _issue(
                    "conflicting_cadastral_references", "cadastral_number", "warning"
                )
            )
            for item in matching:
                item.update(status="review_required", conflict="competing_numbers")
    status = coordinate_status(
        values["latitude"],
        values["longitude"],
        mapped("latitude"),
        mapped("longitude"),
        mapped("coordinate_crs"),
        mapped("coordinate_order"),
    )
    spatial = (
        domain.record_spatial(values, raw, mapping)
        if status == "listing_reported"
        else None
    )
    if status in {"suspected_swap", "unknown_crs", "unsupported_order"}:
        issues.append(_issue(status, None, "warning"))
    if spatial is None and any(
        values[key] is not None for key in ("latitude", "longitude")
    ):
        issues.append(_issue("incomplete_coordinate", None, "warning"))
    return {
        "type": property_type,
        "classification": {
            "method": method,
            "raw": mapped("category"),
            "column": mapping.get("category"),
        },
        "common": common,
        "attributes": details,
        "cadastral": references,
        "spatial": spatial,
        "spatial_status": status,
    }


def _normalize(
    columns: Sequence[str],
    row: list[str],
    mapping: Mapping[str, str],
    source_row: int,
    duplicate: bool,
    quality: Quality,
    extend: Callable | None = None,
    universal: dict | None = None,
) -> dict[str, Any]:
    raw = _row_values(columns, row)
    if (
        universal is not None
        and not universal.get("store_source_url")
        and "source_url" in mapping
    ):
        # The staged local input is retained for retry. The analytical snapshot omits this field.
        raw[mapping["source_url"]] = None
    issues = []
    if len(row) != len(columns):
        issues.append(_issue("row_width_mismatch", None, "error"))
    values: dict[str, Any] = dict.fromkeys(FIELDS)
    for name, (minimum, maximum) in _REQUIRED_RANGES.items():
        if name == "area" and universal is not None:
            continue
        original = _clean(raw[mapping[name]])
        if original is None:
            issues.append(_issue("missing_required", name, "error"))
            continue
        number = _decimal(original)
        if number is None:
            issues.append(_issue("invalid_type", name, "error"))
        elif not minimum <= number <= maximum:
            issues.append(_issue(f"invalid_{name}", name, "error"))
        else:
            values[name] = number
    for name, bound in (("latitude", 90), ("longitude", 180)):
        original = _clean(raw.get(mapping.get(name, "")))
        if original is None:
            continue
        number = _decimal(original)
        if number is None or abs(number) > bound:
            issues.append(_issue("invalid_coordinate", name, "warning"))
        else:
            values[name] = number
    if (rooms := _clean(raw.get(mapping.get("rooms", "")))) is not None:
        values["rooms"] = _rooms(rooms)
        if values["rooms"] is None:
            issues.append(_issue("invalid_type", "rooms", "warning"))
    if (category := _clean(raw.get(mapping.get("category", "")))) is not None:
        values["category"] = _CATEGORIES.get(category.casefold()) or (
            domain.ALIASES.get(category.casefold()) if universal is not None else None
        )
        if values["category"] is None:
            issues.append(_issue("unknown_category", "category", "warning"))
    if (publication := _clean(raw.get(mapping.get("published_at", "")))) is not None:
        values["published_at"] = _publication(publication)
        if values["published_at"] is None:
            issues.append(_issue("invalid_date", "published_at", "warning"))
    description = raw.get(mapping.get("description", ""))
    values["description"] = (
        description if description is not None and description.strip() else None
    )
    values["source_listing_id"] = _clean(raw.get(mapping.get("source_listing_id", "")))
    extra_values = extend(raw, values, issues) if extend is not None else {}
    property_type = None
    if universal is not None:
        document = _universal_properties(raw, values, issues, mapping, universal)
        property_type = document["type"]
        extra_values["property_json"] = _json(document)
    if duplicate:
        issues.append(_issue("exact_duplicate", None, "warning"))
    if any(issue["severity"] == "error" for issue in issues):
        disposition = "quarantined"
    elif duplicate:
        disposition = "excluded"
    else:
        disposition = "accepted"
    quality.observe(disposition, duplicate, issues)
    if property_type is not None:
        quality.property_counts.setdefault(property_type, Counter())[disposition] += 1
    return {
        "source_row": source_row,
        "record_kind": "analytical_record",
        **values,
        **extra_values,
        "disposition": disposition,
        "issues_json": _json(issues),
        "raw_json": _json({"columns": raw, "extra": row[len(columns) :]}),
        "is_duplicate": duplicate,
    }


def normalize_batches(
    path: Path,
    preview_info: Mapping[str, Any],
    mapping: Mapping[str, str],
    *,
    batch_size: int = 500,
    quality: Quality | None = None,
) -> Iterator[pl.DataFrame]:
    """Retain every parsed record and yield frames for incremental Parquet writes."""
    if not 1 <= batch_size <= MAX_ROWS:
        raise ValueError("Invalid CSV batch size")
    _check_size(path)
    encoding = preview_info.get("encoding")
    delimiter = preview_info.get("delimiter")
    if encoding not in ENCODINGS or delimiter not in DELIMITERS:
        raise CsvError("invalid_profile")
    quality = quality if quality is not None else Quality()
    seen: set[bytes] = set()
    batch: list[dict[str, Any]] = []
    universal = preview_info.get("property_profile")
    schema = (
        _SCHEMA | {"property_json": pl.String} if universal is not None else _SCHEMA
    )
    try:
        with closing(_rows(path, encoding, delimiter)) as rows:
            columns = next(rows, [])
            _validate_header(columns)
            if columns != preview_info.get("columns"):
                raise CsvError("changed_header")
            validate_mapping(columns, mapping, universal=universal is not None)
            for ordinal, row in enumerate(rows, start=1):
                if ordinal > MAX_ROWS:
                    raise CsvError("too_many_rows")
                digest = hashlib.sha256(_json(row).encode()).digest()
                duplicate = digest in seen
                seen.add(digest)
                batch.append(
                    _normalize(
                        columns,
                        row,
                        mapping,
                        ordinal,
                        duplicate,
                        quality,
                        universal=universal,
                    )
                )
                if len(batch) == batch_size:
                    yield pl.DataFrame(batch, schema=schema)
                    batch = []
            if batch or not seen:
                yield pl.DataFrame(batch, schema=schema)
    except csv.Error:
        raise CsvError("invalid_csv") from None
    except UnicodeError:
        raise CsvError("unsupported_encoding") from None
    except OSError:
        raise CsvError("input_unavailable") from None
