#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Count with me: exact arithmetic, so you never have to guess a sum in your head. Give an expression like '17 * 23', '(42 - 7) / 5', '2 ** 10', 'sqrt(2)', '15% of 80' or 'round(100 / 7, 2)'. Several at once: separate them with ';'. Knows + - * / // % ** ( ), pi, e, and abs, round, min, max, sqrt, sin, cos, tan (degrees), log (natural, or log(x, base)), log10, exp, floor, ceil. Use names you set earlier in the same call: 'a = 3; b = 4; sqrt(a**2 + b**2)'.","parameters":{"type":"object","properties":{"expression":{"type":"string","maxLength":500,"description":"What to count, for example '(1200 - 250) * 1.2'."}},"required":["expression"],"additionalProperties":false},"timeout":5}
"""Drop-in calculator for Noobs (Lynx named it, 2026-12-09).

Safe: the expression is parsed with ``ast`` and only numbers, the listed
operators and functions are evaluated - never ``eval``. Powers and results are
bounded so no expression can eat the CPU or memory. Reads one JSON object on
stdin, prints one JSON object.
"""

import ast
import json
import math
import operator
import re
import sys

MAX_LEN = 500
MAX_EXPONENT = 1000
MAX_ABS = 1e300
MAX_STEPS = 400

BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
          ast.Pow: operator.pow}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _deg(f):
    return lambda x: f(math.radians(x))


def _log(x, base=None):
    return math.log(x) if base is None else math.log(x, base)


FUNCTIONS = {"abs": abs, "round": round, "min": min, "max": max, "sqrt": math.sqrt,
             "sin": _deg(math.sin), "cos": _deg(math.cos), "tan": _deg(math.tan),
             "log": _log, "log10": math.log10, "exp": math.exp, "floor": math.floor, "ceil": math.ceil}
CONSTANTS = {"pi": math.pi, "e": math.e}
NAME = re.compile(r"[a-z_][a-z0-9_]{0,23}")


class Counter:
    def __init__(self):
        self.names: dict[str, float] = {}
        self.steps = 0

    def value(self, node):
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise ValueError("that is too long to count in one go; split it with ';'")
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in self.names:
                return self.names[node.id]
            if node.id in CONSTANTS:
                return CONSTANTS[node.id]
            raise ValueError(f"I don't know '{node.id}'")
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY:
            return self.check(UNARY[type(node.op)](self.value(node.operand)))
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            left, right = self.value(node.left), self.value(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError(f"powers above {MAX_EXPONENT} are too big")
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                raise ValueError("division by zero")
            return self.check(BINARY[type(node.op)](left, right))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in FUNCTIONS and not node.keywords):
            args = [self.value(a) for a in node.args]
            try:
                return self.check(FUNCTIONS[node.func.id](*args))
            except TypeError:
                raise ValueError(f"{node.func.id} got the wrong number of numbers") from None
        raise ValueError("I can only count numbers with + - * / // % ** ( ) and the listed functions")

    @staticmethod
    def check(result):
        if isinstance(result, complex):
            raise ValueError("the answer is not a real number")
        if isinstance(result, float) and not math.isfinite(result) or abs(result) > MAX_ABS:
            raise ValueError("the answer is too big")
        return result

    def part(self, text: str):
        text = text.strip()
        text = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s+", r"(\1/100)*", text, flags=re.I)
        name = None
        m = re.fullmatch(r"([a-z_][a-z0-9_]*)\s*=(?!=)\s*(.+)", text, flags=re.S)
        if m:
            name, text = m.group(1), m.group(2)
            if not NAME.fullmatch(name) or name in FUNCTIONS or name in CONSTANTS:
                raise ValueError(f"'{name}' can't be used as a name")
        try:
            tree = ast.parse(text.replace("^", "**").replace("×", "*").replace("÷", "/"), mode="eval")
        except SyntaxError:
            raise ValueError(f"I can't read '{text}'") from None
        result = self.value(tree.body)
        if name:
            self.names[name] = result
        return name, result


def tidy(x):
    if isinstance(x, float) and x.is_integer() and abs(x) < 1e15:
        return int(x)
    if isinstance(x, float):
        return float(f"{x:.12g}")
    return x


def count(expression: str) -> dict:
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("give me an expression, like '17 * 23'")
    if len(expression) > MAX_LEN:
        raise ValueError(f"keep it under {MAX_LEN} characters")
    counter, lines, last = Counter(), [], None
    for part in [p for p in expression.split(";") if p.strip()]:
        name, result = counter.part(part)
        last = tidy(result)
        lines.append(f"{name} = {last}" if name else f"{part.strip()} = {last}")
    return {"ok": True, "result": last, "steps": lines, "sentence": lines[-1]}


def main() -> int:
    try:
        request = json.loads(sys.stdin.read(4096) or "{}")
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        result = count(request.get("expression"))
    except (ValueError, OverflowError, ZeroDivisionError, RecursionError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
