"""Versioned classification and provenance for local listing observations."""

import re
from datetime import date
from typing import Literal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

PropertyType = Literal["apartment", "residential_house", "land_parcel", "unknown"]
AreaUnit = Literal["m2", "sotka", "ha"]
KnownType = Literal["apartment", "residential_house", "land_parcel"]
VERSION = "universal-v1"

ALIASES = {
    "apartment": "apartment",
    "flat": "apartment",
    "квартира": "apartment",
    "квартиры": "apartment",
    "studio": "apartment",
    "студия": "apartment",
    "residential_house": "residential_house",
    "house": "residential_house",
    "дом": "residential_house",
    "жилой дом": "residential_house",
    "ижд": "residential_house",
    "land_parcel": "land_parcel",
    "land": "land_parcel",
    "plot": "land_parcel",
    "участок": "land_parcel",
    "земельный участок": "land_parcel",
}
_TYPE_RULES = {
    "apartment": r"квартир[ау]|квартира-студия",
    "residential_house": r"(?:жилой |индивидуальный )?дом",
    "land_parcel": r"(?:земельный )?участок",
}
UNITS = {"m2": 1, "sotka": 100, "ha": 10_000}
_UNIT_ALIASES = {
    "m2": "m2",
    "m²": "m2",
    "м2": "m2",
    "м²": "m2",
    "квм": "m2",
    "кв.м": "m2",
    "sotka": "sotka",
    "сот": "sotka",
    "сотка": "sotka",
    "сотки": "sotka",
    "соток": "sotka",
    "ha": "ha",
    "га": "ha",
    "гектар": "ha",
    "гектара": "ha",
    "гектаров": "ha",
}


class ImportProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_type: KnownType | None = None
    land_area_unit: AreaUnit | None = None
    store_source_url: bool = False


class Admission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_name: str = Field(min_length=3, max_length=200)
    acquired_on: date
    provenance: str = Field(min_length=8, max_length=1000)
    usage_basis: str = Field(min_length=8, max_length=1000)
    attest_local: Literal[True]
    external_ai: Literal["restricted", "attested"] = "restricted"
    public_distribution: Literal["restricted", "attested"] = "restricted"

    @model_validator(mode="after")
    def check_acquisition(self):
        if self.acquired_on > date.today():
            raise ValueError("The acquisition date must not be in the future")
        return self


def classify(
    raw_type: str | None, profile: dict, description: str | None
) -> tuple[PropertyType, str]:
    if raw_type:
        kind = ALIASES.get(raw_type.strip().casefold())
        return (kind, "structured") if kind else ("unknown", "unknown")
    if kind := profile.get("default_type"):
        return kind, "profile"
    # Only an affirmative, leading subject of the offer is used by this rule.
    for kind, noun in _TYPE_RULES.items():
        if description and re.match(
            rf"\s*(?:прода[её]тся|прода[её]м|продам)\s+(?:{noun})\b",
            description,
            re.IGNORECASE,
        ):
            return kind, "rule"
    return "unknown", "unknown"


def normalize_unit(raw: str | None) -> AreaUnit | None:
    return (
        _UNIT_ALIASES.get(re.sub(r"\s+", "", raw.casefold()).rstrip("."))
        if raw
        else None
    )


def document_ids(version: UUID | str, source_row: int) -> tuple[UUID, UUID]:
    listing = uuid5(NAMESPACE_URL, f"urn:reip:listing:{version}:{source_row}")
    return listing, uuid5(listing, "observation-v1")


def permitted_source_url(raw: str | None) -> str | None:
    if not raw or len(raw) > 2048 or any(char.isspace() for char in raw):
        return None
    try:
        url = urlsplit(raw)
        return (
            raw
            if url.scheme in {"https", "http"}
            and url.hostname
            and not url.username
            and not url.password
            else None
        )
    except ValueError:
        return None


def record_spatial(values: dict, raw: dict, selected: dict) -> dict | None:
    latitude, longitude = values["latitude"], values["longitude"]
    if latitude is None or longitude is None:
        return None
    return {
        "srid": 4326,
        "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
        "version": 1,
        "source": "structured_csv",
        "accuracy": raw.get(selected.get("spatial_accuracy", "")) or None,
    }
