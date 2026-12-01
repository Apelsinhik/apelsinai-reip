"""Regenerate the deterministic synthetic load fixture used by REIP tests."""

import csv
from pathlib import Path

OUTPUT = (
    Path(__file__).resolve().parents[1]
    / "tests"
    / "fixtures"
    / "synthetic"
    / "load_10000.csv"
)


def main() -> None:
    with OUTPUT.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.writer(destination, lineterminator="\n")
        writer.writerow(
            (
                "price",
                "area",
                "rooms",
                "source_listing_id",
                "category",
                "fixture_origin",
            )
        )
        for ordinal in range(1, 10_001):
            writer.writerow(
                (
                    4_000_000 + ordinal * 350,
                    25 + ordinal % 80,
                    ordinal % 5,
                    f"SYN-LOAD-{ordinal:05d}",
                    "apartment",
                    "synthetic",
                )
            )


if __name__ == "__main__":
    main()
