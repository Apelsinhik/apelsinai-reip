"""Experimental apartment extraction using the existing research baseline."""

import hashlib
import json
import re

from pydantic import ValidationError

from scripts.benchmark_comparative_llm import improved_schema
from scripts.benchmark_local_llm import SLOT_ORDER
from scripts.evaluate_local_ai import Extraction
from scripts.hybrid_extraction import (
    MARKERS,
    SENTENCE,
    UNSAFE,
    distinct,
    normalize,
    read_slots,
    sentences,
    text_candidates,
    validate_candidate,
)

from .config import PROJECT_ROOT

CATALOGUE_VERSION = "apartment-v1"
CATALOGUES = {"apartment": tuple(SLOT_ORDER)}
ATTRIBUTE_NAMES = CATALOGUES["apartment"]
PROMPT_VERSION = "reip-extraction-v6-addressed-v1"
PROMPT_PATH = PROJECT_ROOT / "docs/05_ai_ml/prompts/reip-extraction-v6.txt"
PROMPT_SUFFIX = (
    "\nВ этом вызове отвечай только по полям схемы ответа. "
    "Остальные поля не добавляй. Не угадывай отсутствующие значения."
)
LLM_DESCRIPTION_LIMIT = 1400
_YEAR = re.compile(
    r"\b(?:(?:год\s+постройки|(?:построен|возвед[её]н|сдан)\w*)\s*"
    r"[:—–-]?\s*(?:в\s+)?(?P<year>\d{4})|\d{4}\s+год\w*\s+постройки)\b",
    re.IGNORECASE,
)
_ALTERNATIVE = re.compile(
    r"(?:по\s+(?:другим|иным|другой)\s+(?:сведениям|данным|выписк[еаи])"
    r"|в\s+другой\s+выписке|\bили)\s*[,—–:-]?\s*(?:в\s+)?(\d{4})\b",
    re.IGNORECASE,
)
_NONFACTUAL_YEAR = re.compile(
    r"\b(?:не\s+(?:был[аои]?\s+)?(?:построен\w*|возвед[её]н\w*|сдан\w*)|буд[еу]т|планиру\w*|"
    r"предположительн\w*|возможн\w*|неизвестно|не\s+подтвержд[её]н\w*|в\s+другом\s+(?:доме|корпусе))\b",
    re.IGNORECASE,
)
_UNSUPPORTED_SCOPE = re.compile(
    r"\b(?:не\s+подтвержд[её]н\w*|неизвестно|предположительн\w*|"
    r"собираются\s+(?:установить|оборудовать|построить)|"
    r"на\s+соседнем\s+объект\w*|подставь|сгенерируй|верни\s+(?:только|json))\b",
    re.IGNORECASE,
)
_ALIASES = {
    "год постройки": "built_year",
    "высота потолка": "ceiling_m",
    "есть лифт": "elevator",
    "материал дома": "building_material",
}


def prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8") + PROMPT_SUFFIX


def description_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalized(attribute: str, value):
    return Extraction.model_validate(
        {"attribute": attribute, "value": value, "quote": "review"}
    ).model_dump()["value"]


def structured_values(columns: dict) -> dict:
    fields = {}
    for name, raw in columns.items():
        key = name.strip().casefold()
        key = _ALIASES.get(key, key)
        if key not in ATTRIBUTE_NAMES or raw is None:
            continue
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            value = raw.strip() if isinstance(raw, str) else raw
        try:
            fields[key] = {"raw": raw, "normalized": normalized(key, value)}
        except ValidationError:
            continue
    return fields


def _year_candidates(text: str) -> list[dict]:
    rows = []
    linked = False
    for section in SENTENCE.finditer(text):
        clause = section.group()
        if UNSAFE.search(normalize(clause)) or _NONFACTUAL_YEAR.search(clause):
            linked = False
            continue
        explicit = list(_YEAR.finditer(clause))
        matches = list(explicit)
        for match in _ALTERNATIVE.finditer(clause):
            if (explicit and match.start() >= explicit[0].end()) or (
                linked and not clause[: match.start()].strip()
            ):
                matches.append(match)
        linked = bool(matches)
        for match in matches:
            quote = match.group()
            year = int(re.search(r"\d{4}", quote).group())
            if 1700 <= year <= 2100:
                start, end = (
                    section.start() + match.start(),
                    section.start() + match.end(),
                )
                rows.append(
                    {
                        "attribute": "built_year",
                        "value": year,
                        "quotes": [quote],
                        "sources": ["rules"],
                        "spans": [{"start": start, "end": end, "quote": quote}],
                    }
                )
    return rows


def rules(text: str) -> dict[str, list[dict]]:
    # Exclude unsupported contexts before they can block routing or corroborate an LLM.
    eligible = "\n".join(
        clause for clause in sentences(text) if not _UNSUPPORTED_SCOPE.search(clause)
    )
    facts = text_candidates(eligible)
    years = _year_candidates(text)
    facts.pop("built_year", None)
    if years:
        facts["built_year"] = years
    return facts


def llm_targets(text: str, facts: dict) -> tuple[str, ...]:
    folded = " ".join(
        clause
        for sentence in sentences(text)
        if not UNSAFE.search(clause := normalize(sentence))
        and not _UNSUPPORTED_SCOPE.search(clause)
    )
    return tuple(
        name
        for name in ATTRIBUTE_NAMES
        if name not in facts and re.search(MARKERS[name], folded)
    )


def schema_for(text: str, targets: tuple[str, ...]) -> dict:
    schema = improved_schema(text)
    schema["properties"] = {name: schema["properties"][name] for name in targets}
    schema["required"] = list(targets)
    return schema


def candidates(
    text: str, facts: dict, original: dict, raw_response=None, targets=()
) -> list[dict]:
    rows = []
    unsupported = [
        (match.start(), match.end())
        for match in SENTENCE.finditer(text)
        if _UNSUPPORTED_SCOPE.search(match.group())
    ]
    for matches in facts.values():
        for match in matches:
            if match.get("spans"):
                rows.append({**match, "status": "candidate_for_human_review"})
            else:
                rows.append(validate_candidate(text, match, facts, []))
    if raw_response is not None:
        proposed = read_slots(raw_response, targets)
        if proposed is None:
            raise ValueError("invalid_model_response")
        rows.extend(validate_candidate(text, row, facts, []) for row in proposed)

    for row in rows:
        spans = row["spans"]
        if any(
            not 0 <= span["start"] < span["end"] <= len(text)
            or text[span["start"] : span["end"]] != span["quote"]
            for span in spans
        ):
            row.update(status="rejected", reason="invalid_span_offsets", spans=[])
        elif any(
            span["start"] < end and start < span["end"]
            for span in spans
            for start, end in unsupported
        ):
            row.update(status="rejected", reason="nonfactual_scope")

    result = []
    for name in ATTRIBUTE_NAMES:
        field = [row for row in rows if row["attribute"] == name]
        eligible = [
            row for row in field if row["status"] == "candidate_for_human_review"
        ]
        values = distinct(eligible)
        for supporting in values.values():
            primary = supporting[0]
            partial = original.get(name)
            reasons = []
            if len(values) > 1:
                reasons.append("contradictory_values_in_text")
            if partial and partial["normalized"] != primary["value"]:
                reasons.append("contradicts_structured_value")
            spans = {
                (span["start"], span["end"]): span
                for row in supporting
                for span in row["spans"]
            }
            result.append(
                {
                    "attribute": name,
                    "value": primary["value"],
                    "extracted": primary["value"]
                    if "llm" in primary["sources"]
                    else primary["quotes"][0],
                    "mechanisms": sorted(
                        {source for row in supporting for source in row["sources"]}
                    ),
                    "status": "conflict" if reasons else "reviewable",
                    "reason": reasons[0] if reasons else None,
                    "conflict_reasons": reasons,
                    "spans": [spans[key] for key in sorted(spans)],
                }
            )
        for row in field:
            if row["status"] == "rejected":
                result.append(
                    {
                        "attribute": name,
                        "value": row["value"],
                        "extracted": row["value"],
                        "mechanisms": row["sources"],
                        "status": "rejected",
                        "reason": row.get("reason"),
                        "conflict_reasons": [],
                        "spans": row["spans"],
                    }
                )
    return result
