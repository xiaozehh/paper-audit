"""dup.images_intra — repeated experimental images within one paper (DET-09, v1).

Whole image objects only: identical decoded pixels, or a perceptual hash within 6 bits under
any of 8 orientations (rotations, mirrors). Logos, decorative images and chart-like bitmaps
(mostly white: plots, schematics) are excluded — the reviews found image checks pay only on
experimental images. A repeat may be legitimate (the same micrograph shown again and said so);
the finding lists that as the explanation to check. Panel-level (cropped) reuse is T1-03.
"""

from __future__ import annotations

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
        return make_run(self, ctx.doc_id, n * (n - 1) // 2, findings,
                        f"{n} experimental-looking whole images compared pairwise "
                        "(8 orientations); panel-level crops not compared")
