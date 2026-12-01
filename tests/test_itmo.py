import csv
import json
from pathlib import Path

import pytest

from backend.reip import itmo
from backend.reip.csv_ingest import CsvError, Quality


def test_synthetic_benchmark_fixtures_include_tail_duplicate_and_invalid_price(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "synthetic-drill.csv"
    itmo._write_fixture(sample, 5, challenge=True)
    quality = Quality()
    rows = [
        row
        for batch in itmo.frames(
            sample, tmp_path / "seen.sqlite", 5, quality, batch_size=2
        )
        for row in batch.to_dicts()
    ]
    assert [row["source_row"] for row in rows] == list(range(1, 6))
    assert [row["disposition"] for row in rows] == [
        "accepted",
        "accepted",
        "accepted",
        "excluded",
        "quarantined",
    ]
    assert (
        quality.processed
        == quality.accepted + quality.quarantined + quality.excluded
        == 5
    )


def test_historical_in_process_guard_runs_before_source_open(tmp_path: Path) -> None:
    with pytest.raises(itmo.GovernanceBlocked):
        itmo._execute(
            "",
            None,
            tmp_path / "missing.csv",
            100_000,
            dataset_class="historical",
            name="synthetic test",
            evidence="test",
        )


def test_itmo_fields_and_exact_balance(tmp_path: Path) -> None:
    sample = tmp_path / "synthetic-itmo.csv"
    row = [
        "2021-01-02",
        "7500000",
        "12",
        "10",
        "-1",
        "40",
        "-100",
        "59.9",
        "30.1",
        "0",
        "2",
        "196000",
        "",
        "78",
        "122.0",
    ]
    with sample.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow(itmo.COLUMNS)
        writer.writerows((row, row, [*row[:1], "0", *row[2:]]))
    quality = Quality()
    result = [
        frame.to_dicts()[0]
        for frame in itmo.frames(
            sample, tmp_path / "seen.sqlite", 3, quality, batch_size=1
        )
    ]
    assert [item["source_row"] for item in result] == [1, 2, 3]
    assert [item["disposition"] for item in result] == [
        "accepted",
        "excluded",
        "quarantined",
    ]
    record = result[0]
    assert (
        record["source_listing_id"]
        is record["description"]
        is record["published_at"]
        is None
    )
    assert record["rooms"] == 0 and record["category"] == "new_build"
    historical = json.loads(record["historical_json"])
    assert (
        historical["region_code"],
        historical["observed_on"],
        historical["floor"],
        historical["floors"],
    ) == (78, "2021-01-02", 12, 10)
    assert (
        historical["kitchen_area"]
        is historical["building_type"]
        is historical["street_code"]
        is None
    )
    assert historical["building_code"] == "122"
    assert json.loads(record["raw_json"])["columns"]["kitchen_area"] == "-100"
    assert (
        quality.processed,
        quality.accepted,
        quality.quarantined,
        quality.excluded,
        quality.duplicates,
    ) == (3, 1, 1, 1, 1)


def test_itmo_header_and_default_governance_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(itmo, "DATA", tmp_path)
    with pytest.raises(itmo.GovernanceBlocked):
        itmo._approval("", 10_000)
    source = tmp_path / "synthetic-incorrect.csv"
    source.write_text("price;area\n100;50\n", encoding="ascii")
    with pytest.raises(CsvError, match="itmo_header_mismatch"):
        list(itmo.frames(source, tmp_path / "seen.sqlite", 3, Quality()))
