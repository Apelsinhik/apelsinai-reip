"""Versioned math model contracts and compilation against a feature snapshot."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .feature_data import Id
from .feature_formula import FormulaError, compile_expression
from .math_units import ONE, normalised_currency, unit
from .property_model import KnownType

Number = Annotated[float, Field(ge=-(10**13), le=10**13, allow_inf_nan=False)]
Scalar = Number | Annotated[str, Field(max_length=80)] | bool
ModelType = Literal[
    "formula", "weighted_index", "scoring", "adjustment", "scenario", "comparative"
]
Purpose = Literal["descriptive", "predictive", "expert", "scenario", "comparative"]
ResultType = Literal[
    "numeric", "index", "score", "coefficient", "money", "category", "rank"
]
Method = Literal["min_max", "z_score", "fixed", "scoring", "threshold", "inverse"]
Text = Annotated[str, Field(max_length=600)]
Name = Annotated[str, Field(min_length=1, max_length=100)]
Expression = Annotated[str, Field(min_length=1, max_length=512)]


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )


class Parameter(Contract):
    value: Scalar
    unit: str | None = Field(default=None, max_length=32)
    minimum: Number | None = None
    maximum: Number | None = None

    @model_validator(mode="after")
    def limits(self):
        if self.unit and type(self.value) is not float:
            raise ValueError("Only numeric parameters have units.")
        if self.minimum is not None or self.maximum is not None:
            check_range(self.value, self.minimum, self.maximum)
        return self


class Factor(Contract):
    input: Id
    weight: Number = Field(default=1, ge=0, le=10**6)
    enabled: bool = True
    direction: Literal["benefit", "cost"] = "benefit"
    method: Method = "fixed"
    lower: Number | None = None
    upper: Number | None = None
    threshold: Number | None = None
    scale: Number | None = Field(default=None, gt=0)
    steps: list[tuple[Number, Annotated[float, Field(ge=0, le=1)]]] = Field(
        default_factory=list, max_length=16
    )
    out_of_range: Literal["clip", "unknown"] = "clip"

    @model_validator(mode="after")
    def bounds(self):
        if self.method == "fixed" and (
            self.lower is None or self.upper is None or self.lower >= self.upper
        ):
            raise ValueError("Fixed range requires lower < upper.")
        if self.method == "threshold" and self.threshold is None:
            raise ValueError("Threshold required.")
        if self.method == "inverse" and self.scale is None:
            raise ValueError("Positive inverse scale required.")
        ordered = [item[0] for item in self.steps]
        if self.method == "scoring" and (
            not ordered or ordered != sorted(set(ordered))
        ):
            raise ValueError("Scoring thresholds must be increasing.")
        return self


class Coefficient(Parameter):
    name: Name
    description: Text = ""
    operation: Literal["add", "multiply"] = "multiply"
    condition: Expression | None = None
    cap_min: Number | None = None
    cap_max: Number | None = None
    source: Name
    justification: Text
    restrictions: Text = ""

    @model_validator(mode="after")
    def adjustment(self):
        if (
            type(self.value) is not float
            or self.cap_min is not None
            and self.cap_max is not None
            and self.cap_min > self.cap_max
        ):
            raise ValueError("Numeric coefficient and consistent bounds required.")
        return self


class Model(Contract):
    name: Name
    description: Text = ""
    author: Name = "Local analyst"
    model_type: ModelType
    purpose: Purpose = "descriptive"
    feature_dataset_id: UUID
    property_type: KnownType
    features: list[Id] = Field(default_factory=list, max_length=24)
    dependencies: dict[Id, UUID] = Field(default_factory=dict, max_length=8)
    expression: Expression | None = None
    parameters: dict[Id, Parameter] = Field(default_factory=dict, max_length=16)
    coefficients: dict[Id, Coefficient] = Field(default_factory=dict, max_length=12)
    factors: dict[Id, Factor] = Field(default_factory=dict, max_length=12)
    equal_weights: bool = False
    coefficient_order: list[Id] = Field(default_factory=list, max_length=12)
    result_type: ResultType = "numeric"
    output_unit: str | None = Field(default=None, max_length=32)
    currency: str | None = Field(default=None, max_length=3)
    missing: Literal["reject", "unknown", "impute", "redistribute"] = "unknown"
    imputation: dict[Id, Scalar] = Field(default_factory=dict, max_length=24)
    categories: list[tuple[Number, Name]] = Field(default_factory=list, max_length=12)
    constraints: dict[Id, tuple[Number, Number]] = Field(
        default_factory=dict, max_length=24
    )
    restrictions: Text = ""
    training_experiment_id: UUID | None = None

    @model_validator(mode="after")
    def coherent(self):
        sets = [self.features, self.dependencies, self.parameters, self.coefficients]
        keys = [key for group in sets for key in group]
        if len(keys) != len(set(keys)) or set(keys) & {"base_value"}:
            raise ValueError(
                "Input, parameter, coefficient and model aliases must be unique."
            )
        weighted = self.model_type in {"weighted_index", "scoring"}
        if weighted != bool(self.factors) or weighted == bool(self.expression):
            raise ValueError(
                "Choose factors for an index or an expression for the other models."
            )
        if self.model_type == "adjustment" and (
            not self.coefficients
            or set(self.coefficient_order) != set(self.coefficients)
            or len(self.coefficient_order) != len(self.coefficients)
        ):
            raise ValueError("Specify each adjustment in its application order.")
        if self.model_type != "adjustment" and self.coefficient_order:
            raise ValueError("Ordered adjustments require an adjustment model.")
        if self.missing == "redistribute" and not weighted:
            raise ValueError("Weight redistribution requires an index.")
        if self.missing != "impute" and self.imputation:
            raise ValueError("Select explicit imputation to use replacement values.")
        thresholds = [item[0] for item in self.categories]
        if thresholds != sorted(set(thresholds)) or (
            self.categories and (not weighted or self.result_type != "category")
        ):
            raise ValueError(
                "Category thresholds apply to an index and must be ordered."
            )
        if weighted and self.result_type == "category" and not thresholds:
            raise ValueError("Category thresholds required.")
        if any(lo > hi for lo, hi in self.constraints.values()):
            raise ValueError("Invalid input bounds.")
        return self


class Scenario(Contract):
    name: Name
    description: Text = ""
    kind: Literal["baseline", "alternative", "user"] = "alternative"
    assumptions: Text = ""
    limitations: Text = ""
    parameters: dict[Id, Scalar] = Field(default_factory=dict, max_length=16)
    coefficients: dict[Id, Number] = Field(default_factory=dict, max_length=12)
    weights: dict[Id, Number] = Field(default_factory=dict, max_length=12)
    thresholds: dict[Id, Number] = Field(default_factory=dict, max_length=12)
    inputs: dict[Id, Scalar] = Field(default_factory=dict, max_length=24)
    normalised: dict[Id, Number] = Field(default_factory=dict, max_length=12)


OVERRIDES = (
    "parameters",
    "coefficients",
    "weights",
    "thresholds",
    "inputs",
    "normalised",
)


def kind(value):
    return (
        "boolean" if type(value) is bool else "text" if type(value) is str else "number"
    )


def check_range(value, lo, hi):
    if (
        kind(value) != "number"
        or lo is not None
        and value < lo
        or hi is not None
        and value > hi
        or lo is not None
        and hi is not None
        and lo > hi
    ):
        raise ValueError("value_out_of_range")


def input_spec(model, definitions, dependencies):
    source = {item["id"]: item for item in definitions}
    if not set(model["features"]) <= source.keys():
        raise ValueError("feature_missing")
    types = {key: source[key]["data_type"] for key in model["features"]}
    units = {key: source[key]["unit"] for key in types}
    for key, item in dependencies.items():
        types[key] = "text" if item["result_type"] == "category" else "number"
        units[key] = None if item["result_type"] == "rank" else item["output_unit"]
    for key, item in (model["parameters"] | model["coefficients"]).items():
        types[key] = kind(item["value"])
        units[key] = item["unit"]
    return types, units


def prepare_programs(model, types, units):
    currency = normalised_currency(model["currency"])
    output = unit(model["output_unit"], currency)
    result_type = model["result_type"]
    program = condition = None
    conditions = {}
    if model["expression"]:
        program = compile_expression(
            model["expression"], types, units, strict_units=True, currency=currency
        )
        if program.dimension != output:
            raise ValueError("output_unit_mismatch")
        if program.kind != ("text" if result_type == "category" else "number"):
            raise ValueError("output_type_mismatch")
    if result_type == "money" and (not currency or output != unit(currency)):
        raise ValueError("money_currency_required")
    if (
        result_type in {"index", "score", "coefficient", "rank", "category"}
        or model["factors"]
    ) and output != ONE:
        raise ValueError("dimensionless_required")
    for key, rule in model["coefficients"].items():
        if model["model_type"] == "adjustment" and unit(rule["unit"], currency) != (
            ONE if rule["operation"] == "multiply" else output
        ):
            raise ValueError("adjustment_unit_mismatch")
        if rule["condition"]:
            condition = compile_expression(
                rule["condition"],
                {**types, "base_value": "number"},
                {**units, "base_value": model["output_unit"]},
                strict_units=True,
                currency=currency,
            )
            if condition.kind != "boolean":
                raise ValueError("condition_type")
            conditions[key] = condition
    for key in model["constraints"]:
        if types.get(key) != "number":
            raise ValueError("numeric_constraint_required")
    for key, value in model["imputation"].items():
        if key not in model["features"] or kind(value) != types[key]:
            raise ValueError("invalid_imputation")
        if key in model["constraints"]:
            check_range(value, *model["constraints"][key])
    for rule in model["factors"].values():
        if types.get(rule["input"]) != "number":
            raise ValueError("factor_requires_number")
    if model["factors"]:
        weights(model, {})
    return program, conditions


def weights(model, overrides):
    active = {
        key: (overrides.get(key, 1 if model["equal_weights"] else rule["weight"]))
        for key, rule in model["factors"].items()
        if rule["enabled"]
    }
    if not active or min(active.values()) < 0 or sum(active.values()) <= 0:
        raise ValueError("weight_sum")
    return active


def validate_scenario(model, types, scenario):
    if scenario["kind"] == "baseline" and any(scenario[key] for key in OVERRIDES):
        raise ValueError("baseline_changes")
    supported = {
        "parameters": model["parameters"],
        "coefficients": model["coefficients"],
        "weights": {
            key: rule for key, rule in model["factors"].items() if rule["enabled"]
        },
        "thresholds": {
            key: rule
            for key, rule in model["factors"].items()
            if rule["method"] == "threshold"
        },
        "inputs": dict.fromkeys(model["features"]),
        "normalised": model["factors"],
    }
    for field in OVERRIDES:
        if not scenario[field].keys() <= supported[field].keys():
            raise ValueError("scenario_unknown_input")
    for field in ("parameters", "coefficients"):
        for key, value in scenario[field].items():
            rule = supported[field][key]
            if kind(rule["value"]) != kind(value):
                raise ValueError("scenario_type")
            if rule["minimum"] is not None or rule["maximum"] is not None:
                check_range(value, rule["minimum"], rule["maximum"])
    for key, value in scenario["inputs"].items():
        if kind(value) != types[key]:
            raise ValueError("scenario_type")
        if key in model["constraints"]:
            check_range(value, *model["constraints"][key])
    for key, value in scenario["normalised"].items():
        if model["factors"][key]["method"] != "z_score":
            check_range(value, 0, 1)
    if model["factors"]:
        weights(model, scenario["weights"])


def formula_reason(error):
    value = str(error)
    if (
        isinstance(error, (FormulaError, ValueError))
        and value.isascii()
        and value.replace("_", "").isalnum()
        and len(value) <= 60
    ):
        return value
    return "invalid_definition"
