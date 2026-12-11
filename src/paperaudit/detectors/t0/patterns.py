"""Generation signatures (intent tag G).

pattern.sequence — repeated measurements that move in a deterministic saw-tooth.
    Example shape: "independent" repeats whose successive differences repeat a fixed pattern
    such as −a, −b, +(a+b), −a, −b, … . For a run of ≥ 8 repeats of one quantity (rows numbered 1…n in a table, or a
    marker series on x = 1…n), the steps between neighbours are counted in units of the last
    printed digit. Under independent noise with the run's own SD, rounded the same way, it is
    rare to see as many downward steps with as narrow a spread of step sizes. The probability is
    estimated by a seeded Monte-Carlo (20 000 draws); p < 0.001 is reported.
    Not applied to monotone runs or runs that vary by more than 10 % (trends, sweeps).

pattern.grid — positions or angles that sit on an exact grid.
    Example shape: "measured" centres that lie exactly on two radii at a fixed angular step,
    or fitted axis vectors whose tilt angles all fall on a 0.001° grid. Checked here:
    (a) tables with x and y columns: all points on ≤ 2 radii and on one angular step, within
        what the printed precision allows; (b) tables with direction cosines (l, m, n): the
        tilt angle arccos(n) on a 0.001° grid. Design (nominal) positions are a benign reading
        and are listed as such.
"""

from __future__ import annotations

import itertools
import math
import re
from decimal import Decimal
from typing import Any

from ...models import Category, DetectorRun, IntentTag, Severity, Tier
from ..base import DetectorContext, register
from ..tablekit import cell_anchor, make_run, new_finding

SIMS = 20000
P_SEQ = 1e-3
INDEX_KEY = re.compile(r"^\s*(?:(?:no\.?|run|trial|test|#|meas\w*)\s*)?(\d{1,3})\s*$",
                       re.IGNORECASE)


# ───────────────────────────── saw-tooth ─────────────────────────────

def _steps(values: list[Decimal], unit: Decimal) -> list[int]:
    return [round((b - a) / unit) for a, b in itertools.pairwise(values)]


def sawtooth_p(values: list[Decimal], unit: Decimal, seed: int = 0) -> float | None:
    """Probability, under independent rounded Gaussian noise, of at least as many downward
    steps with a spread of downward step sizes no wider than observed."""
    import numpy as np

    n = len(values)
    steps = _steps(values, unit)
    neg = [s for s in steps if s < 0]
    if n < 8 or len(neg) < 3 or all(s < 0 for s in steps) or all(s > 0 for s in steps):
        return None
    mean = sum(values, Decimal(0)) / n
    sd = float((sum(((v - mean) ** 2 for v in values), Decimal(0)) / (n - 1)).sqrt())
    if sd == 0 or (mean and sd / abs(float(mean)) > 0.1):
        return None
    spread = max(neg) - min(neg)
    rng = np.random.default_rng(seed)
    x = np.round(rng.normal(0.0, sd / float(unit), size=(SIMS, n)))
    d = np.diff(x, axis=1)
    negs = d < 0
    count = negs.sum(axis=1)
    big = np.where(negs, d, -np.inf).max(axis=1)
    small = np.where(negs, d, np.inf).min(axis=1)
    ok = (count >= len(neg)) & ((big - small) <= spread)
    return float((ok.sum() + 1) / (SIMS + 1))


@register
class PatternSequence:
    id = "pattern.sequence.v1"
    tier = Tier.T0
    requires = frozenset({"tables"})
    description = "Saw-tooth regularity in repeated measurements (tables and marker series)"

    def applicable(self, ctx: DetectorContext) -> bool:
        return bool(ctx.tables or ctx.curves)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        tested, findings = 0, []
        for t in ctx.tables:
            if t.status != "ok" or len(t.rows) < 8:
                continue
            idx = [INDEX_KEY.match(r.key) for r in t.rows]
            nums = [int(m.group(1)) for m in idx if m]
            if len(nums) < 8 or nums != list(range(nums[0], nums[0] + len(nums))):
                continue
            rows = [r for r, m in zip(t.rows, idx, strict=True) if m]
            for c in range(1, len(t.columns)):
                cells = [r.cells[c] for r in rows if c < len(r.cells)]
                if len(cells) != len(rows) or any(x.status != "ok" or x.value is None
                                                  or x.decimals is None for x in cells):
                    continue
                unit = Decimal(10) ** -max(x.decimals for x in cells if x.decimals is not None)
                p = sawtooth_p([x.value for x in cells], unit)
                tested += 1
                if p is not None and p < P_SEQ:
                    steps = _steps([x.value for x in cells], unit)
                    findings.append(self._finding(ctx, t.id + f", column {t.columns[c]!r}",
                                                  steps, p, [cell_anchor(ctx.doc_id, t, rows[0],
                                                                         cells[0])]))
        for cv in ctx.curves:
            if cv.status != "ok" or not cv.points or cv.kind != "markers" or \
                    len(cv.points) < 8:
                continue
            xs = [round(x, 6) for x, _ in cv.points]
            gaps = {round(b - a, 3) for a, b in itertools.pairwise(xs)}
            if len(gaps) != 1:
                continue
            res = cv.y_res or 0.0
            unit = Decimal(str(max(res, 1e-12))).normalize()
            values = [Decimal(str(y)) for _, y in cv.points]
            p = sawtooth_p(values, unit)
            tested += 1
            if p is not None and p < P_SEQ:
                xs_pdf = [q[0] for q in cv.pts_pdf]
                ys_pdf = [q[1] for q in cv.pts_pdf]
                from ...models import Anchor
                findings.append(self._finding(ctx, cv.id, _steps(values, unit), p, [Anchor(
                    doc_id=ctx.doc_id, page=cv.page,
                    bbox=(min(xs_pdf), min(ys_pdf), max(xs_pdf), max(ys_pdf)),
                    locator=cv.id, verbatim="")], read_from_figure=True))
        return make_run(self, ctx.doc_id, tested, findings,
                        "runs of ≥8 repeats: table rows numbered 1…n, evenly spaced markers")

    def _finding(self, ctx: DetectorContext, where: str, steps: list[int], p: float,
                 anchors: list[Any], read_from_figure: bool = False) -> Any:
        return new_finding(
            ctx.doc_id, self.id, category=Category.statistical_anomaly,
            severity=Severity.minor if read_from_figure else Severity.major,
            intent_tags=[IntentTag.G], anchors=anchors,
            observed=f"{where}: successive steps (last-digit units) {steps}",
            expected=f"independent repeats; probability of this regularity p ≈ {p:.1g}",
            benign_explanations_tried=["independent noise with the run's own SD, rounded"],
            missing=["raw measurement log with order and time stamps",
                     "is there a periodic drift (temperature, rotation stage)?"] +
                    (["figure read-out resolution: confirm with the vector data"]
                     if read_from_figure else []),
            extra={"p": p},
        )


# ───────────────────────────── grids ─────────────────────────────

def _col(t: Any, pattern: str) -> int | None:
    for i, c in enumerate(t.columns):
        if i and re.match(pattern, c.split(" / ")[-1].strip(), re.IGNORECASE):
            return i
    return None


def polar_grid(xy: list[tuple[float, float]], unit: float) -> tuple[float, str] | None:
    """(probability-like score, description) if the points lie on ≤2 radii and one angular
    step, within what rounding of x, y allows."""
    if len(xy) < 8:
        return None
    r = [math.hypot(x, y) for x, y in xy]
    th = [math.degrees(math.atan2(y, x)) % 360 for x, y in xy]
    tol_r = 2 * unit
    radii: list[float] = []
    for v in sorted(r):
        if not radii or v - radii[-1] > tol_r:
            radii.append(v)
    if len(radii) > 2 or min(r) < 10 * unit:
        return None
    for step in (90.0, 60.0, 45.0, 30.0, 22.5, 15.0):
        offset = th[0] % step
        res = []
        for v, rad in zip(th, r, strict=True):
            d = ((v - offset) / step) - round((v - offset) / step)
            res.append(abs(d * step) / math.degrees(unit / rad))   # in rounding units
        if max(res) <= 2.0:
            return (0.0, (f"{len(xy)} points on {len(radii)} radius/radii "
                         f"({', '.join(f'{x:.4f}' for x in radii)}) at {offset:.4f}° + k·{step}°"))
    return None


@register
class PatternGrid:
    id = "pattern.grid.v1"
    tier = Tier.T0
    requires = frozenset({"tables"})
    description = "Measured positions/angles on an exact grid (polar grid, 0.001° tilt grid)"

    def applicable(self, ctx: DetectorContext) -> bool:
        return any(t.status == "ok" for t in ctx.tables)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        tested, findings = 0, []
        for t in ctx.tables:
            if t.status != "ok" or len(t.rows) < 8:
                continue
            cx, cy = _col(t, r"^x\b"), _col(t, r"^y\b")
            if cx and cy:
                pts, decs = [], []
                for r in t.rows:
                    a, b = r.cells[cx], r.cells[cy]
                    if a.value is not None and b.value is not None and a.status == b.status \
                            == "ok":
                        pts.append((float(a.value), float(b.value)))
                        decs += [a.decimals or 0, b.decimals or 0]
                tested += 1
                hit = polar_grid(pts, 10.0 ** -max(decs)) if pts else None
                if hit:
                    findings.append(self._finding(ctx, t, cx, hit[1]))
            cl, cm, cn = _col(t, r"^l\d?\b"), _col(t, r"^m\d?\b"), _col(t, r"^n\d?\b")
            if cl and cm and cn:
                angles, worst = [], 0.0
                for r in t.rows:
                    v = [r.cells[k].value for k in (cl, cm, cn)]
                    if any(x is None for x in v):
                        continue
                    l_, m_, n_ = (float(x) for x in v if x is not None)
                    norm = math.sqrt(l_ * l_ + m_ * m_ + n_ * n_)
                    if not 0.99 < norm < 1.01:
                        continue
                    theta = math.degrees(math.acos(max(-1.0, min(1.0, n_ / norm))))
                    angles.append(theta)
                    worst = max(worst, abs(theta * 1000 - round(theta * 1000)) / 1000)
                tested += 1
                if len(angles) >= 8 and worst < 5e-6:
                    p = (2 * worst / 1e-3) ** len(angles)
                    findings.append(self._finding(
                        ctx, t, cl, f"tilt angles arccos(n) of {len(angles)} vectors all within "
                        f"{worst:.1e}° of a 0.001° grid (chance ≈ {p:.0e} for fitted values)"))
        return make_run(self, ctx.doc_id, tested, findings,
                        "tables with x/y columns or direction cosines l/m/n, ≥8 rows")

    def _finding(self, ctx: DetectorContext, t: Any, col: int, what: str) -> Any:
        r0 = t.rows[0]
        return new_finding(
            ctx.doc_id, self.id, category=Category.statistical_anomaly, severity=Severity.major,
            intent_tags=[IntentTag.G], anchors=[cell_anchor(ctx.doc_id, t, r0, r0.cells[col])],
            observed=f"{t.id}: {what}",
            expected="measured or fitted values scatter around nominal positions",
            benign_explanations_tried=[("not excluded: the table may list nominal (design) "
                                       "values rather than measurements")],
            missing=["are these measured values? raw images / fit outputs"],
        )
