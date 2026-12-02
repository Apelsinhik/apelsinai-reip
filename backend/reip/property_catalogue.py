"""Property-specific field definitions and conservative cadastral references."""

import re

CATALOGUE_VERSION = "property-v1"
UTILITY_STATES = ("connected", "available", "boundary", "planned", "absent", "unknown")
UTILITIES = ("electricity", "gas", "water", "sewer")
_BUILDING = (
    "house_area",
    "living_area",
    "land_area",
    "floors",
    "rooms",
    "built_year",
    "wall_material",
    "foundation",
    "roof",
    "heating",
    "building_condition",
    "access_road",
    "building_cadastral",
    "land_cadastral",
    *UTILITIES,
)
_LAND = (
    "land_area",
    "cadastral_number",
    "land_cadastral",
    "land_category",
    "permitted_use",
    "use_claim",
    "buildings",
    "access_road",
    "fence",
    "terrain",
    "restrictions",
    "location_description",
    *UTILITIES,
)
FIELDS_BY_TYPE = {"residential_house": _BUILDING, "land_parcel": _LAND}
_AREAS = {"house_area", "living_area", "land_area"}
_COUNTS = {"floors": (1, 100), "built_year": (1700, 2100), "rooms": (0, 99)}
_CADASTRAL = {"cadastral_number", "building_cadastral", "land_cadastral"}
_CAD_PATTERN = r"(?<![\d:])([0-9]{1,2})\s*:\s*([0-9]{1,2})\s*:\s*([0-9]{6,7})\s*:\s*([0-9]{1,12})(?![\d:])"
_CAD = re.compile(_CAD_PATTERN)
_UTILITY_ALIASES = {
    "подключено": "connected",
    "подключен": "connected",
    "подключено к дому": "connected",
    "доступно": "available",
    "доступно для подключения": "available",
    "возможно подключение": "available",
    "по границе": "boundary",
    "по границе участка": "boundary",
    "на границе": "boundary",
    "планируется": "planned",
    "отсутствует": "absent",
    "нет": "absent",
    "не определено": "unknown",
}
WALL_MATERIALS = {
    "brick": "brick",
    "кирпич": "brick",
    "кирпичный": "brick",
    "дерево": "wood",
    "wood": "wood",
    "деревянный": "wood",
    "газобетон": "aerated_concrete",
    "aerated_concrete": "aerated_concrete",
    "каркас": "frame",
    "frame": "frame",
    "каркасный": "frame",
    "блок": "block",
    "block": "block",
}
RULE_FIELDS = {
    "house_area",
    "land_area",
    "built_year",
    "wall_material",
    "access_road",
    "cadastral_number",
    "building_cadastral",
    "land_cadastral",
    *UTILITIES,
}


def definitions(apartment: tuple[str, ...]) -> list[dict]:
    return [
        {
            "id": f"{kind}.{field}",
            "property_type": kind,
            "attribute": field,
            "data_type": "number"
            if field in _AREAS
            else "integer"
            if field in _COUNTS
            else "string",
            "unit": "m2"
            if field in _AREAS
            else "year"
            if field == "built_year"
            else None,
            "allowed_values": list(UTILITY_STATES)
            if field in UTILITIES
            else sorted(set(WALL_MATERIALS.values()))
            if field == "wall_material"
            else [],
            "validation": list(_COUNTS[field])
            if field in _COUNTS
            else "positive_area"
            if field in _AREAS
            else "cadastral_format"
            if field in _CADASTRAL
            else "nonempty_bounded_value",
            "normalization": "m2_sotka_hectare_to_m2"
            if field == "land_area"
            else "canonical_value",
            "extraction": (
                ["csv", "rules", "llm_on_demand"] if field in RULE_FIELDS else ["csv"]
            )
            if kind != "apartment"
            else ["csv", "rules", "llm_on_demand"],
            "evidence": "exact_unicode_span_or_mapped_column",
            "applicability": [kind],
            "catalogue_version": CATALOGUE_VERSION
            if kind != "apartment"
            else "apartment-v1",
        }
        for kind, fields in {"apartment": apartment, **FIELDS_BY_TYPE}.items()
        for field in fields
    ]


def cadastral_number(value: str) -> str | None:
    if match := _CAD.fullmatch(value.strip()):
        first, second, block, identifier = match.groups()
        return f"{first.zfill(2)}:{second.zfill(2)}:{block}:{int(identifier)}"
    return None


def cadastral_mentions(text: str, property_type: str) -> list[dict]:
    mentions = []
    for match in _CAD.finditer(text):
        start, end = match.span()
        clause = re.split(r"[;.!?\n]", text[max(0, start - 90) : start])[-1].casefold()
        explicit = [
            kind
            for kind, subject in (
                ("residential_house", r"\b(?:дома|здания)\b"),
                ("land_parcel", r"\bучастка\b"),
                ("apartment", r"\bквартиры\b"),
            )
            if re.search(subject, clause)
        ]
        kind = explicit[0] if len(explicit) == 1 else "unknown"
        if not explicit and property_type == "land_parcel" and "кадастров" in clause:
            kind = "land_parcel"
        mentions.append(
            {
                "number": cadastral_number(match[0]),
                "raw": match[0],
                "start": start,
                "end": end,
                "object_type": kind,
                "source": "description",
                "status": "format_checked" if kind != "unknown" else "review_required",
            }
        )
    for item in mentions:
        peers = {
            candidate["number"]
            for candidate in mentions
            if candidate["object_type"] == item["object_type"]
        }
        if len(peers) > 1:
            item["status"] = "review_required"
            item["conflict"] = "competing_numbers"
    return mentions


def structured_value(field: str, raw: str) -> str | int | None:
    key = raw.casefold()
    if field in _CADASTRAL:
        return cadastral_number(raw)
    if field in _COUNTS:
        low, high = _COUNTS[field]
        return (
            int(raw)
            if re.fullmatch(r"[0-9]{1,4}", raw) and low <= int(raw) <= high
            else None
        )
    if field in UTILITIES:
        return key if key in UTILITY_STATES else _UTILITY_ALIASES.get(key)
    if field == "wall_material":
        return WALL_MATERIALS.get(key)
    return raw if 0 < len(raw) <= 1000 else None
