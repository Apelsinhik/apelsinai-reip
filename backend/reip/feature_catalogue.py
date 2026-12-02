"""Definitions and conservative calculations shared by the feature dataset API."""

from dataclasses import asdict, dataclass
from datetime import date
from typing import Literal

from .feature_formula import Kind

ALL = ("apartment", "residential_house", "land_parcel")
APT = ("apartment",)
HOUSE = ("residential_house",)
LAND = ("land_parcel",)
BUILDINGS = (*APT, *HOUSE)
UTILITIES = ("electricity", "gas", "water", "sewer")
Purpose = Literal["predictor", "description", "target"]


@dataclass(frozen=True)
class Definition:
    id: str
    name: str
    data_type: Kind
    category: str
    method: str
    property_types: tuple[str, ...] = ALL
    unit: str | None = None
    dependencies: tuple[str, ...] = ()
    purpose: Purpose = "predictor"
    version: int = 1
    source: str = "source_dataset"
    constraints: str = "valid domain"
    quality: str = "defined"
    missing: str = "null"

    def payload(self):
        return {
            **asdict(self),
            "description": self.method,
            "source_attributes": self.dependencies or (self.id,),
            "applicability": self.constraints,
        }


def items():
    yield Definition(
        "offer_price",
        "Цена предложения",
        "number",
        "target",
        "Допущенная цена объявления",
        unit="currency",
        purpose="target",
        constraints="positive amount and one currency for regression",
    )
    yield Definition(
        "source_area_text",
        "Исходное поле площади",
        "text",
        "raw",
        "Текст исходной колонки площади",
        purpose="description",
    )
    yield Definition(
        "area_m2",
        "Основная площадь",
        "number",
        "normalized",
        "Нормализованная площадь выбранного типа",
        unit="m²",
    )
    yield Definition(
        "living_area_m2",
        "Жилая площадь",
        "number",
        "normalized",
        "Нормализованная жилая площадь",
        BUILDINGS,
        "m²",
    )
    yield Definition(
        "land_area_m2",
        "Площадь участка",
        "number",
        "normalized",
        "Нормализованная площадь земельной части",
        (*HOUSE, *LAND),
        "m²",
    )
    yield Definition(
        "rooms",
        "Число комнат",
        "number",
        "normalized",
        "Исходное число комнат",
        BUILDINGS,
        "rooms",
    )
    yield Definition(
        "built_year",
        "Год постройки",
        "number",
        "normalized",
        "Структурированный год постройки",
        BUILDINGS,
        "year",
    )
    yield Definition(
        "observation_date",
        "Дата наблюдения",
        "text",
        "normalized",
        "Дата наблюдения из источника",
        purpose="description",
    )
    yield Definition(
        "floor", "Этаж", "number", "normalized", "Номер этажа квартиры", APT
    )
    yield Definition(
        "floors", "Этажность", "number", "normalized", "Число этажей здания", BUILDINGS
    )
    yield Definition(
        "region", "Регион", "text", "normalized", "Значение структурированного поля"
    )
    yield Definition(
        "land_category",
        "Категория земель",
        "text",
        "normalized",
        "Структурированное значение категории",
        LAND,
    )
    yield Definition(
        "permitted_use",
        "Вид разрешённого использования",
        "text",
        "normalized",
        "Структурированное значение ВРИ",
        LAND,
    )
    yield Definition(
        "house_area_m2",
        "Площадь дома",
        "number",
        "normalized",
        "Площадь здания без площади земли",
        HOUSE,
        "m²",
        ("area_m2",),
    )
    yield Definition(
        "offer_price_per_m2",
        "Цена предложения за м²",
        "number",
        "calculated",
        "Цена квартиры / общая площадь",
        APT,
        "currency/m²",
        ("offer_price", "area_m2"),
        "description",
    )
    yield Definition(
        "house_offer_per_m2",
        "Цена предложения дома на м² здания",
        "number",
        "calculated",
        "Общая цена предложения, включая возможный участок / площадь здания",
        HOUSE,
        "currency/m²",
        ("offer_price", "house_area_m2"),
        "description",
    )
    yield Definition(
        "land_offer_per_sotka",
        "Цена предложения за сотку",
        "number",
        "calculated",
        "Цена предложения, включая возможные строения / площадь в сотках",
        LAND,
        "currency/сотка",
        ("offer_price", "land_sotka"),
        "description",
    )
    yield Definition(
        "building_age",
        "Возраст здания",
        "number",
        "calculated",
        "Год наблюдения минус год постройки",
        BUILDINGS,
        "years",
        ("built_year", "observation_date"),
    )
    yield Definition(
        "relative_floor",
        "Относительный этаж",
        "number",
        "calculated",
        "Этаж / этажность, при непротиворечивых исходных этажах",
        APT,
        None,
        ("floor", "floors"),
    )
    yield Definition(
        "first_floor",
        "Первый этаж",
        "boolean",
        "calculated",
        "Этаж равен единице",
        APT,
        None,
        ("floor",),
    )
    yield Definition(
        "last_floor",
        "Последний этаж",
        "boolean",
        "calculated",
        "Этаж совпадает с этажностью",
        APT,
        None,
        ("floor", "floors"),
    )
    yield Definition(
        "room_category",
        "Категория комнатности",
        "text",
        "calculated",
        "Студия, 1, 2, 3 и 4+ комнаты",
        APT,
        None,
        ("rooms",),
    )
    yield Definition(
        "living_area_share",
        "Доля жилой площади",
        "number",
        "calculated",
        "Жилая площадь / площадь квартиры при допустимой доле",
        APT,
        None,
        ("living_area_m2", "area_m2"),
    )
    yield Definition(
        "house_land_ratio",
        "Отношение площадей дома и участка",
        "number",
        "calculated",
        "Площадь дома / площадь участка",
        HOUSE,
        None,
        ("house_area_m2", "land_area_m2"),
    )
    yield Definition(
        "land_sotka",
        "Площадь земли в сотках",
        "number",
        "calculated",
        "Площадь земли в м² / 100",
        LAND,
        "сотка",
        ("land_area_m2",),
    )
    for field in UTILITIES:
        yield Definition(
            field,
            field,
            "text",
            "normalized",
            "Структурированное состояние коммуникации",
            (*HOUSE, *LAND),
        )
    yield Definition(
        "heating",
        "Отопление",
        "text",
        "normalized",
        "Система отопления из структурированного поля",
        HOUSE,
    )
    for field, kind, types in (
        ("ceiling_m", "number", APT),
        ("built_year", "number", BUILDINGS),
        ("wall_material", "text", HOUSE),
        *[(field, "text", (*HOUSE, *LAND)) for field in UTILITIES],
    ):
        for prefix, category in (
            ("ai", "ai_extracted"),
            ("review", "operator_selected"),
            ("verified", "externally_verified"),
        ):
            yield Definition(
                f"{prefix}_{field}",
                f"{field} · {category}",
                kind,
                category,
                "Кандидат, доказательство и решение из журнала AI",
                types,
                "м" if field == "ceiling_m" else None,
                purpose="description" if category == "ai_extracted" else "predictor",
                source="ai_review" if category != "ai_extracted" else "ai_candidate",
                constraints="admitted version; evidence and explicit policy",
            )
    for field, kind, unit in (
        ("distance_to_metro_m", "number", "m"),
        ("distance_to_school_m", "number", "m"),
        ("distance_to_water_m", "number", "m"),
        ("schools_within_1000m", "number", "objects"),
        ("shops_within_500m", "number", "objects"),
        ("listings_within_1000m", "number", "observations"),
        ("administrative_area", "text", None),
        ("local_median_offer_price", "number", "currency"),
    ):
        yield Definition(
            field,
            field,
            kind,
            "spatial",
            "Значение воспроизводимого расчёта spatial-v1",
            unit=unit,
            purpose="description"
            if field in {"local_median_offer_price", "listings_within_1000m"}
            else "predictor",
            source="gis_spatial_run",
            constraints="same row and dataset; as-of and permission checks",
        )


BUILTINS = {item.id: item for item in items()}


def valid_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def ratio(a, b, limit=None):
    if a is None or b is None or b <= 0 or a < 0:
        return None
    result = a / b
    return result if limit is None or result <= limit else None


def calculated(key: str, row: dict):
    price = row.get("offer_price")
    floor, floors = row.get("floor"), row.get("floors")
    if key == "house_area_m2":
        return row.get("area_m2")
    if key == "offer_price_per_m2":
        return ratio(price, row.get("area_m2"))
    if key == "house_offer_per_m2":
        return ratio(price, row.get("house_area_m2"))
    if key == "land_offer_per_sotka":
        return ratio(price, row.get("land_sotka"))
    if key == "building_age":
        date = valid_date(row.get("observation_date"))
        year = row.get("built_year")
        return date.year - year if date and year and date.year >= year else None
    if key == "relative_floor":
        return ratio(floor, floors, 1)
    if key == "first_floor":
        return (
            floor == 1
            if floor is not None and (floors is None or floor <= floors)
            else None
        )
    if key == "last_floor":
        return (
            floor == floors
            if floor is not None and floors and floor <= floors
            else None
        )
    if key == "room_category":
        rooms = row.get("rooms")
        return (
            ("studio" if rooms == 0 else str(int(rooms)) if rooms < 4 else "4+")
            if rooms is not None
            else None
        )
    if key == "living_area_share":
        return ratio(row.get("living_area_m2"), row.get("area_m2"), 1)
    if key == "house_land_ratio":
        return ratio(row.get("house_area_m2"), row.get("land_area_m2"), 1)
    if key == "land_sotka":
        return ratio(row.get("land_area_m2"), 100)
    raise ValueError("Unknown feature calculation")
