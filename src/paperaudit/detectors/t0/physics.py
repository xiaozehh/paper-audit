"""physics.bounds — physical and resource constraints (DET-02).

Rules live in config/physics.yaml (and domain packs under config/domains/*.yaml):

    rules:
      name:
        inputs: [q1, q2]                      # quantities
        check: "q1 <= 2*sqrt(2)*q2"            # safe expression, no eval()
        unless: "pipelining|pipelined"        # text regex: a stated benign mechanism
        note: "…"
    quantities:
      q1: {patterns: ["(?P<v>NUM)\\s*(?P<u>ps|ns)\\s+RMS"], units: {ps: 1e-12, ns: 1e-9}}

Quantity values come from two places only: the paper text through the declared patterns, and
``quantities.yaml`` in the run's work directory (filled by a person or an agent, each value with
a verbatim quote that must occur in the text — LLMs propose, the engine decides). A rule with a
missing input is not run and says which input is missing. When a quantity has several values,
a violation is reported only if *no* combination of values satisfies the check.
"""

from __future__ import annotations

import ast
import itertools
import math
import operator
import re
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from ...models import Anchor, Category, DetectorRun, Severity, Tier
from ..base import DetectorContext, register
from ..tablekit import make_run, new_finding

NUM = r"[-+]?\d+(?:\.\d+)?(?:\s*[×x]\s*10\s*\^?\s*[-−+]?\d+|[eE][-+]?\d+)?"
MAX_COMBOS = 256

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
        ast.Eq: operator.eq, ast.NotEq: operator.ne}
_FN: dict[str, Any] = {"sqrt": math.sqrt, "abs": abs, "log10": math.log10, "log": math.log, "min": min,
       "max": max, "exp": math.exp}


def evaluate(expr: str, env: dict[str, float]) -> Any:
    """Arithmetic and comparisons over named quantities; anything else is rejected."""

    def ev(n: ast.AST) -> Any:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in env:
                return env[n.id]
            if n.id == "pi":
                return math.pi
            raise KeyError(n.id)
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            return _BIN[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.BoolOp):
            vals = [ev(v) for v in n.values]
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.Compare):
            left = ev(n.left)
            for op, right in zip(n.ops, n.comparators, strict=True):
                r = ev(right)
                if type(op) not in _CMP or not _CMP[type(op)](left, r):
                    return False
                left = r
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FN:
            return _FN[n.func.id](*(ev(a) for a in n.args))
        raise ValueError(f"unsupported expression element: {ast.dump(n)[:60]}")

    return ev(ast.parse(expr, mode="eval"))


@lru_cache(maxsize=1)
def load_rules() -> tuple[dict[str, Any], dict[str, Any]]:
    rules: dict[str, Any] = {}
    quantities: dict[str, Any] = {}
    base = resources.files("paperaudit.config")
    files = [base / "physics.yaml"]
    dom = base / "domains"
    if dom.is_dir():
        files += sorted((f for f in dom.iterdir() if f.name.endswith(".yaml")),
                        key=lambda f: f.name)
    for f in files:
        data = yaml.safe_load(f.read_text("utf-8")) or {}
        rules.update(data.get("rules") or {})
        quantities.update(data.get("quantities") or {})
    return rules, quantities


def _number(raw: str) -> float:
    raw = raw.replace("−", "-").replace(" ", "")
    m = re.match(r"([-+]?\d+(?:\.\d+)?)[×x]10\^?([-+]?\d+)", raw)
    if m:
        return float(m.group(1)) * 10 ** int(m.group(2))
    return float(raw)


def extract(text: str, spec: dict[str, Any]) -> list[tuple[float, str]]:
    """Values of one quantity from text: (value in base units, verbatim match)."""
    units = {k: float(v) for k, v in (spec.get("units") or {}).items()}
    out = []
    for pat in spec.get("patterns") or []:
        for m in re.finditer(pat.replace("NUM", NUM), text, re.IGNORECASE):
            try:
                v = _number(m.group("v"))
            except (ValueError, IndexError):
                continue
            u = m.groupdict().get("u")
            scale = units.get(u, units.get((u or "").lower(), 1.0)) if u else 1.0
            out.append((v * scale, m.group(0)))
    seen, uniq = set(), []
    for v, q in out:
        if round(v, 15) not in seen:
            seen.add(round(v, 15))
            uniq.append((v, q))
    return uniq


def supplied(work_dir: Path | None, text: str) -> dict[str, list[tuple[float, str]]]:
    """quantities.yaml: {name: [{value: 1e-12, quote: "…"}]}; quotes must be in the text."""
    if work_dir is None or not (work_dir / "quantities.yaml").exists():
        return {}
    data = yaml.safe_load((work_dir / "quantities.yaml").read_text("utf-8")) or {}
    flat = re.sub(r"\s+", " ", text).lower()
    out: dict[str, list[tuple[float, str]]] = {}
    for name, items in data.items():
        for it in items or []:
            q = re.sub(r"\s+", " ", str(it.get("quote", ""))).lower()
            if q and q in flat:
                out.setdefault(name, []).append((float(it["value"]), str(it["quote"])))
    return out


@register
class PhysicsBounds:
    id = "physics.bounds.v1"
    tier = Tier.T0
    requires = frozenset({"text"})
    description = "Physical / resource constraints from physics.yaml and domain packs"

    def applicable(self, ctx: DetectorContext) -> bool:
        return bool(ctx.text)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        rules, qspecs = load_rules()
        work = ctx.config.get("work_dir")
        given = supplied(Path(work) if work else None, ctx.text)
        values = {name: given.get(name) or extract(ctx.text, spec)
                  for name, spec in qspecs.items()}
        for name, v in given.items():
            values.setdefault(name, v)
        tested, findings, missing = 0, [], []
        for rid, rule in rules.items():
            inputs = rule.get("inputs") or []
            absent = [q for q in inputs if not values.get(q)]
            if absent:
                missing.append(f"{rid}: {', '.join(absent)}")
                continue
            if rule.get("unless") and re.search(rule["unless"], ctx.text, re.IGNORECASE):
                continue
            tested += 1
            combos = itertools.islice(itertools.product(*(values[q] for q in inputs)),
                                      MAX_COMBOS)
            ok_any, last = False, None
            for combo in combos:
                env = {q: v for q, (v, _) in zip(inputs, combo, strict=True)}
                try:
                    if evaluate(rule["check"], env):
                        ok_any = True
                        break
                except (ArithmeticError, ValueError, KeyError):
                    continue
                last = combo
            if ok_any or last is None:
                continue
            findings.append(new_finding(
                ctx.doc_id, self.id, category=Category.numeric_inconsistency,
                severity=Severity(rule.get("severity", "major")),
                anchors=[Anchor(doc_id=ctx.doc_id, locator=f"text: {q}", verbatim=quote)
                         for q, (_, quote) in zip(inputs, last, strict=True)],
                observed=(f"{rid}: no stated combination of {', '.join(inputs)} satisfies "
                          f"{rule['check']} (e.g. "
                          + ", ".join(f"{q}={v:.4g}" for q, (v, _) in
                                      zip(inputs, last, strict=True)) + ")"),
                expected=str(rule.get("note", rule["check"])),
                benign_explanations_tried=[f"stated mechanism ({rule['unless']}) not found"]
                if rule.get("unless") else [],
                missing=["are the extracted quantities the ones the rule means?"],
                extra={"rule": rid, "source": rule.get("source")},
            ))
        return make_run(self, ctx.doc_id, tested, findings,
                        f"{tested} rule(s) evaluated; inputs missing for {len(missing)}"
                        + (f" ({'; '.join(missing[:8])})" if missing else ""))
