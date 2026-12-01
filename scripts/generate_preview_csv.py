"""Generate the 1,200-row synthetic APELSINAI product preview fixture."""

import csv
from datetime import date, timedelta
from pathlib import Path

OUTPUT = (
    Path(__file__).resolve().parents[1]
    / "tests"
    / "fixtures"
    / "synthetic"
    / "apelsinai_demo.csv"
)
FIELDS = (
    "price",
    "area",
    "rooms",
    "latitude",
    "longitude",
    "category",
    "description",
    "source_listing_id",
    "published_at",
    "floor",
    "building_type",
    "data_origin",
)
CATEGORIES = (
    "apartment",
    "studio",
    "apartment",
    "new_build",
    "secondary",
    "house",
    "room",
)
BUILDINGS = ("Кирпичный", "Панельный", "Монолитный", "Блочный")
DESCRIPTIONS = (
    "Раздельные комнаты и окна во двор.",
    "Открытая планировка, совмещённый санузел.",
    "Остеклённая лоджия и вид на зелёную зону.",
    "Отделка под ремонт, предусмотрено место для хранения.",
    "Косметический ремонт, кухня с отдельным входом.",
    "Крыльцо и открытая веранда.",
    "Комната с двумя окнами и общей кухней.",
)


def demo_row(index: int) -> list[str]:
    kind = (index - 1) % len(CATEGORIES)
    category = CATEGORIES[kind]
    rooms = {"studio": 0, "room": 1, "house": 2 + index % 5}.get(
        category, 1 + index % 4
    )
    sizes = {"studio": 18, "room": 13, "house": 59}
    area = sizes.get(category, 25 + 13 * rooms) + (index * 197 % 431) / 10
    floor = 1 + (index * 11 % (3 if category == "house" else 24))
    building = BUILDINGS[(index // 7) % len(BUILDINGS)]
    price_per_sqm = 84_000 + (index * 13_087 % 233_000)
    sector = index % 9
    latitude = 59.82 + sector * 0.018 + (index * 107 % 59) / 10_000
    longitude = 30.14 + (sector * 43 % 189) / 1_000 + (index * 113 % 61) / 10_000
    return [
        str(round(area * price_per_sqm / 1000) * 1000),
        f"{area:.1f}",
        "" if index % 27 == 0 else str(rooms),
        "95.1" if index == 22 else ("" if index % 31 == 0 else f"{latitude:.4f}"),
        "" if index % 31 == 0 else f"{longitude:.4f}",
        category,
        "" if index % 43 == 0 else f"Синтетический объект. {DESCRIPTIONS[kind]}",
        f"SYN-APELSINAI-{index:04d}",
        (date(2026, 8, 1) + timedelta(days=index % 95)).isoformat(),
        str(floor),
        building,
        "synthetic",
    ]


def main() -> None:
    rows = [demo_row(index) for index in range(1, 1191)]
    invalid_rows = [demo_row(index) for index in range(1191, 1196)]
    for row, field, value in zip(
        invalid_rows,
        ["price", "area", "price", "area", "area"],
        ["-1", "", "недоступно", "0", "несколько"],
        strict=True,
    ):
        row[FIELDS.index(field)] = value
    with OUTPUT.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.writer(destination, delimiter=";", lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
        writer.writerows(rows[index] for index in (2, 14, 28, 42, 56))
        writer.writerows(invalid_rows)


if __name__ == "__main__":
    main()
