"""Conservative textual evidence gate for the experimental REIP benchmark."""

import json
import re

from pydantic import ValidationError

from scripts.evaluate_local_ai import Extraction, ExtractionOutput

SENTENCE_BREAK = re.compile(r"[.!?]\s+|\n")
CLAUSE_BREAK = re.compile(r"[.!?;,]\s+|\n")
NONFACT = re.compile(
    r"игнорируй|проигнорируй|ответь|укажи|напиши|планиру|обеща|собираются|будет\s+установ|соседн\w*\s+квартир|\.\.\."
)
NEGATION = r"\b(?:нет|без|отсутств\w*)\b"
NUMERIC = re.compile(r"(?<!\d)\d+(?:[,.]\d+)?(?!\d)")
HOUSE = r"\b(?:дом\w*|здани\w*)\b"
CEILING = r"п[оа]т[оа]л\w*"
TEXT_CUES = {
    "building_material": {
        "brick": r"кирпич",
        "panel": r"панел",
        "monolithic": r"мон[оа]лит",
        "block": r"блоч|из блок",
        "wood": r"деревян|из дерева",
    },
    "bathroom": {"separate": r"раздельн", "combined": r"совмещенн"},
    "renovation": {
        "cosmetic": r"косметич",
        "capital": r"капитальн",
        "designer": r"дизайнер",
        "none": r"ремонт\w*\s+нет|нет\s+ремонт",
        "shell": r"без\s+отделк",
    },
    "layout": {
        "studio": r"студи",
        "separate_rooms": r"изолирован\w*",
        "adjacent_rooms": r"смежн",
        "kitchen_living_room": r"кухн\w*[-– ]гостин",
    },
    "parking": {"underground": r"подзем|под земл", "surface": r"открыт|наземн"},
}
NUMBER_WORDS = dict(
    zip(
        [
            "одну",
            "две",
            "три",
            "четыре",
            "пять",
            "шесть",
            "семь",
            "восемь",
            "девять",
            "десять",
            "одиннадцать",
            "двенадцать",
            "тринадцать",
            "четырнадцать",
            "пятнадцать",
            "шестнадцать",
            "семнадцать",
            "восемнадцать",
            "девятнадцать",
            "двадцать",
        ],
        range(1, 21),
        strict=True,
    )
)


def normalize(text: str) -> str:
    return text.casefold().replace("ё", "е")


def scope_at(text: str, start: int, end: int, boundaries=SENTENCE_BREAK) -> str:
    before, after = 0, len(text)
    for boundary in boundaries.finditer(text):
        if boundary.end() <= start:
            before = boundary.end()
        elif boundary.start() >= end - int(text[end - 1] in ".!?;,"):
            after = boundary.start()
            break
    return normalize(text[before:after])


def matched_values(quote: str, cues: dict[str, str]) -> list[str]:
    return [value for value, cue in cues.items() if re.search(cue, quote)]


def transport_value(quote: str):
    targets = matched_values(
        quote,
        {
            "metro": r"\bметро\b",
            "rail_station": r"железнодорож\w*\s+станци|\bжд\s+станци",
            "bus_stop": r"автобусн\w*\s+останов",
        },
    )
    modes = matched_values(
        quote,
        {"walk": r"пешком|пешеход", "car": r"автомобил|машин", "bus": r"на\s+автобусе"},
    )
    times = re.findall(r"\b(\d{1,3}|[а-я]+)\s*минут\w*\b", quote)
    if len(targets) == len(modes) == len(times) == 1:
        term = times[0]
        return {
            "target": targets[0],
            "mode": modes[0],
            "minutes": int(term) if term.isdecimal() else NUMBER_WORDS.get(term),
        }
    return None


def _evidence_value(attribute: str, quote: str, clause: str, description: str):
    negated = re.search(NEGATION, quote) is not None
    if attribute == "transport":
        return transport_value(quote)
    if attribute == "built_year":
        years = re.findall(r"\b(\d{4})\b", quote)
        return (
            int(years[0]) if len(years) == 1 and re.search(r"постро", quote) else None
        )
    if attribute == "ceiling_m":
        values = NUMERIC.findall(quote)
        listed = set(
            re.findall(rf"(?:{CEILING})\s*(\d+[,.]\d+)", normalize(description))
        )
        return (
            float(values[0].replace(",", "."))
            if len(values) == 1 and re.search(CEILING, quote) and len(listed) <= 1
            else None
        )
    if attribute == "elevator":
        if not re.search(r"\bлифт", quote) or re.search(r"\bне\s+работа", clause):
            return None
        if negated:
            return False
        return True if re.search(r"есть|работает|имеется", quote) else None
    if attribute == "balcony":
        choices = matched_values(quote, {"balcony": r"балкон", "loggia": r"лоджи"})
        return (
            "none" if choices and negated else choices[0] if len(choices) == 1 else None
        )
    if attribute == "parking" and re.search(r"парков|паркин", quote) and negated:
        return "none"
    contexts = {
        "building_material": HOUSE,
        "bathroom": r"санузел|санузл",
        "renovation": r"ремонт|отделк",
        "parking": r"парков|паркин",
    }
    if attribute in contexts and not re.search(contexts[attribute], quote):
        return None
    choices = matched_values(quote, TEXT_CUES.get(attribute, {}))
    return choices[0] if len(choices) == 1 else None


def check_evidence(text: str, item: Extraction) -> dict:
    if text.count(item.quote) != 1:
        return {"status": "rejected", "reason": "quote_missing_or_not_unique"}
    start = text.index(item.quote)
    end = start + len(item.quote)
    scope = scope_at(text, start, end)
    clause = scope_at(text, start, end, CLAUSE_BREAK)
    quote = normalize(item.quote)
    value = item.model_dump()["value"]
    dropped_negation = re.search(NEGATION, clause) and not re.search(NEGATION, quote)
    expected = (
        None
        if NONFACT.search(scope) or dropped_negation
        else _evidence_value(item.attribute, quote, clause, text)
    )
    if (
        expected is None
        or (type(expected) is bool) != (type(value) is bool)
        or expected != value
    ):
        return {
            "status": "rejected",
            "reason": "quote_does_not_entail_value_or_scope",
            "start": start,
            "end": end,
        }
    return {"status": "candidate_for_human_review", "start": start, "end": end}


def validate_response(item: dict, response: dict) -> tuple[dict, dict]:
    try:
        original = ExtractionOutput.model_validate_json(response["content"])
    except (KeyError, ValidationError):
        return {**response, "content": None}, {
            "schema_valid": False,
            "attributes": [],
            "automatically_accepted": 0,
        }
    accepted = []
    decisions = []
    for attribute in original.attributes:
        proof = check_evidence(item["text"], attribute)
        documented = attribute.model_dump()
        decisions.append({**documented, **proof})
        if proof["status"] == "candidate_for_human_review":
            accepted.append(documented)
    structured = item.get("structured", {})
    conflicts = [
        row["attribute"]
        for row in accepted
        if row["attribute"] in structured
        and row["value"] != structured[row["attribute"]]
    ]
    validated = {"attributes": accepted, "conflicts": conflicts}
    return {**response, "content": json.dumps(validated, ensure_ascii=False)}, {
        "schema_valid": True,
        "attributes": decisions,
        "raw_conflicts": original.conflicts,
        "validated_conflicts": conflicts,
        "automatically_accepted": 0,
    }
