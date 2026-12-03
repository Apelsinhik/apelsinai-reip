"""Typed, bounded expressions over the feature catalogue."""

import ast
import math
import operator
from dataclasses import dataclass
from typing import Literal

from .math_units import ONE, Unit, UnitError, same_units, unit

Kind = Literal["number", "text", "boolean"]
Node = tuple
ARITHMETIC = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
CONVERSIONS = {
    "to_sotka": (0.01, "m²", "сотка"),
    "sotka_to_m2": (100, "сотка", "m²"),
    "ha_to_m2": (10000, "га", "m²"),
    "km_to_m": (1000, "км", "м"),
    "m_to_km": (0.001, "m", "km"),
    "percent_to_ratio": (0.01, "%", "1"),
}
FUNCTIONS = {
    "abs": (1, abs),
    "min": (2, min),
    "max": (2, max),
    "clip": (3, lambda x, lo, hi: min(max(x, lo), hi)),
}


class FormulaError(ValueError):
    pass


@dataclass(frozen=True)
class Program:
    kind: Kind
    dependencies: tuple[str, ...]
    expression: Node
    unit: str | None = None
    dimension: Unit | None = None


def compile_expression(
    source: str,
    types: dict[str, Kind],
    units: dict[str, str] | None = None,
    *,
    strict_units: bool = False,
    currency: str | None = None,
) -> Program:
    if not source or len(source) > 512:
        raise FormulaError("length")
    try:
        expression = ast.parse(source, mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        raise FormulaError("syntax") from None
    if sum(1 for _ in ast.walk(expression)) > 100:
        raise FormulaError("complexity")
    dependencies = set()
    units = units or {}
    dimensions = {}

    def typed(node, depth=0) -> tuple[Kind, Node]:
        if strict_units and depth > 16:
            raise FormulaError("expression_depth")

        def parse(child):
            return typed(child, depth + 1)

        def dim(child):
            return dimensions.get(id(child), ONE)

        def result(kind, value, dimension=ONE):
            if strict_units:
                dimensions[id(node)] = dimension
            return kind, value

        if isinstance(node, ast.Name) and node.id in types:
            dependencies.add(node.id)
            return result(
                types[node.id],
                ("field", node.id),
                unit(units.get(node.id), currency) if strict_units else ONE,
            )
        if isinstance(node, ast.Constant):
            value = node.value
            if type(value) is bool:
                return "boolean", ("constant", value)
            if (
                type(value) in (int, float)
                and abs(value) <= 10**14
                and math.isfinite(value)
            ):
                return "number", ("constant", float(value))
            if type(value) is str and len(value) <= 80 and chr(0) not in value:
                return "text", ("constant", value)
        if (
            strict_units
            and isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Pow)
        ):
            left, a = parse(node.left)
            right, b = parse(node.right)
            exponent = (
                b[1]
                if b[0] == "constant"
                else -b[2][1]
                if b[:2] == ("unary", operator.neg) and b[2][0] == "constant"
                else None
            )
            if (
                left == right == "number"
                and type(exponent) is float
                and exponent.is_integer()
                and -4 <= exponent <= 4
            ):
                return result(
                    "number",
                    ("op", operator.pow, a, b),
                    dim(node.left).power(int(exponent)),
                )
            raise FormulaError("power_exponent")
        if isinstance(node, ast.BinOp) and (op := ARITHMETIC.get(type(node.op))):
            left, a = parse(node.left)
            right, b = parse(node.right)
            if left == right == "number":
                dimension = ONE
                if strict_units:
                    lunit, runit = dim(node.left), dim(node.right)
                    if op is operator.truediv and b == ("constant", 0.0):
                        raise FormulaError("division_by_zero")
                    dimension = (
                        lunit.combine(runit, -1 if op is operator.truediv else 1)
                        if op in (operator.mul, operator.truediv)
                        else same_units(lunit, runit)
                    )
                return result("number", ("op", op, a, b), dimension)
        if isinstance(node, ast.UnaryOp):
            kind, expr = parse(node.operand)
            if isinstance(node.op, ast.Not) and kind == "boolean":
                return kind, ("unary", operator.not_, expr)
            if isinstance(node.op, ast.USub) and kind == "number":
                return result(kind, ("unary", operator.neg, expr), dim(node.operand))
        if (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and (op := COMPARISONS.get(type(node.ops[0])))
        ):
            left, a = parse(node.left)
            right, b = parse(node.comparators[0])
            if left == right and (left == "number" or op in (operator.eq, operator.ne)):
                if strict_units:
                    same_units(dim(node.left), dim(node.comparators[0]))
                return "boolean", ("op", op, a, b)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            arguments = [parse(item) for item in node.values]
            if all(kind == "boolean" for kind, _ in arguments):
                return "boolean", (
                    "logic",
                    isinstance(node.op, ast.And),
                    tuple(expr for _, expr in arguments),
                )
        if isinstance(node, ast.IfExp):
            condition, c = parse(node.test)
            left, a = parse(node.body)
            right, b = parse(node.orelse)
            if condition == "boolean" and left == right:
                dimension = (
                    same_units(dim(node.body), dim(node.orelse))
                    if strict_units
                    else ONE
                )
                return result(left, ("if", c, a, b), dimension)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
        ):
            name = node.func.id
            if name == "coalesce" and len(node.args) == 2:
                left, a = parse(node.args[0])
                right, b = parse(node.args[1])
                if left == right:
                    dimension = (
                        same_units(*(dim(arg) for arg in node.args))
                        if strict_units
                        else ONE
                    )
                    return result(left, ("coalesce", a, b), dimension)
            if (
                strict_units
                and name in FUNCTIONS
                and len(node.args) == FUNCTIONS[name][0]
            ):
                operands = [parse(arg) for arg in node.args]
                if all(kind == "number" for kind, _ in operands):
                    return result(
                        "number",
                        ("function", name, tuple(arg for _, arg in operands)),
                        same_units(*(dim(arg) for arg in node.args)),
                    )
            if name in CONVERSIONS and len(node.args) == 1:
                kind, expr = parse(node.args[0])
                multiplier, origin, target = CONVERSIONS[name]
                if kind == "number" and (
                    dim(node.args[0]) == unit(origin, currency)
                    if strict_units
                    else isinstance(node.args[0], ast.Name)
                    and units.get(node.args[0].id) == origin
                ):
                    return result(
                        kind,
                        ("op", operator.mul, expr, ("constant", multiplier)),
                        unit(target, currency) if strict_units else ONE,
                    )
        raise FormulaError("operation_or_type")

    try:
        kind, parsed = typed(expression.body)
    except UnitError as error:
        raise FormulaError(str(error)) from None
    if strict_units and len(dependencies) > 24:
        raise FormulaError("dependency_limit")
    output_unit = None
    if isinstance(expression.body, ast.Call) and isinstance(
        expression.body.func, ast.Name
    ):
        conversion = CONVERSIONS.get(expression.body.func.id)
        output_unit = conversion[2] if conversion else None
    return Program(
        kind,
        tuple(sorted(dependencies)),
        parsed,
        output_unit,
        dimensions.get(id(expression.body), ONE) if strict_units else None,
    )


def evaluate(program: Program, values: dict, faults: list | None = None):
    def invalid(code):
        if faults is not None:
            faults.append(code)

    def checked(result):
        if type(result) in (int, float) and (
            abs(result) > 10**14 or not math.isfinite(result)
        ):
            return invalid("numeric_limit")
        return result

    def resolve(node):
        op, *arguments = node
        if op == "field":
            return values.get(arguments[0])
        if op == "constant":
            return arguments[0]
        if op == "if":
            test = resolve(arguments[0])
            return None if test is None else resolve(arguments[1 if test else 2])
        if op == "coalesce":
            first = resolve(arguments[0])
            return resolve(arguments[1]) if first is None else first
        if op == "logic":
            desired, operands = arguments
            missing = False
            for expr in operands:
                result = resolve(expr)
                if result is None:
                    missing = True
                elif result is not desired:
                    return not desired
            return None if missing else desired
        if op == "unary":
            method, expr = arguments
            result = resolve(expr)
            return None if result is None else method(result)
        if op == "function":
            name, operands = arguments
            resolved = [resolve(expr) for expr in operands]
            if any(value is None for value in resolved):
                return None
            if name == "clip" and resolved[1] > resolved[2]:
                return invalid("invalid_range")
            return checked(FUNCTIONS[name][1](*resolved))
        method, a, b = arguments
        left, right = resolve(a), resolve(b)
        if left is None or right is None:
            return None
        try:
            result = method(left, right)
        except ZeroDivisionError:
            return invalid("division_by_zero")
        except (OverflowError, TypeError):
            return invalid("numeric_limit")
        return checked(result)

    return resolve(program.expression)


def dependency_order(graph: dict[str, tuple[str, ...]], chosen: list[str]) -> list[str]:
    order = []
    complete = set()
    in_progress = set()

    def visit(key):
        if key in in_progress:
            raise FormulaError("cyclic_dependency")
        if key in complete:
            return
        if key not in graph:
            raise FormulaError("unknown_dependency")
        in_progress.add(key)
        for dependency in graph[key]:
            visit(dependency)
        in_progress.remove(key)
        complete.add(key)
        order.append(key)

    for name in chosen:
        visit(name)
    return order
