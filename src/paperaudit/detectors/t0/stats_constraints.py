"""stats.constraints — descriptive statistics that cannot coexist.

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
]
SQRT2 = Decimal(math.sqrt(2))


def role_of(label: str) -> str | None:
    for name, pat in ROLES:
        if pat.match(label):
            return name
    return None


def violations(g: dict[str, Interval]) -> list[str]:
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
        for t in ctx.tables:
            if t.status != "ok" or not t.rows:
                continue
            for cells, row_for in [*self._col_groups(t), *self._row_groups(t)]:
                ivs = {k: cell_interval(c) for k, c in cells.items()}
                usable = {k: v for k, v in ivs.items() if v is not None}
                if len(usable) < 2:
                    continue
                tested += 1
                bad = violations(usable)
                if not bad:
                    continue
                anchors = [cell_anchor(ctx.doc_id, t, row_for[k], cells[k]) for k in usable]
                findings.append(new_finding(
                    ctx.doc_id, self.id,
                    category=Category.statistical_anomaly,
                    severity=Severity.major,
                    anchors=anchors,
                    observed=", ".join(f"{k} = {cells[k].raw}" for k in usable),
                    expected="; ".join(bad),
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
