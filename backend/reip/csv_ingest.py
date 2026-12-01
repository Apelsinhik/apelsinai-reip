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
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from typing import Any

import polars as pl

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
    issue_counts: Counter[str] = field(default_factory=Counter)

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
        return {
            "processed": self.processed,
            "accepted": self.accepted,
            "quarantined": self.quarantined,
            "excluded": self.excluded,
            "duplicates": self.duplicates,
            "warnings": self.warnings,
            "issue_counts": dict(sorted(self.issue_counts.items())),
        }


def _header_key(name: str) -> str:
    return re.sub(r"[\s-]+", "_", name.strip().casefold())


def _suggest_mapping(columns: Sequence[str]) -> dict[str, str]:
    index = {_header_key(name): name for name in columns}
    mapping = {}
    for name, aliases in _ALIASES.items():
        matches = [index[alias] for alias in aliases if alias in index]
        if len(matches) == 1:
            mapping[name] = matches[0]
    return mapping


def validate_mapping(columns: Sequence[str], mapping: Mapping[str, str]) -> None:
    if any(field not in mapping for field in REQUIRED_FIELDS):
        raise CsvError("required_mapping")
    if any(field not in FIELDS for field in mapping):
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


def _normalize(
    columns: Sequence[str],
    row: list[str],
    mapping: Mapping[str, str],
    source_row: int,
    duplicate: bool,
    quality: Quality,
    extend: Callable | None = None,
) -> dict[str, Any]:
    raw = _row_values(columns, row)
    issues = []
    if len(row) != len(columns):
        issues.append(_issue("row_width_mismatch", None, "error"))
    values: dict[str, Any] = dict.fromkeys(FIELDS)
    for name, (minimum, maximum) in _REQUIRED_RANGES.items():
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
        values["category"] = _CATEGORIES.get(category.casefold())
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
    if duplicate:
        issues.append(_issue("exact_duplicate", None, "warning"))
    if any(issue["severity"] == "error" for issue in issues):
        disposition = "quarantined"
    elif duplicate:
        disposition = "excluded"
    else:
        disposition = "accepted"
    quality.observe(disposition, duplicate, issues)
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
    try:
        with closing(_rows(path, encoding, delimiter)) as rows:
            columns = next(rows, [])
            _validate_header(columns)
            if columns != preview_info.get("columns"):
                raise CsvError("changed_header")
            validate_mapping(columns, mapping)
            for ordinal, row in enumerate(rows, start=1):
                if ordinal > MAX_ROWS:
                    raise CsvError("too_many_rows")
                digest = hashlib.sha256(_json(row).encode()).digest()
                duplicate = digest in seen
                seen.add(digest)
                batch.append(
                    _normalize(columns, row, mapping, ordinal, duplicate, quality)
                )
                if len(batch) == batch_size:
                    yield pl.DataFrame(batch, schema=_SCHEMA)
                    batch = []
            if batch or not seen:
                yield pl.DataFrame(batch, schema=_SCHEMA)
    except csv.Error:
        raise CsvError("invalid_csv") from None
    except UnicodeError:
        raise CsvError("unsupported_encoding") from None
    except OSError:
        raise CsvError("input_unavailable") from None
