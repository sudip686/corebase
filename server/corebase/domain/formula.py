"""Validation & calculation formula language (docs: 06-validation-formula-language). Pure, sandboxed.

Grammar: or/and/not, comparisons (= != < <= > >=), + - * /, numbers, 'text', true/false/null,
{Input} references, ident(args) calls, ( ) and [ ] grouping. Functions are case-sensitive.
No Python eval is used; formulas are parsed into a small AST and interpreted.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable


class FormulaError(ValueError):
    pass


TOKEN = re.compile(r"""\s*(?:
    (?P<num>\d+(?:\.\d+)?|\.\d+) |
    (?P<str>'(?:[^'\\]|\\.)*') |
    (?P<input>\{[^{}]+\}) |
    (?P<op><=|>=|!=|=|<|>|\+|-|\*|/|\(|\)|\[|\]|,) |
    (?P<id>[A-Za-z_][A-Za-z0-9_]*)
)""", re.X)


def tokenize(src: str) -> list[tuple[str, str]]:
    out, i = [], 0
    src = src or ""
    while i < len(src):
        if src[i].isspace():
            i += 1
            continue
        m = TOKEN.match(src, i)
        if not m or m.end() == i:
            raise FormulaError(f"Unexpected character '{src[i]}' at position {i + 1}")
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        i = m.end()
    out.append(("end", ""))
    return out


@dataclass
class Node:
    kind: str
    value: Any = None
    args: list = field(default_factory=list)


class Parser:
    def __init__(self, src: str):
        self.t = tokenize(src)
        self.i = 0

    def peek(self):
        return self.t[self.i]

    def take(self, value=None):
        k, v = self.t[self.i]
        if value is not None and v != value:
            raise FormulaError(f"Expected '{value}' but found '{v or 'end of formula'}'")
        self.i += 1
        return k, v

    def parse(self) -> Node:
        n = self.or_()
        if self.peek()[0] != "end":
            raise FormulaError(f"Unexpected '{self.peek()[1]}'")
        return n

    def or_(self):
        n = self.and_()
        while self.peek() == ("id", "or"):
            self.take()
            n = Node("or", args=[n, self.and_()])
        return n

    def and_(self):
        n = self.not_()
        while self.peek() == ("id", "and"):
            self.take()
            n = Node("and", args=[n, self.not_()])
        return n

    def not_(self):
        if self.peek() == ("id", "not"):
            self.take()
            return Node("not", args=[self.not_()])
        return self.cmp()

    def cmp(self):
        n = self.sum()
        if self.peek()[1] in ("=", "!=", "<", "<=", ">", ">="):
            op = self.take()[1]
            n = Node("cmp", op, [n, self.sum()])
        return n

    def sum(self):
        n = self.term()
        while self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            n = Node("bin", op, [n, self.term()])
        return n

    def term(self):
        n = self.unary()
        while self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            n = Node("bin", op, [n, self.unary()])
        return n

    def unary(self):
        if self.peek()[1] == "-":
            self.take()
            return Node("neg", args=[self.unary()])
        return self.factor()

    def factor(self):
        k, v = self.peek()
        if k == "num":
            self.take()
            return Node("lit", Decimal(v))
        if k == "str":
            self.take()
            return Node("lit", v[1:-1].replace("\\'", "'"))
        if k == "input":
            self.take()
            return Node("input", v[1:-1].strip())
        if v in ("(", "["):
            self.take()
            n = self.or_()
            self.take(")" if v == "(" else "]")
            return n
        if k == "id":
            self.take()
            if v in ("true", "false"):
                return Node("lit", v == "true")
            if v == "null":
                return Node("lit", None)
            if self.peek()[1] != "(":
                raise FormulaError(f"Unknown word '{v}'. Use {{{v}}} to refer to an input.")
            self.take("(")
            args = []
            if self.peek()[1] != ")":
                args.append(self.or_())
                while self.peek()[1] == ",":
                    self.take()
                    args.append(self.or_())
            self.take(")")
            if v not in FUNCS:
                raise FormulaError(f"Unknown function '{v}'")
            return Node("call", v, args)
        raise FormulaError(f"Unexpected '{v or 'end of formula'}'")


def compile_formula(src: str) -> Node:
    return Parser(src).parse()


def inputs_of(node: Node) -> set[str]:
    out = {node.value} if node.kind == "input" else set()
    for a in node.args:
        out |= inputs_of(a)
    return out


# ---------------------------------------------------------------- evaluation
def _num(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return Decimal(int(v))
    if isinstance(v, Decimal):
        return v
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    if not d.is_finite() or (d != 0 and not (-30 <= d.adjusted() <= 15)):
        return None
    return d


def _date(v):
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _empty(v):
    return v is None or (isinstance(v, str) and v.strip() == "")


def _cmp(op, a, b):
    if a is None or b is None:
        if op == "=":
            return _empty(a) and _empty(b)
        if op == "!=":
            return not (_empty(a) and _empty(b))
        return False
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None and not isinstance(a, bool) and not isinstance(b, bool):
        a, b = na, nb
    elif _date(a) and _date(b) and not isinstance(a, (bool, Decimal)) and not isinstance(b, (bool, Decimal)):
        a, b = _date(a), _date(b)
    else:
        a, b = str(a), str(b)
    return {"=": a == b, "!=": a != b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]


@dataclass
class Context:
    values: dict                         # input name -> value (row/header)
    header: dict = field(default_factory=dict)
    prev: dict | None = None
    next: dict | None = None
    list_meta: Callable[[str, Any, str], Any] | None = None


def _fn_round(x, n=0):
    x = _num(x)
    return None if x is None else round(x, int(_num(n) or 0))


FUNCS: dict[str, Callable] = {
    "isEmpty": lambda c, x: _empty(x),
    "isNotEmpty": lambda c, x: not _empty(x),
    "abs": lambda c, x: None if _num(x) is None else abs(_num(x)),
    "round": lambda c, x, n=0: _fn_round(x, n),
    "floor": lambda c, x: None if _num(x) is None else Decimal(math.floor(_num(x))),
    "ceil": lambda c, x: None if _num(x) is None else Decimal(math.ceil(_num(x))),
    "min": lambda c, *xs: min((_num(x) for x in xs if _num(x) is not None), default=None),
    "max": lambda c, *xs: max((_num(x) for x in xs if _num(x) is not None), default=None),
    "sqrt": lambda c, x: None if _num(x) is None or _num(x) < 0 else _num(x).sqrt(),
    "pow": lambda c, x, y: None if _num(x) is None or _num(y) is None else Decimal(str(float(_num(x)) ** float(_num(y)))),
    "len": lambda c, s: Decimal(len("" if s is None else str(s))),
    "upper": lambda c, s: "" if s is None else str(s).upper(),
    "lower": lambda c, s: "" if s is None else str(s).lower(),
    "contains": lambda c, s, t: str(t) in ("" if s is None else str(s)),
    "startsWith": lambda c, s, t: ("" if s is None else str(s)).startswith(str(t)),
    "matches": lambda c, s, rx: _safe_match(str(rx), "" if s is None else str(s)),
    "inList": lambda c, x, *opts: any(_cmp("=", x, o) for o in opts),
    "today": lambda c: date.today().isoformat(),
    "dateDiff": lambda c, a, b, unit="'days'": _date_diff(a, b, unit),
    "ifThen": None,  # lazy, handled in evaluate
    "prevRow": None,
    "nextRow": None,
    "headerValue": lambda c, name: c.header.get(str(name)),
    "listMeta": lambda c, x, col: c.list_meta(None, x, str(col)) if c.list_meta else None,
}


_NESTED_QUANT = re.compile(r"\([^)]*[+*][^)]*\)\s*[+*{]")


def _safe_match(rx: str, s: str) -> bool:
    """Regex match with guards against catastrophic backtracking (nested quantifiers) and long input."""
    if len(rx) > 200 or _NESTED_QUANT.search(rx) or re.search(r"\\\d", rx):
        raise FormulaError("This pattern is not allowed (nested repetition or back-references).")
    return re.fullmatch(rx, s[:1000]) is not None


def _date_diff(a, b, unit):
    da, db = _date(a), _date(b)
    if not da or not db:
        return None
    days = (db - da).days
    u = str(unit).strip("'").lower()
    return Decimal(days) if u.startswith("day") else Decimal(days) / Decimal(7) if u.startswith("week") else Decimal(days) / Decimal("365.25")


def evaluate(node: Node, ctx: Context, _depth: int = 0) -> Any:
    """Evaluate a compiled formula; any arithmetic/regex/recursion failure becomes FormulaError."""
    if _depth == 0:
        try:
            return _evaluate(node, ctx)
        except FormulaError:
            raise
        except (ArithmeticError, re.error, RecursionError, ValueError, TypeError, OverflowError) as e:
            raise FormulaError(f"Cannot evaluate: {type(e).__name__}") from None
    return _evaluate(node, ctx)


def _evaluate(node: Node, ctx: Context) -> Any:
    evaluate = lambda n, c: _evaluate(n, c)  # noqa: E731,F811  (inner calls skip the wrapper)
    k = node.kind
    if k == "lit":
        return node.value
    if k == "input":
        if node.value not in ctx.values:
            raise FormulaError(f"Unknown input {{{node.value}}}")
        return ctx.values[node.value]
    if k == "or":
        return bool(evaluate(node.args[0], ctx)) or bool(evaluate(node.args[1], ctx))
    if k == "and":
        return bool(evaluate(node.args[0], ctx)) and bool(evaluate(node.args[1], ctx))
    if k == "not":
        return not bool(evaluate(node.args[0], ctx))
    if k == "cmp":
        return _cmp(node.value, evaluate(node.args[0], ctx), evaluate(node.args[1], ctx))
    if k == "neg":
        v = _num(evaluate(node.args[0], ctx))
        return None if v is None else -v
    if k == "bin":
        a, b = evaluate(node.args[0], ctx), evaluate(node.args[1], ctx)
        if node.value == "+" and (isinstance(a, str) and _num(a) is None or isinstance(b, str) and _num(b) is None):
            return ("" if a is None else str(a)) + ("" if b is None else str(b))
        na, nb = _num(a), _num(b)
        if na is None or nb is None:
            return None
        if node.value == "/":
            return None if nb == 0 else na / nb
        return {"+": na + nb, "-": na - nb, "*": na * nb}[node.value]
    if k == "call":
        name = node.value
        if name == "ifThen":
            if len(node.args) != 3:
                raise FormulaError("ifThen needs 3 arguments: ifThen(condition, then, else)")
            return evaluate(node.args[1] if evaluate(node.args[0], ctx) else node.args[2], ctx)
        if name in ("prevRow", "nextRow"):
            if len(node.args) != 1 or node.args[0].kind != "input":
                raise FormulaError(f"{name} needs one input, e.g. {name}({{To}})")
            row = ctx.prev if name == "prevRow" else ctx.next
            return None if row is None else row.get(node.args[0].value)
        args = [evaluate(a, ctx) for a in node.args]
        try:
            return FUNCS[name](ctx, *args)
        except TypeError:
            raise FormulaError(f"Wrong number of arguments for {name}") from None
    raise FormulaError(f"Cannot evaluate {k}")


def check(src: str, inputs: set[str]) -> list[str]:
    """Return problems with a formula (syntax, unknown inputs) for the editor."""
    try:
        node = compile_formula(src)
    except FormulaError as e:
        return [str(e)]
    unknown = sorted(inputs_of(node) - set(inputs))
    return [f"Unknown input {{{u}}}" for u in unknown]


def format_value(v) -> Any:
    """Calculated value → stored representation (canonical decimal text, bool, text)."""
    if isinstance(v, Decimal):
        s = format(v.normalize(), "f")
        return s if "." not in s else s.rstrip("0").rstrip(".")
    return v
