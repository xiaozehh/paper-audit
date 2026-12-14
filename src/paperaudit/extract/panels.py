"""Panel-level image comparison (T1-03, v1).

Figures often pack several micrographs into one bitmap, and reuse happens between panels
(cropped, shifted, rotated or scaled). Each experimental-looking bitmap is split at white
gutters into panels; panels are described with ORB features and every pair of panels from
different positions is matched with a RANSAC similarity transform. Enough geometrically
consistent inliers mean one panel (or a crop of it) reappears in another. Requires OpenCV.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

MIN_SIDE = 80
MIN_INLIERS = 30
MIN_RATIO = 0.3
MIN_NCC = 0.95           # pixel agreement after alignment: real copies, not shared axes/text
MIN_OVERLAP = 0.25       # aligned overlap as a fraction of the smaller panel
MAX_WHITE = 0.5          # mostly white panels are charts or schematics


def aligned_ncc(ga: np.ndarray, gb: np.ndarray, mat: Any) -> tuple[float, float]:
    """Normalised cross-correlation of panel a warped onto panel b, over their overlap."""
    import cv2

    h, w = gb.shape
    warped = cv2.warpAffine(ga, mat, (w, h), flags=cv2.INTER_LINEAR, borderValue=-1.0)
    mask = cv2.warpAffine(np.ones_like(ga, np.uint8), mat, (w, h), flags=cv2.INTER_NEAREST) > 0
    frac = float(mask.sum()) / min(ga.size, gb.size)
    if mask.sum() < 400:
        return 0.0, frac
    x, y = warped[mask].astype(float), gb[mask].astype(float)
    x, y = x - x.mean(), y - y.mean()
    den = float(np.sqrt((x * x).sum() * (y * y).sum()))
    return (float((x * y).sum()) / den if den else 0.0), frac


@dataclass
class Panel:
    image_id: str
    figure: str | None
    page: int
    box: tuple[int, int, int, int]          # x0, y0, x1, y1 in image pixels
    kp: Any = None
    des: Any = None
    gray: Any = None

    @property
    def id(self) -> str:
        return f"{self.image_id}[{self.box[0]},{self.box[1]}]"


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    out, start = [], None
    for i, v in enumerate(list(mask) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    return out


def split_panels(gray: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Split at rows/columns that are almost entirely white (gutters), one level each way."""
    h, w = gray.shape
    content_rows = (gray < 235).mean(axis=1) > 0.02
    boxes = []
    for y0, y1 in _runs(content_rows):
        if y1 - y0 < MIN_SIDE:
            continue
        band = gray[y0:y1]
        content_cols = (band < 235).mean(axis=0) > 0.02
        for x0, x1 in _runs(content_cols):
            if x1 - x0 >= MIN_SIDE:
                boxes.append((x0, y0, x1, y1))
    return boxes or [(0, 0, w, h)]


def describe(gray: np.ndarray, box: tuple[int, int, int, int]) -> tuple[Any, Any]:
    import cv2

    x0, y0, x1, y1 = box
    sub = gray[y0:y1, x0:x1]
    orb = cv2.ORB_create(nfeatures=1500)
    return orb.detectAndCompute(sub, None)


def match(a: Panel, b: Panel) -> tuple[int, float, Any] | None:
    import cv2

    if a.des is None or b.des is None or len(a.des) < MIN_INLIERS or len(b.des) < MIN_INLIERS:
        return None
    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    ms = bf.match(a.des, b.des)
    if len(ms) < MIN_INLIERS:
        return None
    src = np.float32([a.kp[m.queryIdx].pt for m in ms]).reshape(-1, 1, 2)
    dst = np.float32([b.kp[m.trainIdx].pt for m in ms]).reshape(-1, 1, 2)
    mat, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC,
                                           ransacReprojThreshold=3.0)
    if mat is None or inl is None:
        return None
    n = int(inl.sum())
    return n, n / len(ms), mat


def panel_matches(images: list[tuple[str, str | None, int, np.ndarray]]
                  ) -> tuple[int, list[dict[str, Any]]]:
    """images: (image id, figure id, page, RGB array). Returns (pairs tested, matches)."""
    import cv2

    panels: list[Panel] = []
    for iid, fig, page, rgb in images:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        for box in split_panels(gray):
            x0, y0, x1, y1 = box
            sub = gray[y0:y1, x0:x1]
            if (sub > 235).mean() > MAX_WHITE:
                continue                       # chart / schematic panel
            p = Panel(iid, fig, page, box, gray=sub)
            p.kp, p.des = describe(gray, box)
            panels.append(p)
    tested, out = 0, []
    for i, a in enumerate(panels):
        for b in panels[i + 1:]:
            tested += 1
            m = match(a, b)
            if m is None:
                continue
            n, ratio, mat = m
            if n < MIN_INLIERS or ratio < MIN_RATIO:
                continue
            ncc, overlap = aligned_ncc(a.gray, b.gray, mat)
            if ncc >= MIN_NCC and overlap >= MIN_OVERLAP:
                scale = float(np.hypot(mat[0, 0], mat[1, 0]))
                angle = float(np.degrees(np.arctan2(mat[1, 0], mat[0, 0])))
                out.append({"a": a, "b": b, "inliers": n, "ratio": round(ratio, 2),
                            "ncc": round(ncc, 3), "overlap": round(overlap, 2),
                            "scale": round(scale, 3), "angle": round(angle, 1)})
    return tested, out
