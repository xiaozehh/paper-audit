"""stats.constraints — descriptive statistics that cannot coexist.

v2: Best/Worst columns of optimisation benchmark tables are read as
min/max once the rest of the table shows which way "best" goes, and the sample SD is bounded by
√n·(mean − min) when the number of runs n is stated in the paper.

Finds groups of min / mean / median / max / SD reported together, either as columns sharing a
header prefix ("Error / Min", "Error / Mean", "Error / Max") or as a run of consecutive rows
labelled with those roles, and checks, with display-precision intervals:

* min ≤ mean ≤ max and min ≤ median ≤ max;
* SD ≥ 0;
* SD ≤ (max − min) / √2 — the largest sample SD any data set with that range can have (n = 2).

"Best"/"worst" are not used: which of them is min depends on the metric.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any

from ...models import Category, DetectorRun, Severity, Tier
from ..base import DetectorContext, register
from ..tablekit import Interval, cell_anchor, cell_interval, last_segment, make_run, new_finding

ROLES: list[tuple[str, re.Pattern[str]]] = [
    ("min", re.compile(r"^\s*(min(imum)?|lowest)\.?\s*$", re.IGNORECASE)),
    ("max", re.compile(r"^\s*(max(imum)?|highest|peak)\.?\s*$", re.IGNORECASE)),
    ("mean", re.compile(r"^\s*(mean|avg|average)\.?\s*$", re.IGNORECASE)),
    ("median", re.compile(r"^\s*(median|med)\.?\s*$", re.IGNORECASE)),
    ("sd", re.compile(r"^\s*(sd|s\.d\.|std\.?|stdev|std\.?\s*dev\.?|standard deviation|σ)\s*$",
                      re.IGNORECASE)),
    # benchmark tables (optimisation): which of best/worst is the minimum is decided per table
    ("best", re.compile(r"^\s*(best|opt(imal)?)\.?\s*$", re.IGNORECASE)),
    ("worst", re.compile(r"^\s*worst\.?\s*$", re.IGNORECASE)),
]
RUNS = re.compile(r"(\d{1,4})\s*(?:independent\s+|separate\s+|repeated\s+)?"
                  r"(?:runs|trials|times|repetitions|executions|experiments)\b", re.IGNORECASE)


def runs_in(text: str) -> int | None:
    """The number of repetitions stated in the text, if exactly one value (≥ 2) is stated."""
    ns = {int(m.group(1)) for m in RUNS.finditer(text)} - {0, 1}
    return ns.pop() if len(ns) == 1 else None


def resolve_best_worst(groups: list[dict[str, Interval]]) -> str | None:
    """'min' if best is the minimum (minimisation), 'max' if best is the maximum, None if the
    table does not say clearly (≥ 3 groups with best and mean, ≥ 80 % agreeing)."""
    pairs = [(g["best"], g["mean"]) for g in groups if "best" in g and "mean" in g]
    if len(pairs) < 3:
        return None
    lower = sum(b[0] <= m[1] for b, m in pairs)
    higher = sum(b[1] >= m[0] for b, m in pairs)
    if lower >= 0.8 * len(pairs) and lower >= higher:
        return "min"
    if higher >= 0.8 * len(pairs):
        return "max"
    return None


def as_min_max(g: dict[str, Interval], sense: str | None) -> dict[str, Interval]:
    out = {k: v for k, v in g.items() if k not in ("best", "worst")}
    if sense == "min":
        if "best" in g:
            out.setdefault("min", g["best"])
        if "worst" in g:
            out.setdefault("max", g["worst"])
    elif sense == "max":
        if "best" in g:
            out.setdefault("max", g["best"])
        if "worst" in g:
            out.setdefault("min", g["worst"])
    return out
SQRT2 = Decimal(math.sqrt(2))


def role_of(label: str) -> str | None:
    for name, pat in ROLES:
        if pat.match(label):
            return name
    return None


def violations(g: dict[str, Interval], n: int | None = None) -> list[str]:
    out = []
    lo, hi = g.get("min"), g.get("max")
    for centre in ("mean", "median"):
        c = g.get(centre)
        if c is None:
            continue
        if lo is not None and lo[0] > c[1]:
            out.append(f"min > {centre}")
        if hi is not None and c[0] > hi[1]:
            out.append(f"{centre} > max")
    if lo is not None and hi is not None and lo[0] > hi[1]:
        out.append("min > max")
    sd = g.get("sd")
    if sd is not None:
        if sd[1] < 0:
            out.append("SD < 0")
        if lo is not None and hi is not None:
            bound = (hi[1] - lo[0]) / SQRT2
            if sd[0] > bound:
                out.append(f"SD > (max − min)/√2 = {bound:.4g}")
        # n values ≥ m with mean μ: sample SD ≤ √n·(μ − m); likewise with the maximum
        mean = g.get("mean")
        if n and mean is not None:
            root = Decimal(math.sqrt(n))
            if lo is not None and mean[1] >= lo[0] and sd[0] > root * (mean[1] - lo[0]):
                out.append(f"SD > √n·(mean − min) = {root * (mean[1] - lo[0]):.4g} (n = {n})")
            if hi is not None and hi[1] >= mean[0] and sd[0] > root * (hi[1] - mean[0]):
                out.append(f"SD > √n·(max − mean) = {root * (hi[1] - mean[0]):.4g} (n = {n})")
    return out


@register
class StatsConstraints:
    id = "stats.constraints.v1"
    tier = Tier.T0
    requires = frozenset({"tables"})
    description = "min/mean/median/max/SD groups that violate order or range bounds"

    def applicable(self, ctx: DetectorContext) -> bool:
        return any(t.status == "ok" for t in ctx.tables)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        tested, findings = 0, []
        n = runs_in(ctx.text) if ctx.text else None
        for t in ctx.tables:
            if t.status != "ok" or not t.rows:
                continue
            n_t = runs_in(t.caption) or n
            jobs = [*self._col_groups(t), *self._row_groups(t)]
            ivs_all = [{k: iv for k, c in cells.items()
                        if (iv := cell_interval(c)) is not None} for cells, _ in jobs]
            sense = resolve_best_worst(ivs_all)
            for (cells, row_for), raw in zip(jobs, ivs_all, strict=True):
                usable = as_min_max(raw, sense)
                if len(usable) < 2:
                    continue
                tested += 1
                bad = violations(usable, n_t)
                if not bad:
                    continue
                shown_keys = [k for k in raw if k in cells]
                anchors = [cell_anchor(ctx.doc_id, t, row_for[k], cells[k]) for k in shown_keys]
                findings.append(new_finding(
                    ctx.doc_id, self.id,
                    category=Category.statistical_anomaly,
                    severity=Severity.major,
                    anchors=anchors,
                    observed=", ".join(f"{k} = {cells[k].raw}" for k in shown_keys),
                    expected="; ".join(bad) + (f" (best/worst read as {sense}imum/"
                                                f"{'max' if sense == 'min' else 'min'}imum "
                                                "from the rest of the table)" if sense else ""),
                    benign_explanations_tried=["display-precision intervals"],
                    missing=["check that the roles were read from the right header",
                             "check whether the statistics refer to different samples",
                             "confirm cell extraction against page render"],
                ))
        return make_run(self, ctx.doc_id, tested, findings,
                        "groups of ≥2 of min/mean/median/max/SD found by header or row labels")

    def _col_groups(self, t: Any) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        groups: dict[str, dict[str, int]] = {}
        for c in range(1, len(t.columns)):
            prefix, last = last_segment(t.columns[c])
            role = role_of(last)
            if role:
                groups.setdefault(prefix, {}).setdefault(role, c)
        out = []
        for roles in groups.values():
            if len(roles) < 2:
                continue
            for r in t.rows:
                cells = {k: r.cells[c] for k, c in roles.items() if c < len(r.cells)}
                out.append((cells, dict.fromkeys(cells, r)))
        return out

    def _row_groups(self, t: Any) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        runs: list[dict[str, Any]] = []
        current: dict[str, Any] = {}
        for r in t.rows:
            role = role_of(r.key)
            if role and role not in current:
                current[role] = r
                continue
            if len(current) >= 2:
                runs.append(current)
            current = {role: r} if role else {}
        if len(current) >= 2:
            runs.append(current)
        out = []
        for run in runs:
            for c in range(1, len(t.columns)):
                cells = {k: r.cells[c] for k, r in run.items() if c < len(r.cells)}
                out.append((cells, dict(run)))
        return out
