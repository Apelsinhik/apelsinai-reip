"""Deterministic calculations over admitted feature matrices."""

import json
import math
import sys
from collections import Counter
from decimal import Decimal
from statistics import fmean, median, pstdev
from time import process_time

from .feature_formula import evaluate
from .math_models import OVERRIDES, prepare_programs, validate_scenario, weights

ENGINE = "math-model-v1"
MAX_SWEEP_POINTS = 81
MAX_WORK = 400_000


def empty_scenario():
    return {"kind": "user", **{key: {} for key in OVERRIDES}}


def reference(model, rows, cohort):
    basis = {}
    for key, factor in model["factors"].items():
        method = factor["method"]
        values = [
            row[factor["input"]]
            for row in rows
            if factor["input"] in row and number(row[factor["input"]])
        ]
        low = min(values) if values else None
        high = max(values) if values else None
        avg = fmean(values) if values else None
        sigma = pstdev(values) if values else None
        if factor["enabled"] and method in {"min_max", "z_score"} and not values:
            raise ValueError("normalization_reference_required")
        basis[key] = {
            "method": method,
            "cohort": cohort,
            "minimum": low,
            "maximum": high,
            "mean": avg,
            "std": sigma,
            "count": len(values),
            "parameters": {
                key: value
                for key, value in factor.items()
                if key not in {"weight", "enabled"}
            },
            "version": 1,
        }
    return basis


def number(value):
    return type(value) in (float, int) and abs(value) <= 10**14 and math.isfinite(value)


def normalize(raw, factor, basis, threshold):
    if raw is None:
        return None, "missing_input"
    method = factor["method"]
    reversed_direction = factor["direction"] == "cost"
    warning = None
    if method in {"fixed", "min_max"}:
        lower, upper = (
            (factor["lower"], factor["upper"])
            if method == "fixed"
            else (basis["minimum"], basis["maximum"])
        )
        if lower == upper:
            return None, "constant_reference"
        fraction = (raw - lower) / (upper - lower)
        if not 0 <= fraction <= 1:
            warning = "outside_range"
            if factor["out_of_range"] == "unknown":
                return None, warning
        value = max(0, min(1, fraction))
    elif method == "z_score":
        if not basis["std"]:
            return None, "constant_reference"
        value = (raw - basis["mean"]) / basis["std"]
        return (-value if reversed_direction else value), None
    elif method == "threshold":
        value = float(raw >= threshold)
    elif method == "scoring":
        eligible = [score for level, score in factor["steps"] if raw >= level]
        value = eligible[-1] if eligible else 0.0
    else:
        if raw < 0:
            return None, "outside_range"
        value = 1 - 1 / (1 + raw / factor["scale"])
    return (1 - value if reversed_direction else value), warning


def _inputs(row, node, scenario, computed):
    model = node["definition"]
    values = {key: row[key] for key in model["features"]}
    issues = []
    for key, original in values.items():
        value = scenario["inputs"].get(key, original)
        if key in model["constraints"] and value is not None:
            lo, hi = model["constraints"][key]
            if not lo <= value <= hi:
                issues.append("invalid_input_range:" + key)
                value = None
        if value is None and key in model["imputation"]:
            value = model["imputation"][key]
            issues.append("imputed:" + key)
        values[key] = value
    values.update(
        {alias: computed[identity] for alias, identity in model["dependencies"].items()}
    )
    for field in ("parameters", "coefficients"):
        values.update(
            {
                key: scenario[field].get(key, entry["value"])
                for key, entry in model[field].items()
            }
        )
    return values, issues


def _index(values, node, scenario, issues):
    model = node["definition"]
    active = weights(model, scenario["weights"])
    total = sum(active.values())
    factors = []
    for key, weight in active.items():
        raw = values[model["factors"][key]["input"]]
        factor = model["factors"][key]
        if key in scenario["normalised"]:
            score, warning = scenario["normalised"][key], "scenario_normalised"
        else:
            score, warning = normalize(
                raw,
                factor,
                node["basis"][key],
                scenario["thresholds"].get(key, factor["threshold"]),
            )
        if score is not None and not number(score):
            score, warning = None, "numeric_limit"
        if warning:
            issues.append(warning + ":" + key)
        factors.append([key, raw, score, weight, weight / total, None, None])
    effective = sum(factor[3] for factor in factors if factor[2] is not None)
    coverage = effective / total
    if not effective or coverage < 1 - 1e-12 and model["missing"] != "redistribute":
        return None, factors, coverage
    if coverage < 1 - 1e-12:
        issues.append("weights_redistributed")
    for factor in factors:
        if factor[2] is not None:
            factor[5] = factor[3] / effective
            factor[6] = factor[5] * factor[2]
    score = sum(factor[6] for factor in factors if factor[6] is not None)
    if not number(score):
        issues.append("numeric_limit")
        return None, factors, coverage
    if model["result_type"] == "category":
        positive = [label for lower, label in model["categories"] if score >= lower]
        score = positive[-1] if positive else None
    return score, factors, coverage


def _adjust(result, values, model, conditions, issues):
    contributions = []
    for key in model["coefficient_order"]:
        before = result
        coefficient = model["coefficients"][key]
        condition = (
            evaluate(conditions[key], {**values, "base_value": result}, issues)
            if key in conditions
            else True
        )
        if condition is None:
            issues.append("condition_unknown:" + key)
            return None, contributions, 0.0
        if condition:
            value = values[key]
            result = (
                result * value
                if coefficient["operation"] == "multiply"
                else result + value
            )
            if coefficient["cap_min"] is not None:
                result = max(result, coefficient["cap_min"])
            if coefficient["cap_max"] is not None:
                result = min(result, coefficient["cap_max"])
            if not number(result):
                issues.append("adjustment_limit:" + key)
                return None, contributions, 0.0
        contributions.append(
            [key, before, values[key], result, result - before, bool(condition)]
        )
    return result, contributions, 1.0


def compiled(nodes):
    return {
        node["id"]: prepare_programs(node["definition"], node["types"], node["units"])
        for node in nodes
    }


def _row(source, nodes, programs, scenario):
    computed = {}
    inherited_coverage = {}
    for i, node in enumerate(nodes):
        model = node["definition"]
        changes = scenario if i == len(nodes) - 1 else empty_scenario()
        values, issues = _inputs(source, node, changes, computed)
        program, conditions = programs[node["id"]]
        contributions = []
        coverage = 1.0
        source_quality = source.get("__quality", "accepted")
        if source_quality != "accepted":
            issues.append("source_quality:" + source_quality)
        if source_quality != "accepted" and model["purpose"] == "predictive":
            result = None
            coverage = 0.0
        elif (
            model["currency"]
            and node["requires_currency"]
            and source["__currency"] != model["currency"]
        ):
            result = None
            coverage = 0.0
            issues.append("currency_mismatch")
        elif program is None:
            result, contributions, coverage = _index(values, node, changes, issues)
        else:
            result = evaluate(program, values, issues)
            if result is None:
                coverage = 0.0
            elif model["model_type"] == "adjustment":
                result, contributions, coverage = _adjust(
                    result, values, model, conditions, issues
                )
        if result is None:
            issues.append("missing_result")
            if model["missing"] == "reject":
                raise ValueError("missing_rejected")
        referenced = set(program.dependencies if program else ())
        referenced.update(
            factor["input"] for factor in model["factors"].values() if factor["enabled"]
        )
        for condition in conditions.values():
            referenced.update(condition.dependencies)
        for alias, dependency in model["dependencies"].items():
            if alias in referenced and inherited_coverage[dependency] < 1 - 1e-12:
                issues.append("dependency_partial:" + alias)
                coverage = min(coverage, inherited_coverage[dependency])
        computed[node["id"]] = result
        inherited_coverage[node["id"]] = coverage
    return {
        "source_row": source["source_row"],
        "value": result,
        "coverage": coverage,
        "contributions": contributions,
        "issues": issues,
    }


def _rank(rows):
    ordered = sorted(
        (row for row in rows if row["value"] is not None), key=lambda row: -row["value"]
    )
    last = None
    rank = 0
    for i, row in enumerate(ordered, 1):
        value = row["value"]
        if value != last:
            rank = i
        row.update(score=value, value=rank)
        last = value


def calculate(rows, nodes, programs, scenario):
    result = [_row(row, nodes, programs, scenario) for row in rows]
    if nodes[-1]["definition"]["result_type"] == "rank":
        _rank(result)
    return result


def summary(rows):
    values = [row["value"] for row in rows if row["value"] is not None]
    numeric = [value for value in values if number(value)]
    stats = {"minimum": None, "maximum": None, "mean": None, "median": None}
    distribution = []
    if numeric:
        low, high = min(numeric), max(numeric)
        stats.update(
            minimum=low, maximum=high, mean=fmean(numeric), median=median(numeric)
        )
        if low == high or (high - low) / 8 <= 0:
            distribution = [{"label": str(low), "count": len(numeric)}]
        else:
            width = (high - low) / 8
            counts = Counter(min(7, int((value - low) / width)) for value in numeric)
            distribution = [
                {
                    "label": f"{low + i * width:.4g} – {low + (i + 1) * width:.4g}",
                    "count": counts[i],
                }
                for i in range(8)
            ]
    elif values:
        distribution = [
            {"label": label, "count": n} for label, n in Counter(values).most_common(20)
        ]
    return {
        "rows": len(rows),
        "valid": len(values),
        "missing": len(rows) - len(values),
        "coverage": fmean(row["coverage"] for row in rows),
        **stats,
        "distribution": distribution,
        "quality": dict(
            Counter(issue.split(":")[0] for row in rows for issue in row["issues"])
        ),
    }


def delta(baseline, alternative):
    absolute = (
        alternative - baseline if number(baseline) and number(alternative) else None
    )
    ratio = (
        absolute / abs(baseline) * 100
        if absolute is not None and baseline != 0
        else None
    )
    return absolute, ratio if ratio is not None and math.isfinite(ratio) else None


def compare(baseline, alternative):
    output = []
    for left, right in zip(baseline, alternative, strict=True):
        if left["source_row"] != right["source_row"]:
            raise ValueError("comparison_scope")
        absolute, relative = delta(left["value"], right["value"])
        changes = (
            right["contributions"]
            if left["contributions"] != right["contributions"]
            else []
        )
        output.append(
            {
                **right,
                "baseline": left["value"],
                "absolute": absolute,
                "relative_pct": relative,
                "baseline_contributions": left["contributions"] if changes else [],
            }
        )
    return output


def grid(sweep):
    low, high, step = (
        Decimal(str(sweep[key])) for key in ("minimum", "maximum", "step")
    )
    if step <= 0 or low > high or (high - low) / step >= MAX_SWEEP_POINTS:
        raise ValueError("sensitivity_grid")
    count = int((high - low) // step)
    return [float(low + step * i) for i in range(count + 1)]


def _sensitivity(rows, nodes, programs, baseline, scenario, sweeps):
    node = nodes[-1]
    if node["definition"]["result_type"] == "category":
        raise ValueError("sensitivity_numeric_required")
    if len(rows) * len(nodes) * sum(len(grid(sweep)) for sweep in sweeps) > MAX_WORK:
        raise ValueError("sensitivity_budget")
    variants = []
    for sweep in sweeps:
        field, key = sweep["field"], sweep["key"]
        points = []
        for value in grid(sweep):
            option = {
                **scenario,
                "kind": "user",
                field: {**scenario[field], key: value},
            }
            validate_scenario(node["definition"], node["types"], option)
            calculated = calculate(rows, nodes, programs, option)
            pairs = [
                (a["value"], b["value"])
                for a, b in zip(baseline, calculated, strict=True)
                if number(a["value"]) and number(b["value"])
            ]
            start = fmean(a for a, b in pairs) if pairs else None
            current = fmean(b for a, b in pairs) if pairs else None
            absolute, relative = delta(start, current)
            points.append(
                {
                    "input": value,
                    "baseline": start,
                    "value": current,
                    "absolute": absolute,
                    "relative_pct": relative,
                    "matched": len(pairs),
                }
            )
        changes = [
            point["absolute"] for point in points if point["absolute"] is not None
        ]
        variants.append(
            {
                "field": field,
                "key": key,
                "points": points,
                "minimum_delta": min(changes) if changes else None,
                "maximum_delta": max(changes) if changes else None,
                "effect": max(map(abs, changes)) if changes else None,
            }
        )
    return sorted(
        variants,
        key=lambda item: -(item["effect"] if item["effect"] is not None else -1),
    )


def run(payload):
    rows, nodes, command = (payload[key] for key in ("rows", "nodes", "command"))
    programs = compiled(nodes)
    chosen = set(command.get("source_rows", []))
    selected = [row for row in rows if not chosen or row["source_row"] in chosen]
    if not selected or chosen and len(chosen) != len(selected):
        raise ValueError("unknown_source_row")
    scenario = payload.get("scenario") or empty_scenario()
    baseline = calculate(selected, nodes, programs, scenario)
    report = summary(baseline)
    if baseline and baseline[0]["contributions"]:
        report["example_contributions"] = baseline[0]["contributions"]
    if payload.get("alternative"):
        alternative = calculate(selected, nodes, programs, payload["alternative"])
        baseline = compare(baseline, alternative)
        report["alternative"] = summary(alternative)
        changes = [item for item in baseline if item["absolute"] is not None]
        report["comparison"] = {
            "matched": len(changes),
            "changed": sum(item["baseline"] != item["value"] for item in baseline),
            "mean_delta": fmean(item["absolute"] for item in changes)
            if changes
            else None,
            "examples": [
                {
                    key: item[key]
                    for key in (
                        "source_row",
                        "baseline",
                        "value",
                        "absolute",
                        "relative_pct",
                    )
                }
                for item in baseline[:40]
            ],
        }
    if command.get("sweeps"):
        report["sensitivity"] = _sensitivity(
            selected, nodes, programs, baseline, scenario, command["sweeps"]
        )
    return {"rows": baseline, "report": report, "engine": ENGINE}


if __name__ == "__main__":
    started = process_time()
    try:
        output = run(json.loads(sys.stdin.buffer.read()))
    except ValueError as error:
        from .math_models import formula_reason

        output = {"error": "math_" + formula_reason(error)}
    output["cpu_seconds"] = round(process_time() - started, 4)
    sys.stdout.buffer.write(
        json.dumps(
            output, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    )
