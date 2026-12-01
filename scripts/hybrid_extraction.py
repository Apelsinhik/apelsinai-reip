"""Experimental text-only extraction, evidence checking and routing for REIP."""

import json
import re
from collections import defaultdict

from pydantic import ValidationError

from scripts.evaluate_local_ai import Extraction
from scripts.validate_llm_evidence import check_evidence, normalize, transport_value

SENTENCE = re.compile(r"[^\n;]+?(?:[!?](?=\s|$)|\.(?=\s+[А-ЯЁ«]|$)|[;\n]|$)")
WORDS = re.compile(r"\S+")
PROOF_CONNECTOR = re.compile(
    r"[\s,.—–:;()«»]*(?:(?:и|а)\s+)?[\s,.—–:;()«»]*", re.IGNORECASE
)
UNSAFE = re.compile(
    r"обеща\w*|планиру\w*|в планах|планах застройщика|буд(?:ет|ут) (?:установ|монтир|стро|сдел)|"
    r"через \w+ (?:год|лет)|игнорир\w*|проигнорир\w*|ответь|напиши|укажи|выведи|"
    r"инструкци\w* (?:для|систем)|системн\w* (?:промпт|сообщен)|соседн\w* (?:квартир|дом)|"
    r"друг\w* (?:квартир|дом)|по соседству|для другого корпуса"
)
AMBIGUOUS = re.compile(
    r"возможно|неизвестно|не уточн\w*|не удалось уточнить|нужно уточнить|вопрос открыт|"
    r"предположительно|вроде бы|то ли|данные расходятся|по разным данным|или\s+(?:балкон|лоджи|кирпич|панел)"
)
NEG = r"(?:нет|отсутств\w+|не предусмотрен\w*|без)"

# Match a noun and its value together. Table order is irrelevant to distinct facts.
PATTERNS = {
    "building_material": {
        value: rf"(?:{adjective}\s+(?:жилой\s+)?дом\w*|(?:жилой\s+)?дом\w*\s*[-—:]?\s*(?:целиком\s+)?(?:{material}))"
        for value, adjective, material in (
            ("brick", r"кирпичн\w*", r"кирпичн\w*|из\s+(?:красного\s+)?кирпича"),
            ("panel", r"панельн\w*", r"панельн\w*|из\s+панел\w*"),
            ("monolithic", r"мон[оа]литн\w*", r"мон[оа]литн\w*|из\s+монолита"),
            ("block", r"блочн\w*", r"блочн\w*|из\s+(?:бетонных\s+)?блоков"),
            ("wood", r"деревянн\w*", r"деревянн\w*|из\s+дерева"),
        )
    },
    "renovation": {
        "cosmetic": r"косметич\w*\s+ремонт\w*|ремонт\w*\s*[-—:]?\s*косметич\w*",
        "capital": r"капитальн\w*\s+ремонт\w*|ремонт\w*\s*[-—:]?\s*капитальн\w*|капремонт\w*",
        "designer": r"дизайнерск\w*\s+ремонт\w*|ремонт\w*\s+по\s+дизайнерск\w*\s+проект\w*",
        "none": rf"{NEG}\s+(?:готового\s+)?ремонт\w*|(?:готового\s+)?ремонт\w*\s+{NEG}",
        "shell": r"без\s+(?:чистовой\s+)?отделк\w*",
    },
    "bathroom": {
        "separate": r"раздельн\w*\s+сануз\w*|сануз\w*\s*[-—:]?\s*раздельн\w*|ванная\s+и\s+туалет\s+отдельно",
        "combined": r"совмещ[её]н\w*\s+сануз\w*|сануз\w*\s*[-—:]?\s*совмещ[её]н\w*|ванная\s+и\s+туалет\s+вместе",
    },
    "layout": {
        "studio": r"квартир\w*[-– ]студи\w*|^студи[яю]\b",
        "separate_rooms": r"изолирован\w*\s+комнат\w*|комнат\w*\s*[-—:]?\s*изолирован\w*|комнат\w*\s+непроходн\w*",
        "adjacent_rooms": r"смежн\w*\s+комнат\w*|комнат\w*\s*[-—:]?\s*смежн\w*|одна комнат\w* проходная",
        "kitchen_living_room": r"кухн\w*[-–— ]гостин\w*|кухн\w*\s+объединен\w*\s+с\s+гостин\w*",
    },
    "elevator": {
        False: rf"{NEG}\s+(?:пассажирск\w*\s+)?лифт\w*|лифт\w*\s+(?:в\s+доме\s+)?{NEG}",
        True: r"(?:есть|работает|имеется)\s+(?:пассажирск\w*\s+)?лифт\w*|лифт\w*\s+(?:есть|работает|имеется)",
    },
    "parking": {
        "underground": r"подземн\w*\s+(?:паркинг|парковк)\w*|(?:паркинг|парковк)\w*\s+под\s+земл[её]й",
        "surface": r"(?:наземн\w*|открыт\w*)\s+(?:паркинг|парковк)\w*|(?:паркинг|парковк)\w*\s*[-—:]?\s*(?:наземн\w*|открыт\w*)",
        "none": rf"{NEG}\s+(?:паркинг\w*|парков\w*(?:\s+мест\w*)?)|(?:паркинг\w*|парков\w*(?:\s+мест\w*)?)\s+{NEG}",
    },
}
BALCONY = r"(?:балкон\w*|лоджи\w*)"
BALCONY_NEG = re.compile(
    rf"{NEG}\s+{BALCONY}|{BALCONY}(?:\s+и\s+{BALCONY})?\s+(?:тоже\s+)?{NEG}"
)
BALCONY_POS = re.compile(
    rf"(?:есть|имеется|предусмотрен\w*|с)\s+(?:(?:застекл\w*|остекл\w*|больш\w*)\s+)?{BALCONY}|{BALCONY}\s+(?:есть|имеется|застекл\w*|остекл\w*)"
)
YEAR = re.compile(
    r"(?:(?:дом\s+)?(?:построен\w*|возведен\w*|сдан\w*)\s+(?:в\s+)?(?P<later>\d{4})\s*(?:году|года|г\.)?|(?P<earlier>\d{4})\s+год\w*\s+постройки)"
)
CEILING = re.compile(
    r"(?:высота\s+)?п[оа]т[оа]л\w*\s*[-—:]?\s*(?P<number>\d{1,3}(?:[,.]\d{1,2})?)\s*(?P<unit>сантиметр\w*|см|метр\w*|м)(?![а-я²\d])"
)
TRANSPORT = re.compile(r"метро|железнодорож|автобусн\w*\s+останов|\bжд\b")
MARKERS = {
    "building_material": r"кирпич|панел|мон[оа]лит|блоч|блоков|деревян|из дерева",
    "built_year": r"постро|возвед|сдан|сдач",
    "ceiling_m": r"п[оа]т[оа]л",
    "renovation": r"ремонт|отделк",
    "bathroom": r"сануз|туалет|ванн",
    "layout": r"студи|комнат\w*\s+(?:смеж|изолир|проход|непроход)|(?:смеж|изолир)\w*\s+комнат|кухн\w*[-— ]гостин|планиров",
    "elevator": r"\bлифт",
    "parking": r"парков|паркин",
    "balcony": BALCONY,
    "transport": TRANSPORT.pattern,
}


def sentences(source: str):
    for match in SENTENCE.finditer(source):
        text = match.group().strip(" \t\r\n.!?;")
        if text:
            yield text


def read_slots(content: str | None, fields: tuple[str, ...]) -> list[dict] | None:
    """Validate v6 structure and types before interpreting the proof."""
    try:
        obj = json.loads(content)
        if not isinstance(obj, dict) or set(obj) != set(fields):
            return None
        candidates = []
        for name in fields:
            slot = obj[name]
            if slot is None:
                continue
            if not isinstance(slot, dict) or set(slot) != {"value", "evidence"}:
                return None
            quotes = slot["evidence"]
            if (
                not isinstance(quotes, list)
                or not 1 <= len(quotes) <= 2
                or any(not isinstance(q, str) or not 1 <= len(q) <= 300 for q in quotes)
            ):
                return None
            typed = Extraction.model_validate(
                {"attribute": name, "value": slot["value"], "quote": quotes[0]}
            )
            candidates.append(
                {
                    "attribute": name,
                    "value": typed.model_dump()["value"],
                    "quotes": quotes,
                    "sources": ["llm"],
                }
            )
        return candidates
    except (TypeError, ValueError, ValidationError):
        return None


def as_scoring_row(candidates: list[dict] | None, conflicts: list[str]) -> dict:
    if candidates is None:
        return {"content": None}
    attrs = [
        {
            "attribute": row["attribute"],
            "value": row["value"],
            "quote": row["quotes"][0],
        }
        for row in candidates
    ]
    return {
        "content": json.dumps(
            {"attributes": attrs, "conflicts": conflicts}, ensure_ascii=False
        )
    }


def _match_static(folded, record):
    for attribute, options in PATTERNS.items():
        for value, pattern in options.items():
            for match in re.finditer(rf"\b(?:{pattern})\b", folded):
                if (
                    attribute == "elevator"
                    and value is True
                    and re.search(r"\bне\s+работа", folded)
                ):
                    continue
                if value not in {False, "none", "shell"} and re.search(
                    rf"\b{NEG}\s*$", folded[: match.start()]
                ):
                    continue
                record(attribute, value, match.start(), match.end())


def _match_numeric(folded, record):
    for match in YEAR.finditer(folded):
        year = int(match["later"] or match["earlier"])
        if 1700 <= year <= 2100:
            record("built_year", year, match.start(), match.end())
    for match in CEILING.finditer(folded):
        value = float(match["number"].replace(",", "."))
        if match["unit"].startswith(("см", "сантиметр")):
            value /= 100
        if 1.5 <= value <= 8:
            record("ceiling_m", value, match.start(), match.end())


def _match_balconies(folded, record):
    negative = list(BALCONY_NEG.finditer(folded))
    if negative:
        record("balcony", "none", negative[0].start(), negative[-1].end())
    for match in BALCONY_POS.finditer(folded):
        if any(match.start() < n.end() and n.start() < match.end() for n in negative):
            continue
        record(
            "balcony",
            "loggia" if "лоджи" in match.group() else "balcony",
            match.start(),
            match.end(),
        )


def text_candidates(text: str) -> dict[str, list[dict]]:
    """Collect context-bound matches. Contradictory meanings are kept for adjudication."""
    result = defaultdict(list)
    for sentence in sentences(text):
        folded = normalize(sentence)
        if UNSAFE.search(folded) or AMBIGUOUS.search(folded):
            continue

        def record(attribute, value, start, end, source=sentence):
            quote = source[start:end]
            if quote and len(quote) <= 300:
                result[attribute].append(
                    {
                        "attribute": attribute,
                        "value": value,
                        "quotes": [quote],
                        "sources": ["rules"],
                    }
                )

        _match_static(folded, record)
        _match_numeric(folded, record)
        _match_balconies(folded, record)
        if TRANSPORT.search(folded):
            value = transport_value(folded)
            if value and value["minutes"] is not None and 1 <= value["minutes"] <= 180:
                record("transport", value, 0, len(sentence))
    return dict(result)


def distinct(rows: list[dict]) -> dict[str, list[dict]]:
    values = defaultdict(list)
    for row in rows:
        values[json.dumps(row["value"], sort_keys=True)].append(row)
    return values


def rule_output(facts: dict[str, list[dict]]) -> tuple[list[dict], list[str]]:
    rows, conflicts = [], []
    for attribute, candidates in sorted(facts.items()):
        values = distinct(candidates)
        if len(values) > 1:
            conflicts.append(attribute)
        else:
            rows.append(candidates[0])
    return rows, conflicts


def proof_spans(text: str, quotes: list[str]) -> list[dict] | None:
    if len(quotes) != len(set(quotes)) or any(text.count(q) != 1 for q in quotes):
        return None
    spans = []
    for quote in quotes:
        start = text.index(quote)
        spans.append({"start": start, "end": start + len(quote), "quote": quote})
    return sorted(spans, key=lambda row: row["start"])


def proof_windows(text: str, spans: list[dict]) -> list[str]:
    windows = [span["quote"] for span in spans]
    if len(spans) == 2:
        left, right = spans
        if right["start"] >= left["end"] and PROOF_CONNECTOR.fullmatch(
            text[left["end"] : right["start"]]
        ):
            windows.append(text[left["start"] : right["end"]])
    return windows


def validate_candidate(
    text: str, row: dict, facts: dict, internal_conflicts: list[str]
) -> dict:
    attribute = row["attribute"]
    spans = proof_spans(text, row["quotes"])
    decision = {**row, "spans": spans or [], "status": "rejected"}
    if spans is None:
        return {**decision, "reason": "missing_or_nonunique_span"}
    if attribute in internal_conflicts:
        return {**decision, "reason": "contradictory_values_in_text"}
    windows = proof_windows(text, spans)
    affected = [
        sentence
        for sentence in sentences(text)
        if any(span["quote"] in sentence or sentence in span["quote"] for span in spans)
    ]
    if any(
        UNSAFE.search(normalize(s)) or AMBIGUOUS.search(normalize(s)) for s in affected
    ):
        return {**decision, "reason": "nonfactual_scope"}
    expected = facts.get(attribute, [])
    for fact in expected:
        if fact["value"] == row["value"] and all(
            any(quote in window for window in windows) for quote in fact["quotes"]
        ):
            return {**decision, "status": "candidate_for_human_review"}
    # The common validator also understands forms outside the extraction dictionary.
    # Require a complete balcony assertion, since a bare noun cannot support presence.
    if attribute != "balcony" and not expected:
        for window in windows:
            if len(window) > 300:
                continue
            folded = normalize(window)
            if (
                attribute == "bathroom"
                and row["value"] == "separate"
                and re.search(
                    r"(?:оба помещени\w*|обе зоны)\s+раздельн\w*.*(?:ванн\w*\s+и\s+туалет\w*|туалет\w*\s+и\s+ванн\w*)",
                    folded,
                )
            ):
                return {**decision, "status": "candidate_for_human_review"}
            proposed = Extraction.model_validate(
                {"attribute": attribute, "value": row["value"], "quote": window}
            )
            if check_evidence(text, proposed)["status"] == "candidate_for_human_review":
                return {**decision, "status": "candidate_for_human_review"}
    return {**decision, "reason": "span_does_not_support_value"}


def routing_reason(
    text: str, rows: list[dict], internal_conflicts: list[str]
) -> str | None:
    folded = normalize(text)
    if internal_conflicts or UNSAFE.search(folded) or AMBIGUOUS.search(folded):
        return "complex_scope_or_conflict"
    covered = {row["attribute"] for row in rows}
    if any(
        name not in covered and re.search(pattern, folded)
        for name, pattern in MARKERS.items()
    ):
        return "unresolved_attribute_mention"
    return None


def merge(rules: list[dict], llm: list[dict]) -> tuple[list[dict], list[dict]]:
    by_attr = defaultdict(list)
    for row in [*rules, *llm]:
        by_attr[row["attribute"]].append(row)
    merged, disputed = [], []
    for attribute, rows in sorted(by_attr.items()):
        if len(distinct(rows)) > 1:
            disputed.append({"attribute": attribute, "candidates": rows})
            continue
        primary = rows[0]
        merged.append(
            {
                **primary,
                "sources": sorted(
                    {source for row in rows for source in row["sources"]}
                ),
                "supporting_candidates": rows,
            }
        )
    return merged, disputed


def structured_conflicts(rows: list[dict], structured: dict) -> list[str]:
    return sorted(
        row["attribute"]
        for row in rows
        if row["attribute"] in structured
        and row["value"] != structured[row["attribute"]]
    )
