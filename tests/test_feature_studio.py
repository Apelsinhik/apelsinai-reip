"""Checks for typed formulas, immutable dependencies and historical GIS evidence."""

from collections import Counter
from datetime import date

import pytest

from backend.reip.feature_catalogue import calculated
from backend.reip.feature_data import FormulaRequest, compile_new, resolve
from backend.reip.feature_formula import FormulaError, compile_expression, evaluate
from backend.reip.feature_sources import groups, spatial_values


def definition(identity, expression):
    return FormulaRequest(
        feature_id=identity,
        name=identity,
        expression=expression,
        property_type="apartment",
    )


@pytest.mark.parametrize(
    "source",
    ["__import__('os')", "a.__class__", "a[0]", "a ** 9", "open('x')", "a + True"],
)
def test_formula_forbids_unsafe_or_incompatible_syntax(source):
    with pytest.raises(FormulaError):
        compile_expression(source, {"a": "number"}, {})


def test_formula_versions_nulls_and_transitive_price():
    formula = compile_new([], definition("f_base", "offer_price / area_m2"))
    history = [{"feature_id": "f_base", "version": 1, "definition": formula}]
    derived = compile_new(history, definition("f_derived", "f_base + f_base"))
    assert derived["purpose"] == "description"
    assert derived["pins"]["f_base"] == 1
    history.append(
        {
            "feature_id": "f_base",
            "version": 2,
            "definition": compile_new(history, definition("f_base", "area_m2")),
        }
    )
    history.append({"feature_id": "f_derived", "version": 1, "definition": derived})
    resolved, programs = resolve(history, ["f_derived"], {}, "apartment")
    assert resolved["f_base"]["version"] == 1
    assert evaluate(programs["f_base"], {"offer_price": 10, "area_m2": 0}) is None
    with pytest.raises(FormulaError):
        compile_new(history, definition("f_base", "f_derived"))
    assert calculated("relative_floor", {"floor": 5, "floors": 4}) is None


def test_gis_age_accuracy_and_duplicates():
    result = {
        "features": [
            {
                "name": "distance_to_metro_m",
                "value": 120,
                "quality": "covered",
                "sources": [{"observed_on": "2025-05-01"}],
            }
        ]
    }
    warnings = Counter()
    assert spatial_values(date(2025, 4, 30), "building", result, False, warnings) == {}
    assert warnings["spatial_after_observation"] == 1
    assert spatial_values(date(2025, 5, 2), "building", result, False, warnings) == {
        "distance_to_metro_m": 120
    }
    assert spatial_values(date(2027, 1, 1), "building", result, False, warnings) == {}
    assert (
        spatial_values(date(2025, 5, 2), "unspecified", result, False, warnings) == {}
    )
    assert groups(
        [
            {"source_row": 1, "keys": ["x"]},
            {"source_row": 2, "keys": ["x", "y"]},
            {"source_row": 3, "keys": ["y"]},
            {"source_row": 4, "keys": []},
        ]
    ) == {1: 1, 2: 1, 3: 1, 4: 4}
