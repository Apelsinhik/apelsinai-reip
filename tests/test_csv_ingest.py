import json
from pathlib import Path

import polars as pl
import pytest

from backend.reip import csv_ingest

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"


def _normalized(name: str, batch_size: int = 500) -> tuple[pl.DataFrame, dict]:
    path = FIXTURES / name
    preview = csv_ingest.preview(path)
    quality = csv_ingest.Quality()
    frames = list(
        csv_ingest.normalize_batches(
            path,
            preview,
            preview["suggested_mapping"],
            batch_size=batch_size,
            quality=quality,
        )
    )
    return pl.concat(frames), quality.as_dict()


def test_source_records_and_balance() -> None:
    valid, valid_quality = _normalized("small_valid.csv")
    assert (valid.height, valid_quality["accepted"]) == (3, 3)
    assert valid["record_kind"].unique().to_list() == ["analytical_record"]
    assert valid["source_listing_id"].to_list() == ["SYN-001", "SYN-002", "SYN-003"]
    assert all(
        json.loads(raw)["columns"]["fixture_origin"] == "synthetic"
        for raw in valid["raw_json"].to_list()
    )

    missing, missing_quality = _normalized("missing.csv")
    assert missing["source_row"].to_list() == [1, 2, 3]
    assert missing["rooms"].to_list() == [None, 2, 2]
    assert missing_quality == {
        "processed": 3,
        "accepted": 1,
        "quarantined": 2,
        "excluded": 0,
        "duplicates": 0,
        "warnings": 0,
        "issue_counts": {"missing_required": 2},
    }


def test_exact_duplicates_are_flagged_across_batches() -> None:
    rows, counts = _normalized("duplicates.csv", batch_size=1)
    assert rows["disposition"].to_list() == [
        "accepted",
        "excluded",
        "accepted",
        "excluded",
    ]
    assert rows["is_duplicate"].to_list() == [False, True, False, True]
    assert json.loads(rows["issues_json"][1]) == [
        {"code": "exact_duplicate", "field": None, "severity": "warning"},
    ]
    assert counts == {
        "processed": 4,
        "accepted": 2,
        "quarantined": 0,
        "excluded": 2,
        "duplicates": 2,
        "warnings": 2,
        "issue_counts": {"exact_duplicate": 2},
    }


def test_damage_is_preserved_and_distinguished_from_optional_warnings() -> None:
    rows, counts = _normalized("damaged.csv", batch_size=2)
    assert rows["disposition"].to_list() == [
        "accepted",
        "quarantined",
        "quarantined",
        "quarantined",
    ]
    assert rows["latitude"][0] is None
    assert rows["longitude"][0] is None
    assert rows["description"][2] == "Синтетическая запись с лишним полем"
    assert json.loads(rows["raw_json"][2])["extra"] == ["unexpected"]
    assert json.loads(rows["raw_json"][3])["columns"]["description"] is None
    assert counts["warnings"] == 1
    assert counts["issue_counts"] == {
        "invalid_coordinate": 2,
        "invalid_price": 1,
        "invalid_type": 1,
        "row_width_mismatch": 2,
        "unknown_category": 1,
    }


def test_multiline_sample_and_import_preserve_evidence() -> None:
    path = FIXTURES / "multiline.csv"
    preview = csv_ingest.preview(path)
    assert (preview["encoding"], preview["delimiter"]) == ("utf-8", ";")
    assert len(preview["sample"]) == 2
    rows, counts = _normalized("multiline.csv", batch_size=1)
    assert counts["accepted"] == 2
    assert rows["source_row"].to_list() == [1, 2]
    assert rows["area"].to_list() == [40.5, 56.8]
    assert rows["description"][0].splitlines() == [
        "Синтетическое описание квартиры.",
        'Вторая строка содержит "цитату" и ; разделитель.',
    ]
    assert (
        json.loads(rows["raw_json"][0])["columns"]["description"]
        == rows["description"][0]
    )


@pytest.mark.parametrize("encoding", ["utf-8-sig", "cp1251"])
def test_russian_header_and_numeric_grouping(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "encoded.csv"
    path.write_bytes(
        "Цена;Площадь;Описание;Комнаты\n5 100 000;43,2;Синтетический текст;-1\n".encode(
            encoding
        )
    )
    preview = csv_ingest.preview(path)
    assert preview["encoding"] == encoding
    assert preview["suggested_mapping"] == {
        "price": "Цена",
        "area": "Площадь",
        "description": "Описание",
        "rooms": "Комнаты",
    }
    frame = next(
        csv_ingest.normalize_batches(path, preview, preview["suggested_mapping"])
    )
    assert (frame["price"][0], frame["area"][0], frame["rooms"][0]) == (
        5100000.0,
        43.2,
        0,
    )


def test_rejects_unresolved_quotes_with_safe_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(
        'price,area,description\n5,20,valid\n6,21,"never closed\n', encoding="utf-8"
    )
    preview = csv_ingest.preview(path)
    batches = csv_ingest.normalize_batches(
        path, preview, preview["suggested_mapping"], batch_size=1
    )
    assert next(batches).height == 1
    with pytest.raises(csv_ingest.CsvError, match="^invalid_csv$"):
        next(batches)


def test_numerical_envelope_and_invalid_duplicate_preserve_quarantine(
    tmp_path: Path,
) -> None:
    path = tmp_path / "numbers.csv"
    path.write_text(
        "price,area\n0.01,0.01\n1000000000000,1000000\n1000000000001,5\n200,0.009\n200,0.009\n",
        encoding="utf-8",
    )
    preview = csv_ingest.preview(path)
    quality = csv_ingest.Quality()
    frame = next(
        csv_ingest.normalize_batches(
            path, preview, preview["suggested_mapping"], quality=quality
        )
    )
    assert frame["disposition"].to_list() == [
        "accepted",
        "accepted",
        "quarantined",
        "quarantined",
        "quarantined",
    ]
    assert quality.as_dict()["issue_counts"] == {
        "exact_duplicate": 1,
        "invalid_area": 2,
        "invalid_price": 1,
    }
    assert quality.duplicates == 1 and quality.excluded == 0


def test_limits_reject_oversize_or_overspecified_mapping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "bound.csv"
    path.write_text("price,area\n3,4\n5,6\n7,8\n", encoding="utf-8")
    preview = csv_ingest.preview(path)
    with pytest.raises(csv_ingest.CsvError, match="^reused_mapping_column$"):
        csv_ingest.validate_mapping(
            preview["columns"], {"price": "price", "area": "price"}
        )
    monkeypatch.setattr(csv_ingest, "MAX_ROWS", 2)
    with pytest.raises(csv_ingest.CsvError, match="^too_many_rows$"):
        list(
            csv_ingest.normalize_batches(
                path, preview, preview["suggested_mapping"], batch_size=1
            )
        )
    monkeypatch.setattr(csv_ingest, "MAX_BYTES", 20)
    with pytest.raises(csv_ingest.CsvError, match="^file_too_large$"):
        csv_ingest.preview(path)


def test_ten_thousand_rows_stable_across_batches() -> None:
    frame, counts = _normalized("load_10000.csv", batch_size=137)
    assert frame.height == 10_000
    assert frame.row(0, named=True)["source_listing_id"] == "SYN-LOAD-00001"
    assert frame.row(-1, named=True)["source_listing_id"] == "SYN-LOAD-10000"
    assert counts == {
        "processed": 10000,
        "accepted": 10000,
        "quarantined": 0,
        "excluded": 0,
        "duplicates": 0,
        "warnings": 0,
        "issue_counts": {},
    }
