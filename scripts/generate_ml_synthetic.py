"""Write a deterministic, authored demonstration corpus to standard output."""

import csv
import random
import sys

FIELDS = (
    "source_listing_id",
    "observed_at",
    "property_type",
    "price",
    "area",
    "house_area",
    "land_area",
    "land_area_unit",
    "living_area",
    "rooms",
    "floor",
    "floors",
    "built_year",
    "latitude",
    "longitude",
    "spatial_accuracy",
    "address",
    "region",
    "currency",
    "description",
    "electricity",
    "gas",
    "water",
    "sewer",
    "heating",
    "land_category",
    "permitted_use",
)


def synthetic_rows():
    rng = random.Random(82031)
    for kind in ("apartment", "residential_house", "land_parcel"):
        for index in range(108):
            group = index // 2
            block = group % 9
            lat = 59.91 + (block // 3) * 0.013 + (group % 4) * 0.00035
            lon = 30.27 + (block % 3) * 0.024 + (group % 4) * 0.00042
            year, height = (
                1960 + group % 55,
                (2.55, 2.78, 3.05)[(group + group // 3) % 3],
            )
            rooms = 1 + (group + group // 5) % 4
            apartment = 25 + rooms * 14 + group % 11
            house = 63 + rooms * 26 + group % 19
            land = 560 + ((group * 47) % 1150)
            area = (
                apartment
                if kind == "apartment"
                else house
                if kind == "residential_house"
                else land
            )
            signal = max(
                0, 7000 - ((lat - 59.93) ** 2 + (lon - 30.294) ** 2) ** 0.5 * 135000
            )
            value = (
                2_650_000 + area * 74_000 + (height - 2.55) * 1_480_000 + signal * 160
                if kind == "apartment"
                else 3_700_000 + area * 57_000 + land * 1350
                if kind == "residential_house"
                else 550_000 + land * 4100
            )
            price = round(value + rng.uniform(-410_000, 410_000))
            yield {
                "source_listing_id": f"DEMO-{kind}-{index:03d}",
                "observed_at": f"2025-{1 + group // 9:02d}-{8 + index % 2:02d}",
                "property_type": kind,
                "price": price,
                "area": area if kind == "apartment" else "",
                "house_area": house if kind == "residential_house" else "",
                "land_area": land if kind != "apartment" else "",
                "land_area_unit": "m2" if kind != "apartment" else "",
                "living_area": round(area * 0.66, 1) if kind != "land_parcel" else "",
                "rooms": rooms if kind != "land_parcel" else "",
                "floor": 1 + group % 8 if kind == "apartment" else "",
                "floors": 8 + group % 7
                if kind == "apartment"
                else 1 + group % 3
                if kind == "residential_house"
                else "",
                "built_year": year if kind != "land_parcel" else "",
                "latitude": f"{lat:.6f}",
                "longitude": f"{lon:.6f}",
                "spatial_accuracy": "synthetic_fixture",
                "address": f"Вымышленный квартал {kind}, корпус {group + 1}",
                "region": "Синтетический Санкт-Петербург",
                "currency": "RUB",
                "description": (
                    f"Синтетическое объявление. Высота потолка {height:.2f} м."
                    if kind == "apartment"
                    else "Синтетическое объявление. Электричество подключено."
                ),
                "electricity": "подключено" if kind != "apartment" else "",
                "gas": ("подключено" if group % 3 == 0 else "по границе")
                if kind != "apartment"
                else "",
                "water": "подключено" if kind != "apartment" else "",
                "sewer": "подключено" if kind == "residential_house" else "",
                "heating": "electric" if kind == "residential_house" else "",
                "land_category": "settlement" if kind == "land_parcel" else "",
                "permitted_use": "individual_housing" if kind == "land_parcel" else "",
            }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    writer = csv.DictWriter(
        sys.stdout, fieldnames=FIELDS, delimiter=";", lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(synthetic_rows())
