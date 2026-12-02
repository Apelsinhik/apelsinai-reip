"""Typed, bounded expressions over the feature catalogue."""

import ast
import math
import operator
from dataclasses import dataclass
from typing import Literal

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
}


class FormulaError(ValueError):
    pass


@dataclass(frozen=True)
class Program:
    kind: Kind
    dependencies: tuple[str, ...]
    expression: Node
    unit: str | None = None


def compile_expression(
    source: str, types: dict[str, Kind], units: dict[str, str] | None = None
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

    def typed(node) -> tuple[Kind, Node]:
        if isinstance(node, ast.Name) and node.id in types:
            dependencies.add(node.id)
            return types[node.id], ("field", node.id)
        if isinstance(node, ast.Constant):
            value = node.value
            if type(value) is bool:
                return "boolean", ("constant", value)
            if (
                type(value) in (int, float)
                and math.isfinite(value)
                and abs(value) <= 10**14
            ):
                return "number", ("constant", float(value))
            if type(value) is str and len(value) <= 80 and chr(0) not in value:
                return "text", ("constant", value)
        if isinstance(node, ast.BinOp) and (op := ARITHMETIC.get(type(node.op))):
            left, a = typed(node.left)
            right, b = typed(node.right)
            if left == right == "number":
                return "number", ("op", op, a, b)
        if isinstance(node, ast.UnaryOp):
            kind, expr = typed(node.operand)
            if isinstance(node.op, ast.Not) and kind == "boolean":
                return kind, ("unary", operator.not_, expr)
            if isinstance(node.op, ast.USub) and kind == "number":
                return kind, ("unary", operator.neg, expr)
        if (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and (op := COMPARISONS.get(type(node.ops[0])))
        ):
            left, a = typed(node.left)
            right, b = typed(node.comparators[0])
            if left == right and (left == "number" or op in (operator.eq, operator.ne)):
                return "boolean", ("op", op, a, b)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            arguments = [typed(item) for item in node.values]
            if all(kind == "boolean" for kind, _ in arguments):
                return "boolean", (
                    "logic",
                    isinstance(node.op, ast.And),
                    tuple(expr for _, expr in arguments),
                )
        if isinstance(node, ast.IfExp):
            condition, c = typed(node.test)
            left, a = typed(node.body)
            right, b = typed(node.orelse)
            if condition == "boolean" and left == right:
                return left, ("if", c, a, b)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and not node.keywords
        ):
            name = node.func.id
            if name == "coalesce" and len(node.args) == 2:
                left, a = typed(node.args[0])
                right, b = typed(node.args[1])
                if left == right:
                    return left, ("coalesce", a, b)
            if name in CONVERSIONS and len(node.args) == 1:
                kind, expr = typed(node.args[0])
                multiplier, origin, _ = CONVERSIONS[name]
                if (
                    kind == "number"
                    and isinstance(node.args[0], ast.Name)
                    and units.get(node.args[0].id) == origin
                ):
                    return kind, ("op", operator.mul, expr, ("constant", multiplier))
        raise FormulaError("operation_or_type")

    kind, parsed = typed(expression.body)
    unit = None
    if isinstance(expression.body, ast.Call) and isinstance(
        expression.body.func, ast.Name
    ):
        conversion = CONVERSIONS.get(expression.body.func.id)
        unit = conversion[2] if conversion else None
    return Program(kind, tuple(sorted(dependencies)), parsed, unit)


def evaluate(program: Program, values: dict):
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
        method, a, b = arguments
        left, right = resolve(a), resolve(b)
        if left is None or right is None:
            return None
        try:
            result = method(left, right)
        except (ZeroDivisionError, OverflowError, TypeError):
            return None
        return (
            None
            if type(result) in (int, float)
            and (not math.isfinite(result) or abs(result) > 10**14)
            else result
        )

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
