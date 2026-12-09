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
from typing import Any

from ...models import Anchor, Category, DetectorRun, Severity, Tier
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
        for i, a in enumerate(curves):
            for b in curves[i + 1:]:
                if _expected_pair(a, b):
                    continue
                tested += 1
                hit, n = match_fraction(a, b)
                if n >= MIN_POINTS and hit >= MIN_POINTS and hit >= MATCH_FRACTION * n:
                    same_fig = a.figure == b.figure
                    findings.append(new_finding(
                        ctx.doc_id, self.id,
                        category=Category.data_reuse,
                        severity=Severity.major if not same_fig else Severity.minor,
                        anchors=[_anchor(ctx.doc_id, a), _anchor(ctx.doc_id, b)],
                        observed=(f"{hit} of {n} points of {a.id} coincide with {b.id} "
                                  f"(within 1.5 points of plot resolution)"),
                        expected="different series carry different measurements",
                        benign_explanations_tried=[BENIGN],
                        missing=[QUESTION, "compare the two panels on the page render"],
                        extra={"matched": hit, "n": n},
                    ))
        return make_run(self, ctx.doc_id, tested, findings,
                        "pairs of calibrated vector curves with ≥5 points")
