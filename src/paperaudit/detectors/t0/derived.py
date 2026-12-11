"""recompute.derived — summary rows/columns (Average, Mean, Total) that their members don't give.

For every summary row the members are the non-summary rows since the previous summary row (or the
start of the table); for every summary column, the columns with the same header prefix (or, with
no prefix, the columns since the previous summary column). The recomputed value is an interval
built from the members' display-precision intervals, so rounding can never trigger a hit.

A mismatch is checked against alternatives before it is reported as a candidate: the median, the
geometric mean, the mean over all rows of the table, and truncation instead of rounding. If one of
them fits, the finding is recorded as ``explained_benign`` (severity info) with that explanation.

Direction: the summary value is compared with the recomputed one; whether "higher" is better comes
from the metric (metrics.yaml). Ownership comes from the own-method marker of the column (for
summary rows) or the row (for summary columns).
"""

from __future__ import annotations

import math
import re
import statistics
from decimal import Decimal
from typing import Any

from ...extract.table_values import SUMMARY_KEY, is_own, metric_of, metric_specs
from ...models import Category, DetectorRun, Severity, Status, Tier
from ..base import DetectorContext, register
from ..tablekit import (
    Interval,
    cell_anchor,
    cell_interval,
    direction_for,
    gap,
    last_segment,
    make_run,
    new_finding,
    shown,
    ulp,
)

STAT_KEY = re.compile(r"^\s*(std\.?|s\.?d\.?|stdev|variance|var\.?|min(imum)?|max(imum)?|median|"
                      r"σ|±)\b", re.IGNORECASE)


CLASS_MEAN = re.compile(r"^\s*(m\s*IoU|mean\s*IoU|mAcc|mAP|mDice|mF1)\b", re.IGNORECASE)
NOT_A_CLASS = re.compile(r"\b(fps|params?|flops|gflops|speed|time|latency|ms|year|"
                         r"resolution|backbone|pretrain\w*|size|memory)\b", re.IGNORECASE)


def _is_summary(label: str) -> bool:
    return bool(SUMMARY_KEY.search(label))


def _op(label: str) -> str:
    return "sum" if re.match(r"^\s*(total|sum)\b", label, re.IGNORECASE) else "mean"


def _recompute(ivs: list[Interval], op: str) -> Interval:
    lo = sum((a for a, _ in ivs), Decimal(0))
    hi = sum((b for _, b in ivs), Decimal(0))
    if op == "mean":
        n = Decimal(len(ivs))
        return (lo / n, hi / n)
    return (lo, hi)


def _mid(iv: Interval) -> float:
    return float((iv[0] + iv[1]) / 2)


def _alternatives(s: Interval, members: list[Interval], wider: list[Interval] | None,
                  op: str) -> str | None:
    """Name of a benign alternative computation that reproduces the summary value, if any."""
    tol = float(ulp(s)) / 2 + max(float(ulp(m)) for m in members) / 2
    target = _mid(s)
    mids = [_mid(m) for m in members]
    if op == "mean":
        if abs(statistics.median(mids) - target) <= tol:
            return "matches the median of the members"
        if all(m > 0 for m in mids):
            geo = math.exp(sum(math.log(m) for m in mids) / len(mids))
            if abs(geo - target) <= tol:
                return "matches the geometric mean of the members"
    if wider and gap(s, _recompute(wider, op)) == 0:
        return f"matches the {op} over all rows of the table"
    # truncation: the displayed value may be floor(true value) → true value in [v, v + ulp)
    r = _recompute(members, op)
    trunc = (s[0] + ulp(s) / 2, s[1] + ulp(s) / 2)
    if gap(trunc, r) == 0 or gap((s[0] - ulp(s) / 2, s[1] - ulp(s) / 2), r) == 0:
        return "consistent if the summary was truncated instead of rounded"
    return None


def _usable(cells: list[Any]) -> list[Any] | None:
    """Member cells to average: all must be clean numbers or explicitly empty ('/', '—');
    at least two numbers. Uncertain or text cells make the job untestable."""
    nums = []
    for c in cells:
        if c is None:
            return None
        if c.status == "empty":
            continue
        if cell_interval(c) is None:
            return None
        nums.append(c)
    return nums if len(nums) >= 2 else None


def _same_scale(cells: list[Any], ratio: float = 20.0) -> bool:
    mags = [abs(float(c.value)) for c in cells if c.value]
    return not mags or max(mags) <= ratio * min(mags)


@register
class RecomputeDerived:
    id = "recompute.derived.v1"
    tier = Tier.T0
    requires = frozenset({"tables"})
    description = "Average/Mean/Total rows and columns recomputed from their members"

    def applicable(self, ctx: DetectorContext) -> bool:
        return any(t.status == "ok" for t in ctx.tables)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        tested, findings = 0, []
        for t in ctx.tables:
            if t.status != "ok" or not t.rows:
                continue
            for job in [*self._row_jobs(t), *self._col_jobs(t)]:
                tested += 1
                f = self._check(ctx.doc_id, t, *job)
                if f is not None:
                    findings.append(f)
        return make_run(self, ctx.doc_id, tested, findings,
                        "summary rows/columns labelled Avg/Average/Mean/Overall/Total/Sum whose "
                        "members are all cleanly extracted")

    # ── job enumeration: (summary cell, row, member cells, all-row cells|None, op, own, metric)

    def _row_jobs(self, t: Any) -> list[tuple[Any, ...]]:
        jobs = []
        own_cols = {i for i, c in enumerate(t.columns) if i > 0 and is_own(c)}
        start = 0
        rows = t.rows
        for i, r in enumerate(rows):
            if not _is_summary(r.key):
                continue
            members = [m for m in rows[start:i] if not _is_summary(m.key)
                       and not STAT_KEY.search(m.key)]
            every = [m for m in rows[:i] if not _is_summary(m.key)
                     and not STAT_KEY.search(m.key)]
            start = i + 1
            if len(members) < 2:
                continue
            for c in range(1, len(t.columns)):
                s = r.cells[c] if c < len(r.cells) else None
                if s is None or cell_interval(s) is None:
                    continue
                mcells = _usable([m.cells[c] if c < len(m.cells) else None for m in members])
                if mcells is None:
                    continue
                wider = None
                if len(every) > len(members):
                    wcells = [m.cells[c] if c < len(m.cells) else None for m in every]
                    if all(cell_interval(x) is not None for x in wcells):
                        wider = wcells
                own = (c in own_cols) if own_cols else None
                metric = metric_of(t.columns[c]) or metric_of(t.caption)
                jobs.append((s, r, mcells, wider, _op(r.key), own, metric))
        return jobs

    def _col_jobs(self, t: Any) -> list[tuple[Any, ...]]:
        jobs = []
        own_rows = {r.index for r in t.rows if is_own(r.key)}
        prev_summary = 0
        for c in range(1, len(t.columns)):
            prefix, last = last_segment(t.columns[c])
            class_mean = bool(CLASS_MEAN.match(last))
            if not (_is_summary(last) or class_mean):
                continue
            if class_mean and not prefix:
                # mIoU next to per-class IoU columns: every other column that is not a cost /
                # speed / size column is a member
                member_cols = [k for k in range(1, len(t.columns)) if k != c
                               and not CLASS_MEAN.match(last_segment(t.columns[k])[1])
                               and not _is_summary(last_segment(t.columns[k])[1])
                               and not NOT_A_CLASS.search(t.columns[k])]
            elif prefix:
                member_cols = [k for k in range(1, len(t.columns)) if k != c
                               and last_segment(t.columns[k])[0] == prefix
                               and not _is_summary(last_segment(t.columns[k])[1])]
            else:
                member_cols = [k for k in range(prev_summary + 1, c)
                               if not _is_summary(t.columns[k])]
            prev_summary = c
            if len(member_cols) < 2:
                continue
            if class_mean and len(member_cols) < 3:
                continue
            metrics = {metric_of(t.columns[k]) for k in member_cols} - {None}
            if len(metrics) > 1:
                continue        # members measure different things → not an average of them
            units = {u.strip() for k in [c, *member_cols]
                     for u in re.findall(r"\(([^()]*)\)", t.columns[k])}
            if len(units) > 1:
                continue
            metric = metrics.pop() if metrics else (metric_of(t.columns[c])
                                                    or metric_of(t.caption))
            for r in t.rows:
                s = r.cells[c] if c < len(r.cells) else None
                if s is None or cell_interval(s) is None:
                    continue
                mcells = _usable([r.cells[k] if k < len(r.cells) else None for k in member_cols])
                if mcells is None:
                    continue
                if _op(last) == "mean" and not _same_scale(mcells):
                    continue    # mixed quantities (e.g. GFLOPs next to accuracy)
                own = (r.index in own_rows) if own_rows else None
                jobs.append((s, r, mcells, None, "mean" if class_mean else _op(last), own,
                             metric))
        return jobs

    def _check(self, doc_id: str, t: Any, s_cell: Any, row: Any, mcells: list[Any],
               wider: list[Any] | None, op: str, own: bool | None,
               metric: str | None) -> Any:
        s = cell_interval(s_cell)
        members = [cell_interval(x) for x in mcells]
        assert s is not None and all(m is not None for m in members)
        ivs: list[Interval] = [m for m in members if m is not None]
        r = _recompute(ivs, op)
        g = gap(s, r)
        if g == 0:
            return None
        wider_ivs = ([iv for iv in (cell_interval(x) for x in wider) if iv is not None]
                     if wider else None)
        alt = _alternatives(s, ivs, wider_ivs, op)

        better = metric_specs().get(metric or "", {}).get("better")
        reported_better: bool | None = None
        if better in ("lower", "higher"):
            reported_better = (s[0] < r[0]) if better == "lower" else (s[1] > r[1])
        direction, tags = direction_for(reported_better, own, f"{op}")

        rec = f"[{r[0]:.6g}, {r[1]:.6g}]"
        sev = Severity.info if alt else (Severity.major if g > ulp(s) else Severity.minor)
        return new_finding(
            doc_id, self.id,
            category=Category.numeric_inconsistency,
            status=Status.explained_benign if alt else Status.candidate,
            severity=sev,
            intent_tags=[] if alt else tags,
            anchors=[cell_anchor(doc_id, t, row, s_cell)],
            observed=f"{op} reported as {shown(s_cell)}",
            expected=f"{op} of {len(ivs)} members = {rec} "
                     f"(members: {', '.join(shown(x) for x in mcells)})",
            direction=direction,
            benign_explanations_tried=[
                "median, geometric mean, mean over all rows, truncation",
                *([alt] if alt else []),
            ],
            missing=([] if alt else [
                ("check whether the total includes components not listed in the table"
                 if op == "sum" else
                 "check whether the summary is a weighted average (e.g., by frames or samples)"),
                "check whether the summary covers a different set of members",
                "confirm cell extraction against page render",
            ]),
            extra={"gap": str(g), "recomputed": [str(r[0]), str(r[1])], "metric": metric},
        )
