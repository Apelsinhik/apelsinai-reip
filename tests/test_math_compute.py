"""Independent mathematical controls for the shared expression interpreter."""

from uuid import uuid4

import pytest

from backend.reip.feature_formula import FormulaError, compile_expression, evaluate
from backend.reip.math_compute import (
    calculate,
    compiled,
    delta,
    empty_scenario,
    normalize,
    reference,
    run,
)
from backend.reip.math_models import Model, input_spec, prepare_programs


def node(rows, **fields):
    model = Model.model_validate(
        {
            "name": "Independent control",
            "feature_dataset_id": uuid4(),
            "property_type": "apartment",
            **fields,
        }
    ).model_dump(mode="json")
    definitions = [
        {"id": "area_m2", "data_type": "number", "unit": "m²"},
        {"id": "distance", "data_type": "number", "unit": "m"},
        {"id": "estimate", "data_type": "number", "unit": "currency"},
    ]
    types, units = input_spec(model, definitions, {})
    prepare_programs(model, types, units)
    return {
        "id": "demo",
        "definition": model,
        "types": types,
        "units": units,
        "basis": reference(model, rows, {"kind": "fixture"}),
        "requires_currency": model["currency"] is not None,
    }


def test_expression_units_and_nulls():
    types = {
        "area": "number",
        "amount": "number",
        "distance": "number",
        "walk": "number",
    }
    units = {"area": "m²", "amount": "RUB", "distance": "m", "walk": "km"}
    formula = compile_expression(
        "amount / area", types, units, strict_units=True, currency="RUB"
    )
    assert evaluate(formula, {"amount": 1800, "area": 20}) == 90
    faults = []
    assert evaluate(formula, {"amount": 1800, "area": 0}, faults) is None
    assert faults == ["division_by_zero"]
    converted = compile_expression(
        "distance + km_to_m(walk)", types, units, strict_units=True
    )
    assert evaluate(converted, {"distance": 200, "walk": 1.2}) == 1400
    funcs = compile_expression(
        "clip(abs(a)**2, 0, max(80, 90))", {"a": "number"}, strict_units=True
    )
    assert evaluate(funcs, {"a": -11}) == 90
    for source in (
        "amount+area",
        "distance+walk",
        "area**5",
        "area/0",
        "area**walk",
        "open('x')",
        "area.__class__",
        "min(area, amount)",
        "(0 if True else area)",
        "a" + " * a" * 35,
    ):
        with pytest.raises(FormulaError):
            compile_expression(
                source, {**types, "a": "number"}, units, strict_units=True
            )
    assert delta(0, 5) == (5, None)
    assert delta(1e-320, 5) == (5, None)


def test_weights_missing_and_scenario():
    rows = [
        {"source_row": 1, "area_m2": 25.0, "distance": 20.0},
        {"source_row": 2, "area_m2": 50.0, "distance": None},
    ]
    item = node(
        rows,
        model_type="weighted_index",
        result_type="index",
        missing="redistribute",
        features=["area_m2", "distance"],
        factors={
            "size": {"input": "area_m2", "lower": 0, "upper": 100, "weight": 3},
            "transport": {
                "input": "distance",
                "lower": 0,
                "upper": 100,
                "weight": 1,
                "direction": "cost",
            },
        },
    )
    first, second = calculate(rows, [item], compiled([item]), empty_scenario())
    assert first["value"] == pytest.approx(0.3875)
    assert first["contributions"][1][6] == pytest.approx(0.2)
    assert second["value"] == pytest.approx(0.5)
    assert second["coverage"] == 0.75
    assert second["issues"] == ["missing_input:transport", "weights_redistributed"]
    option = {
        **empty_scenario(),
        "weights": {"size": 1.0, "transport": 1.0},
        "inputs": {"distance": 60.0},
    }
    result = run({"rows": rows, "nodes": [item], "command": {}, "alternative": option})
    assert result["rows"][0]["value"] == pytest.approx(0.325)
    assert result["rows"][0]["absolute"] == pytest.approx(-0.0625)
    assert result["rows"][0]["relative_pct"] == pytest.approx(-16.129032258)
    assert result["rows"][0]["baseline_contributions"][0][5] == 0.75


def test_adjustment_and_sensitivity_with_frozen_basis():
    rows = [
        {"source_row": 1, "estimate": 100.0, "__currency": "RUB"},
        {"source_row": 2, "estimate": 120.0, "__currency": "USD"},
    ]
    item = node(
        rows,
        model_type="adjustment",
        features=["estimate"],
        expression="estimate",
        currency="RUB",
        result_type="money",
        output_unit="RUB",
        coefficient_order=["multiplier", "premium"],
        parameters={"limit": {"value": 150.0, "unit": "RUB"}},
        coefficients={
            "multiplier": {
                "name": "Factor",
                "value": 1.1,
                "source": "Fixture",
                "justification": "Test",
                "minimum": 0.5,
                "maximum": 2,
                "operation": "multiply",
            },
            "premium": {
                "name": "Premium",
                "value": 5.0,
                "source": "Fixture",
                "justification": "Test",
                "unit": "RUB",
                "operation": "add",
                "condition": "base_value < limit",
                "cap_max": 115,
            },
        },
    )
    result = run(
        {
            "rows": rows,
            "nodes": [item],
            "command": {
                "sweeps": [
                    {
                        "field": "coefficients",
                        "key": "multiplier",
                        "minimum": 1,
                        "maximum": 1.2,
                        "step": 0.1,
                    }
                ]
            },
        }
    )
    assert result["rows"][0]["value"] == 115
    assert result["rows"][0]["contributions"][0][4] == pytest.approx(10)
    assert result["rows"][1]["value"] is None
    assert result["rows"][1]["issues"] == ["currency_mismatch", "missing_result"]
    points = result["report"]["sensitivity"][0]["points"]
    assert [point["input"] for point in points] == [1.0, 1.1, 1.2]
    assert [point["absolute"] for point in points] == [-10, 0, 0]


def test_training_scales_stay_frozen_and_rank_is_cohort_specific():
    source = [{"source_row": 1, "area_m2": 10.0}, {"source_row": 2, "area_m2": 20.0}]
    item = node(
        source,
        model_type="scoring",
        result_type="rank",
        features=["area_m2"],
        factors={"size": {"input": "area_m2", "method": "min_max"}},
    )
    option = {**empty_scenario(), "inputs": {"area_m2": 30.0}}
    result = calculate(source, [item], compiled([item]), option)
    assert [row["value"] for row in result] == [1, 1]
    assert [row["score"] for row in result] == [1, 1]
    assert all("outside_range:size" in row["issues"] for row in result)
    assert item["basis"]["size"]["maximum"] == 20


@pytest.mark.parametrize(
    ("method", "mode", "value", "expected"),
    [
        ("threshold", "cost", 15, 0),
        ("scoring", "benefit", 12, 0.75),
        ("inverse", "cost", 20, 0.5),
        ("z_score", "cost", 20, -1),
    ],
)
def test_normalization_on_independent_values(method, mode, value, expected):
    factor = {
        "method": method,
        "direction": mode,
        "steps": [(0, 0), (10, 0.75)],
        "scale": 20,
    }
    assert normalize(value, factor, {"mean": 10, "std": 10}, 10) == (expected, None)
