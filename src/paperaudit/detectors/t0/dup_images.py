"""dup.images_intra — repeated experimental images within one paper (DET-09, v1).

Whole image objects only: identical decoded pixels, or a perceptual hash within 6 bits under
any of 8 orientations (rotations, mirrors). Logos, decorative images and chart-like bitmaps
(mostly white: plots, schematics) are excluded — the reviews found image checks pay only on
experimental images. A repeat may be legitimate (the same micrograph shown again and said so);
the finding lists that as the explanation to check. Panel-level (cropped) reuse is T1-03.
"""

from __future__ import annotations

from typing import Any

from ...models import Anchor, Category, DetectorRun, Severity, Tier
from ..base import DetectorContext, register
from ..tablekit import make_run, new_finding


@register
class DupImagesIntra:
    id = "dup.images_intra.v1"
    tier = Tier.T0
    requires = frozenset({"images"})
    description = "Repeated experimental images (exact, near, rotated or mirrored)"

    def applicable(self, ctx: DetectorContext) -> bool:
        return bool(ctx.images)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        from ...extract.images import similar_pairs

        pool = [r for r in ctx.images if r.role == "content" and r.hint != "chart_like"]
        by_id = {r.id: r for r in pool}
        pairs = similar_pairs(pool)
        n = len(pool)
        findings = []
        for p in pairs:
            a, b = by_id[p.a], by_id[p.b]
            transformed = p.orientation != "identity"
            findings.append(new_finding(
                ctx.doc_id, self.id, category=Category.data_reuse,
                severity=Severity.major if (p.exact or transformed) else Severity.minor,
                anchors=[Anchor(doc_id=ctx.doc_id, page=a.page, bbox=a.bbox,
                                locator=f"{a.figure_id or 'image'} {a.id}", verbatim=""),
                         Anchor(doc_id=ctx.doc_id, page=b.page, bbox=b.bbox,
                                locator=f"{b.figure_id or 'image'} {b.id}", verbatim="")],
                observed=(f"{a.id} ({a.figure_id or '?'}) and {b.id} ({b.figure_id or '?'}) "
                          + ("have identical pixels" if p.exact else
                             f"match within {p.distance}/64 hash bits"
                             + (f" after {p.orientation}" if transformed else ""))),
                expected="different samples/conditions give different images",
                benign_explanations_tried=["logos, decorative and chart-like images excluded"],
                missing=["is the repeat stated (same sample shown twice)? compare the captions",
                         "inspect both images side by side"],
                extra={"distance": p.distance, "orientation": p.orientation, "exact": p.exact},
            ))
        p_tested, p_note = self._panels(ctx, pool, findings, {(p.a, p.b) for p in pairs})
        return make_run(self, ctx.doc_id, n * (n - 1) // 2 + p_tested, findings,
                        f"{n} experimental-looking whole images compared pairwise "
                        f"(8 orientations); {p_note}")

    def _panels(self, ctx: DetectorContext, pool: list[Any], findings: list[Any],
                whole: set[tuple[str, str]]) -> tuple[int, str]:
        pdf = ctx.config.get("pdf")
        try:
            import cv2  # noqa: F401
        except ImportError:
            return 0, "panel crops not compared (OpenCV not installed)"
        if not pdf or not pool:
            return 0, "panel crops not compared (no images)"
        from ...extract.panels import panel_matches
        from ...extract.pdf import PdfDocument

        arrays = []
        with PdfDocument(pdf) as doc:
            for r in pool:
                im = next((o for o in doc.image_objects(r.page)
                           if (o.src_width, o.src_height) == (r.px_width, r.px_height)), None)
                arr = doc.image_array(r.page, im) if im is not None else None
                if arr is not None:
                    arrays.append((r.id, r.figure_id, r.page, arr))
        tested, matches = panel_matches(arrays)
        for m in matches:
            a, b = m["a"], m["b"]
            if a.image_id != b.image_id and ((a.image_id, b.image_id) in whole
                                             or (b.image_id, a.image_id) in whole):
                continue        # already reported as a whole-image repeat
            findings.append(new_finding(
                ctx.doc_id, self.id, category=Category.data_reuse, severity=Severity.major,
                anchors=[Anchor(doc_id=ctx.doc_id, page=a.page, locator=f"{a.figure or 'image'} "
                                f"{a.id}", verbatim=""),
                         Anchor(doc_id=ctx.doc_id, page=b.page, locator=f"{b.figure or 'image'} "
                                f"{b.id}", verbatim="")],
                observed=(f"panel {a.id} reappears in {b.id}: {m['inliers']} matched features "
                          f"({m['ratio']:.0%} consistent) under one transform (scale "
                          f"{m['scale']}, rotation {m['angle']}°); aligned pixels correlate "
                          f"{m['ncc']} over {m['overlap']:.0%} of the smaller panel"),
                expected="different panels show different fields of view",
                benign_explanations_tried=[("feature matches must agree on one similarity "
                                            "transform (RANSAC)"),
                                           "shared axes/labels excluded by pixel correlation",
                                           "mostly white (chart) panels skipped"],
                missing=["overlapping fields of view stated (e.g. a zoomed inset)?",
                         "inspect both panels side by side"],
                extra={k: v for k, v in m.items() if k not in ("a", "b")},
            ))
        return tested, f"{tested} panel pairs compared (ORB + RANSAC)"
