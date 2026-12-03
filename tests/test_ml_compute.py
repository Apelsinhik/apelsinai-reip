"""Execute real scikit-learn estimators on a small generated corpus."""

import pytest
from fastapi import HTTPException

from backend.reip.feature_catalogue import BUILTINS
from backend.reip.ml_compute import StudyError, run, split_rows
from backend.reip.ml_registry import (
    RAM_RESERVE,
    RSS_LIMIT,
    TIME_LIMIT,
    LimitReached,
    eligible_definitions,
    resource_check,
)
from scripts.generate_ml_synthetic import synthetic_rows


def sample():
    return [
        {
            "source_row": i,
            "__group": i // 2,
            "__quality": "accepted",
            "__observed": r["observed_at"],
            "__currency": "RUB",
            "__offer": r["price"],
            "__latitude": float(r["latitude"]),
            "__longitude": float(r["longitude"]),
            "area_m2": r["area"],
            "rooms": r["rooms"],
            "region": str(i % 2) if i % 5 else None,
        }
        for i, r in enumerate(synthetic_rows())
        if r["property_type"] == "apartment"
    ]


@pytest.mark.model_fit
def test_models_controls():
    rows = sample()
    fields = [BUILTINS[key].payload() for key in ("area_m2", "rooms", "region")]
    command = {"seed": 42, "split": "grouped", "alpha": 1, "clusters": 3}
    runs = {
        key: run(
            {
                "rows": rows,
                "definitions": fields,
                "command": {**command, "algorithm": key},
            }
        )
        for key in ("kmeans", "dummy", "linear", "ridge")
    }
    clustered = runs["kmeans"]["result"]
    assert sum(item["count"] for item in clustered["profiles"]) == 108
    assert clustered["silhouette"] > 0 and len(clustered["points"]) == 108
    assert (
        len({runs[key]["result"]["split_id"] for key in ("dummy", "linear", "ridge")})
        == 1
    )
    test = runs["ridge"]["result"]["metrics"]["test"]
    assert test["model"]["mae"] < test["dummy"]["mae"]
    assert runs["ridge"]["state"]["format"] == "reip-estimator-json-v1"


def test_split_strategies_keep_groups_together():
    rows = sample()
    for strategy in ("grouped", "temporal", "spatial"):
        parts = split_rows(rows, strategy, 42)
        assert sorted(i for p in parts for i in p) == list(range(108))
        groups = [{rows[i]["__group"] for i in part} for part in parts]
        assert not (
            groups[0] & groups[1] or groups[0] & groups[2] or groups[1] & groups[2]
        )
        if strategy == "temporal":
            assert max(rows[i]["__observed"] for i in parts[0]) < min(
                rows[i]["__observed"] for i in parts[1]
            )
    rows[0]["__observed"] = None
    with pytest.raises(StudyError, match="ml_temporal_coverage"):
        split_rows(rows, "temporal", 42)


def test_reject_transitive_offer_dependency_and_resource_thresholds():
    resolved = [
        BUILTINS["offer_price"].payload(),
        {"id": "f_bad", "purpose": "predictor", "dependencies": ["offer_price"]},
    ]
    entry = {
        "manifest": {
            "source_class": "synthetic",
            "recipe": {"ai_policy": "structured", "spatial_policy": "as_of"},
            "resolved_definitions": resolved,
            "definitions": [resolved[1]],
        }
    }
    with pytest.raises(HTTPException) as error:
        eligible_definitions(entry, {"features": ["f_bad"]})
    assert error.value.detail["code"] == "ml_feature_leakage"
    resource_check(RAM_RESERVE, RSS_LIMIT, 1)
    for args in (
        (RAM_RESERVE - 1, 0, 0),
        (RAM_RESERVE, RSS_LIMIT + 1, 1),
        (RAM_RESERVE, 0, TIME_LIMIT),
    ):
        with pytest.raises(LimitReached):
            resource_check(*args)
