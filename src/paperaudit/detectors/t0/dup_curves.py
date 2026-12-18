"""dup.curves_intra — two curves in one paper that carry the same data points.

Only calibrated vector curves with at least five points are compared. Points are matched by x
(within 1.5 × the x resolution of one PDF point) and counted as equal when y agrees within
1.5 × the y resolution. A pair is reported when at least 90 % of the shorter curve's points
(and at least five) match.

Pairs that are expected to coincide are skipped: a line and the markers drawn on it, or error
bars and their series, in the same panel. Everything else — the same data in two panels or two
figures, two differently styled series in one panel — is a candidate; showing the same data
twice can be legitimate (an inset, a zoom, a repeated reference curve), so the finding lists
that as the benign explanation to check.
"""

from __future__ import annotations

import bisect
import itertools
import math
from typing import Any

from ...analysis.series import shift_match
from ...models import Anchor, Category, DetectorRun, IntentTag, Severity, Tier
from ..base import DetectorContext, register
from ..tablekit import make_run, new_finding

MIN_POINTS = 5
BENIGN = ("not excluded: the same data shown twice on purpose (inset, zoom, reference curve "
          "repeated across panels)")
QUESTION = "do the captions/legends describe the two curves as the same data?"
MATCH_FRACTION = 0.9


def _usable(c: Any) -> bool:
    return bool(c.status == "ok" and c.points and len(c.points) >= MIN_POINTS
                and c.kind in ("line", "markers") and c.x_res and c.y_res)


def match_fraction(a: Any, b: Any) -> tuple[int, int]:
    """(matched points, points of the shorter curve)."""
    short, long_ = (a, b) if len(a.points) <= len(b.points) else (b, a)
    xs = sorted(long_.points)
    keys = [p[0] for p in xs]
    tx = 1.5 * max(a.x_res, b.x_res)
    ty = 1.5 * max(a.y_res, b.y_res)
    hit = 0
    for x, y in short.points:
        i = bisect.bisect_left(keys, x - tx)
        while i < len(xs) and xs[i][0] <= x + tx:
            if abs(xs[i][1] - y) <= ty:
                hit += 1
                break
            i += 1
    return hit, len(short.points)


PARTIAL_MIN = 4             # coinciding points needed for a partial match
CAL_OFFSET_DEC = 0.012      # two panels' calibrations may differ by this much (decades)


def _dec_per_unit(c: Any) -> float | None:
    """For a log-y curve: decades spanned by one plot unit (pixel or PDF point)."""
    if c.y_scale != "log" or not c.points or not c.y_res:
        return None
    v = c.points[0][1]
    return float(c.y_res / (v * math.log(10))) if v > 0 else None


def aligned(a: Any, b: Any) -> list[tuple[float, float, float]]:
    """(x, y_a, y_b) at x positions both curves share (log x: within 0.01 decade)."""
    out = []
    for x, y in a.points:
        best = None
        for x2, y2 in b.points:
            if a.x_scale == "log" and x > 0 and x2 > 0:
                close = abs(math.log10(x / x2)) <= 0.01
            else:
                close = abs(x - x2) <= 1.5 * max(a.x_res, b.x_res)
            if close:
                best = y2
                break
        if best is not None:
            out.append((x, y, best))
    return out


def partial_match(a: Any, b: Any) -> dict[str, Any] | None:
    """The largest set of shared-x points whose differences agree to plotting precision.

    Differences are taken in decades on log axes. A common offset of up to CAL_OFFSET_DEC is
    allowed (two panels digitised separately), and the points outside the set must differ
    clearly — curves that converge physically give a smooth run of small differences, not two
    separated groups."""
    if a.y_scale != b.y_scale or a.x_scale != b.x_scale:
        return None
    if a.kind != "markers" or b.kind != "markers":
        return None          # lines carry interpolated / plateau values, not measurements
    pts = aligned(a, b)
    if len(pts) < PARTIAL_MIN + 2:
        return None
    if a.y_scale == "log":
        if any(y1 <= 0 or y2 <= 0 for _, y1, y2 in pts):
            return None
        d = [math.log10(y1 / y2) for _, y1, y2 in pts]
        unit = max(_dec_per_unit(a) or 0.0, _dec_per_unit(b) or 0.0)
        tol, max_off = max(0.005, 2.5 * unit), CAL_OFFSET_DEC
    else:
        d = [y1 - y2 for _, y1, y2 in pts]
        tol = 2.5 * max(a.y_res, b.y_res)
        max_off = 2 * max(a.y_res, b.y_res)
    med = sorted(d)[len(d) // 2]
    close = [i for i in range(len(d)) if abs(d[i] - med) <= tol]
    if abs(med) <= max_off and len(close) >= MATCH_FRACTION * len(d):
        # the whole curve agrees up to digitising jitter and a calibration offset
        return {"matched": len(close), "n": len(pts), "offset": med, "tol": tol,
                "x": [pts[i][0] for i in close], "min_other": None}
    order = sorted(range(len(d)), key=lambda i: d[i])
    best: list[int] = []
    for i in range(len(order)):
        j = i
        while j + 1 < len(order) and d[order[j + 1]] - d[order[i]] <= tol:
            j += 1
        if j - i + 1 > len(best):
            best = order[i:j + 1]
    centre = sum(d[i] for i in best) / len(best)
    if len(best) < PARTIAL_MIN or abs(centre) > max_off:
        return None
    # a plateau (best-so-far curves, saturation) repeats one value: count distinct values
    ys = sorted(pts[i][1] for i in best)
    distinct = 1 + sum(1 for u, v in itertools.pairwise(ys)
                       if (math.log10(v / u) if a.y_scale == "log" else v - u) > tol)
    if distinct < PARTIAL_MIN:
        return None
    rest = [abs(d[i] - centre) for i in range(len(d)) if i not in best]
    near = sum(r < 3 * tol for r in rest)
    if near > 1:
        return None
    return {"matched": len(best), "n": len(pts), "offset": centre, "tol": tol,
            "x": [pts[i][0] for i in sorted(best)],
            "min_other": min(rest) if rest else None}


def comparable(a: Any, b: Any) -> bool:
    """Same axis types and overlapping value ranges of similar extent; otherwise a tolerance
    in one curve's units is meaningless for the other."""
    if a.x_scale != b.x_scale or a.y_scale != b.y_scale:
        return False
    for k, scale in ((0, a.x_scale), (1, a.y_scale)):
        va = [p[k] for p in a.points]
        vb = [p[k] for p in b.points]
        if scale == "log":
            if min(va) <= 0 or min(vb) <= 0:
                return False
            va, vb = [math.log10(v) for v in va], [math.log10(v) for v in vb]
        lo, hi = max(min(va), min(vb)), min(max(va), max(vb))
        sa, sb = max(va) - min(va), max(vb) - min(vb)
        if hi < lo or (k == 0 and (hi - lo) < 0.3 * min(sa, sb)):
            return False
        if scale != "log" and min(sa, sb) > 0 and max(sa, sb) / min(sa, sb) > 20:
            return False
    return True


def _expected_pair(a: Any, b: Any) -> bool:
    same_panel = a.figure == b.figure and a.panel == b.panel
    return same_panel and a.kind != b.kind


def _anchor(doc_id: str, c: Any) -> Anchor:
    xs = [p[0] for p in c.pts_pdf]
    ys = [p[1] for p in c.pts_pdf]
    return Anchor(doc_id=doc_id, page=c.page, bbox=(min(xs), min(ys), max(xs), max(ys)),
                  locator=f"{c.figure}, panel {c.panel}, {c.kind} {c.id.rsplit(':', 1)[-1]}",
                  verbatim="")


@register
class DupCurvesIntra:
    id = "dup.curves_intra.v1"
    tier = Tier.T0
    requires = frozenset({"curves"})
    description = "Curves in different panels/figures (or series) carrying the same points"

    def applicable(self, ctx: DetectorContext) -> bool:
        return sum(_usable(c) for c in ctx.curves) >= 2

    def run(self, ctx: DetectorContext) -> DetectorRun:
        curves = [c for c in ctx.curves if _usable(c)]
        tested, findings = 0, []
        partial: list[tuple[Any, Any, dict[str, Any]]] = []
        control_max = n_controls = 0
        for i, a in enumerate(curves):
            for b in curves[i + 1:]:
                if _expected_pair(a, b) or not comparable(a, b):
                    continue
                tested += 1
                hit, n = match_fraction(a, b)
                how = "within 1.5 points of plot resolution"
                if not (n >= MIN_POINTS and hit >= MIN_POINTS and hit >= MATCH_FRACTION * n):
                    pm = partial_match(a, b)
                    if pm is not None and pm["matched"] < MATCH_FRACTION * pm["n"]:
                        partial.append((a, b, pm))
                    elif pm is not None and pm["matched"] >= MIN_POINTS:
                        # whole curve equal up to a calibration offset (separately digitised)
                        hit, n = pm["matched"], pm["n"]
                        how = (f"within {pm['tol']:.3g} after a common offset of "
                               f"{pm['offset']:.3g}")
                    elif pm is None and a.kind == b.kind == "markers" and \
                            len(aligned(a, b)) >= PARTIAL_MIN + 2:
                        control_max = max(control_max, _coincidences(a, b))
                        n_controls += 1
                if n >= MIN_POINTS and hit >= MIN_POINTS and hit >= MATCH_FRACTION * n:
                    same_fig = a.figure == b.figure
                    findings.append(new_finding(
                        ctx.doc_id, self.id,
                        category=Category.data_reuse,
                        severity=Severity.major if not same_fig else Severity.minor,
                        anchors=[_anchor(ctx.doc_id, a), _anchor(ctx.doc_id, b)],
                        observed=(f"{hit} of {n} points of {a.id} coincide with {b.id} "
                                  f"({how})"),
                        expected="different series carry different measurements",
                        benign_explanations_tried=[BENIGN],
                        missing=[QUESTION, "compare the two panels on the page render"],
                        extra={"matched": hit, "n": n},
                    ))
        # T1-02 / T2-03: dense line curves that are one dataset shifted in time (and level)
        dense = [c for c in curves if c.kind != "markers" and len(c.points or []) >= 50
                 and c.x_scale != "log"][:40]
        n_shift = 0
        for i, a in enumerate(dense):
            for b in dense[i + 1:]:
                if not comparable(a, b) or _expected_pair(a, b):
                    continue
                n_shift += 1
                r = shift_match(a.points, b.points, steps=201)
                if r is None or r.overlap < 50:
                    continue
                span = min(max(p[0] for p in a.points) - min(p[0] for p in a.points),
                           max(p[0] for p in b.points) - min(p[0] for p in b.points))
                worst = min(r.residual_corr.values())
                shuffled = abs(r.controls.get("shuffled_residual_corr", 1.0))
                if worst >= 0.9 and shuffled < 0.3 and abs(r.shift) > 0.02 * span:
                    findings.append(new_finding(
                        ctx.doc_id, self.id, category=Category.data_reuse,
                        severity=Severity.major,
                        anchors=[_anchor(ctx.doc_id, a), _anchor(ctx.doc_id, b)],
                        observed=(f"{b.id} equals {a.id} shifted by {r.shift:.4g} in x and "
                                  f"{r.offset:.4g} in y: high-frequency residuals correlate "
                                  + ", ".join(f"{v:.2f} (window {w})"
                                              for w, v in r.residual_corr.items())
                                  + f" over {r.overlap} points; controls: "
                                  + ", ".join(f"{k} {v:.2f}" for k, v in r.controls.items())),
                        expected="independent runs have independent noise",
                        benign_explanations_tried=["same-panel line/marker pairs excluded",
                                                   "shuffled-residual control"],
                        missing=["are both traces stated to come from the same record?"],
                        intent_tags=[IntentTag.G],
                        extra={"shift": r.shift, "offset": r.offset,
                               "residual_corr": r.residual_corr, "controls": r.controls}))
        tested += n_shift
        for a, b, pm in partial:
            xs = ", ".join(f"{x:.3g}" for x in pm["x"])
            findings.append(new_finding(
                ctx.doc_id, self.id, category=Category.data_reuse, severity=Severity.major,
                anchors=[_anchor(ctx.doc_id, a), _anchor(ctx.doc_id, b)],
                observed=(f"{pm['matched']} of {pm['n']} shared-x points of {a.id} and {b.id} "
                          f"coincide (within {pm['tol']:.3g} after a common offset of "
                          f"{pm['offset']:.3g}) at x = {xs}; the other points differ by "
                          f"≥ {pm['min_other']:.3g}. Control: in {n_controls} other marker-curve "
                          f"pairs at most {control_max} points coincided."),
                expected="independent measurements do not coincide point for point",
                benign_explanations_tried=[
                    ("converging curves excluded: the other points differ clearly, not "
                     "gradually"), BENIGN],
                missing=["the raw data files of both curves",
                         "compare the coinciding points on the page render"],
                extra={**pm, "control_max": control_max},
            ))
        return make_run(self, ctx.doc_id, tested, findings,
                        "pairs of calibrated curves (vector or digitised raster) with ≥5 "
                        "points: whole-curve matches, and partial matches split from the rest")


def _coincidences(a: Any, b: Any) -> int:
    """Points of a pair that coincide within plotting precision (control statistic)."""
    pts = aligned(a, b)
    if a.y_scale == "log":
        unit = max(_dec_per_unit(a) or 0.0, _dec_per_unit(b) or 0.0)
        tol = max(0.005, 2.5 * unit)
        return sum(abs(math.log10(y1 / y2)) <= tol for _, y1, y2 in pts if y1 > 0 and y2 > 0)
    tol = 2.5 * max(a.y_res, b.y_res)
    return sum(abs(y1 - y2) <= tol for _, y1, y2 in pts)
