"""Raster plot digitisation (T1-01, v1).

Scope: plots embedded as bitmaps with a dark rectangular frame (MATLAB / Origin / matplotlib
style), black tick marks, numeric or 10^k tick labels, and coloured series drawn as markers
(optionally joined by lines). Each series is read as the centres of its markers.

Steps, all in image pixels:

1. dark pixels → long horizontal / vertical runs → rectangular frames (panels). Frames nested
   inside a panel (legends, insets) are masked out of that panel.
2. tick marks: dark runs perpendicular to the bottom / left edge, inside the frame; the longest
   ones are the major ticks.
3. tick labels: each major tick's label is cropped and read with tesseract. ``10^k`` labels are
   detected by a superscript (glyphs whose bottom lies above the base text's middle); the
   exponents must form consecutive integers, so one misread label is outvoted.
4. series: non-grey pixels clustered by hue; markers are the parts of each colour mask thicker
   than its lines (distance transform), one point per connected component.

Nothing here guesses a value: an axis that cannot be calibrated leaves the panel ``uncalibrated``
and the curves carry pixel positions only. Requires numpy, opencv (``image`` extra) and, for
labels, pytesseract with the tesseract binary (``ocr`` extra).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import numpy as np

from .curves import Axis, Curve, FigureCurves, PlotBox, Tick
from .pdf import BBox, PdfDocument

MIN_PIXELS = 400_000          # smaller bitmaps are photos, logos, equations
DARK = 215                    # luminance below this (and low saturation) is line ink; thin
                             # anti-aliased axes come out mid-grey, grid lines ~230


@dataclass
class Frame:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    @property
    def h(self) -> int:
        return self.y1 - self.y0

    def contains(self, o: Frame, pad: int = 2) -> bool:
        return (o.x0 >= self.x0 - pad and o.x1 <= self.x1 + pad and o.y0 >= self.y0 - pad
                and o.y1 <= self.y1 + pad and (o.w, o.h) != (self.w, self.h))


def _cv() -> Any:
    try:
        import cv2
    except ImportError:          # pragma: no cover - optional dependency
        return None
    return cv2


def _components(mask: np.ndarray) -> tuple[int, Any, Any, Any]:
    """cv2.connectedComponentsWithStats, safe on empty or degenerate masks (OpenCV can crash
    on a zero-sized input)."""
    if mask.ndim != 2 or mask.shape[0] < 2 or mask.shape[1] < 2 or not mask.any():
        return 1, None, np.zeros((1, 5), int), np.zeros((1, 2), float)
    m = np.ascontiguousarray(mask, dtype=np.uint8)
    n, lab, stats, cents = _cv().connectedComponentsWithStats(m, connectivity=8)
    return int(n), lab, stats, cents


# ───────────────────────────── frames ─────────────────────────────

def _runs(mask: np.ndarray, min_len: int) -> list[tuple[int, int, int]]:
    """Horizontal runs of True of length ≥ min_len: (row, start, end)."""
    out = []
    for y in range(mask.shape[0]):
        row = mask[y]
        if row.sum() < min_len:
            continue
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        for s, e in zip(starts, ends, strict=True):
            if e - s >= min_len:
                out.append((y, int(s), int(e)))
    return out


def _segments(mask: np.ndarray, min_len: int) -> list[tuple[int, int, int]]:
    """Merge runs on adjacent rows (a 2–4 px thick line) into (centre row, start, end)."""
    segs: list[list[int]] = []
    for y, s, e in _runs(mask, min_len):
        for g in segs:
            if y - g[1] <= 1 and abs(s - g[2]) <= 3 and abs(e - g[3]) <= 3:
                g[1] = y
                break
        else:
            segs.append([y, y, s, e])
    return [((a + b) // 2, s, e) for a, b, s, e in segs]


def _open_axes(dh: np.ndarray, dv: np.ndarray, min_frac: float,
               closed: list[Frame]) -> list[Frame]:
    """Plots drawn with only a left and a bottom axis (no box): a vertical and a horizontal
    line meeting at the lower-left corner. The frame's top is the left axis' top, its right
    end the bottom axis' end."""
    h, w = dh.shape
    hs = _segments(dh, int(min_frac * w))
    vs = _segments(dv.T, int(min_frac * h))          # (col, y_start, y_end)
    out = []
    for x, ya, yb in vs:
        for y, xa, xb in hs:
            if abs(y - yb) <= 6 and abs(x - xa) <= 6 and xb - xa > 0.08 * w:
                f = Frame(x, ya, xb, y)
                inside = any(abs(f.x0 - g.x0) < 10 and abs(f.y1 - g.y1) < 10 for g in closed)
                if not inside:
                    out.append(f)
                break
    return out


def find_frames(dark: np.ndarray, min_frac: float = 0.08,
                colored: np.ndarray | None = None) -> list[Frame]:
    """Rectangles drawn in ink. Markers sitting on the frame interrupt it, so coloured pixels
    count as ink here; small gaps (anti-aliasing) are closed; sides need 90 % coverage."""
    cv2 = _cv()
    h, w = dark.shape
    gap = 5
    m = (dark | colored if colored is not None else dark).astype(np.uint8)
    # a 1-px line drawn at a half-pixel offset is split over two faint rows: close across 3
    dh = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, gap), np.uint8)).astype(bool)
    dv = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((gap, 3), np.uint8)).astype(bool)
    hs = _segments(dh, int(min_frac * w))

    def side(x: int, a: int, b: int) -> float:
        lo, hi = max(0, x - 3), min(w, x + 4)
        return float(dv[a:b, lo:hi].any(axis=1).mean())

    frames: list[Frame] = []
    used: set[int] = set()
    for i, (yt, xs, xe) in enumerate(hs):
        if i in used:
            continue
        for j in range(i + 1, len(hs)):
            yb, xs2, xe2 = hs[j]
            if j in used or yb - yt < 0.05 * h:
                continue
            x0, x1 = max(xs, xs2), min(xe, xe2)
            tol = 0.03 * max(xe - xs, xe2 - xs2) + 4
            if abs(xs - xs2) > tol or abs(xe - xe2) > tol:
                continue
            # the frame's corners: snap x0/x1 to the ink column with best coverage
            best0 = max(range(x0 - 4, x0 + 40), key=lambda x: side(x, yt, yb))
            best1 = max(range(x1 - 40, x1 + 5), key=lambda x: side(x, yt, yb))
            if side(best0, yt, yb) < 0.9 or side(best1, yt, yb) < 0.9:
                continue
            frames.append(Frame(best0, yt, best1, yb))
            used.add(j)
            break
    frames += _open_axes(dh, dv, min_frac, frames)
    out: list[Frame] = []
    for f in sorted(frames, key=lambda f: -f.w * f.h):
        if not any(abs(f.x0 - g.x0) < 8 and abs(f.y0 - g.y0) < 8 and abs(f.x1 - g.x1) < 8
                   and abs(f.y1 - g.y1) < 8 for g in out):
            out.append(f)
    return out


# ───────────────────────────── ticks and labels ─────────────────────────────

def _tick_marks(ink: np.ndarray, f: Frame, orientation: str) -> list[int]:
    """Centres of the major tick marks on the bottom / left edge (inward ticks first, then
    outward ones): the longest marks (minor ticks of a log axis are shorter)."""
    inner = _tick_side(ink, f, orientation, outward=False)
    return inner if len(inner) >= 2 else _tick_side(ink, f, orientation, outward=True)


def _tick_side(ink: np.ndarray, f: Frame, orientation: str, outward: bool) -> list[int]:
    depth = max(12, int(0.05 * (f.h if orientation == "x" else f.w)))
    h = ink.shape[0]
    if orientation == "x" and not outward:
        zone = ink[f.y1 - depth:f.y1 - 3, f.x0 + 4:f.x1 - 3][::-1].T     # rows: positions
        off = f.x0 + 4
    elif orientation == "x":
        zone = ink[f.y1 + 3:min(h, f.y1 + depth), f.x0 - 2:f.x1 + 3].T
        off = f.x0 - 2
    elif not outward:
        zone = ink[f.y0 + 3:f.y1 - 4, f.x0 + 4:f.x0 + depth]
        off = f.y0 + 3
    else:
        zone = ink[f.y0 - 2:f.y1 + 3, max(0, f.x0 - depth):f.x0 - 3][:, ::-1]
        off = f.y0 - 2
    if zone.size == 0:
        return []
    # skip the frame line itself: measure the ink run starting after its thickness
    edge = int(np.argmax(~zone.all(axis=0))) if (~zone.all(axis=0)).any() else 0
    runs = np.zeros(zone.shape[0], int)
    for i, row in enumerate(zone[:, edge:]):
        n = int(np.argmax(~row)) if (~row).any() else row.size
        runs[i] = n
    if runs.size == 0:
        return []
    runs[runs >= zone.shape[1] - edge - 1] = 0        # the perpendicular frame side
    if runs.max() < 2:
        return []
    hits = np.flatnonzero(runs >= 0.75 * runs.max())
    groups: list[list[int]] = []
    for p in hits:
        if groups and p - groups[-1][-1] <= 2:
            groups[-1].append(int(p))
        else:
            groups.append([int(p)])
    return [off + round(sum(g) / len(g)) for g in groups if len(g) <= 8]


def _label_groups(ink: np.ndarray, f: Frame) -> tuple[list[tuple[int, int, int, int]],
                                                    list[tuple[int, int, int, int]]]:
    """Tick-label boxes (x0, y0, x1, y1) below and left of a frame.

    Glyphs are grouped in 2-D (a superscript and its base, the digits of one number), then a
    group is an x label if its centre lies below the frame within its width, a y label if it
    lies left of the frame, right-aligned against the axis. Axis titles are further away and
    are dropped by those distance limits."""
    h, w = ink.shape
    zx0, zx1 = max(0, f.x0 - int(0.25 * f.w)), min(w, f.x1 + int(0.06 * f.w))
    zy0, zy1 = max(0, f.y0 - int(0.06 * f.h)), min(h, f.y1 + int(0.2 * f.h))
    zone = ink[zy0:zy1, zx0:zx1].copy()
    zone[max(0, f.y0 - zy0 - 3):f.y1 - zy0 + 4, max(0, f.x0 - zx0 - 3):f.x1 - zx0 + 4] = False
    n, _lab, stats, _ = _components(zone)
    comps = [[int(stats[i][0]) + zx0, int(stats[i][1]) + zy0,
              int(stats[i][0] + stats[i][2]) + zx0, int(stats[i][1] + stats[i][3]) + zy0]
             for i in range(1, n) if stats[i][4] >= 3]
    if not comps:
        return [], []
    size = float(np.median([c[3] - c[1] for c in comps if c[3] - c[1] > 4] or [10]))
    pad = 0.2 * size
    groups: list[list[int]] = []
    for c in sorted(comps):
        merged = True
        box = list(c)
        while merged:
            merged = False
            for g in groups:
                v_overlap = min(box[3], g[3]) - max(box[1], g[1])
                touching = (box[0] - 3 <= g[2] and g[0] - 3 <= box[2]
                            and box[1] - 3 <= g[3] and g[1] - 3 <= box[3])
                if touching or (box[0] - pad <= g[2] + pad and g[0] - pad <= box[2] + pad
                                and v_overlap >= 0.15 * min(box[3] - box[1], g[3] - g[1])):
                    box = [min(box[0], g[0]), min(box[1], g[1]), max(box[2], g[2]),
                           max(box[3], g[3])]
                    groups.remove(g)
                    merged = True
                    break
        groups.append(box)
    xs, ys = [], []
    for g in groups:
        cx, cy = (g[0] + g[2]) / 2, (g[1] + g[3]) / 2
        gw, gh = g[2] - g[0], g[3] - g[1]
        if gh < 0.5 * size or gh > 2.5 * size:
            continue                      # specks, or a label fused with something else
        if cx < f.x0 - 0.3 * gw and g[2] >= f.x0 - 0.04 * f.w - 6 and \
                f.y0 - 0.06 * f.h <= cy <= f.y1 + 0.06 * f.h:
            ys.append((g[0], g[1], g[2], g[3]))
        elif cy > f.y1 and g[1] <= f.y1 + 0.06 * f.h and f.x0 - 0.06 * f.w <= cx <= \
                f.x1 + 0.06 * f.w and gw <= 0.15 * f.w:
            xs.append((g[0], g[1], g[2], g[3]))
    return sorted(xs), sorted(ys, key=lambda g: g[1])


EXP = re.compile(r"^[-−–]?\d{1,2}$")
NUM = re.compile(r"^[-−–]?\d+(?:\.\d+)?$")


def _ocr(img: np.ndarray, whitelist: str, pattern: re.Pattern[str]) -> str:
    """Tesseract on one short token; page-segmentation modes tried until the text parses
    (single glyphs such as a superscript '0' are often missed by line mode)."""
    import pytesseract

    raw = ""
    for psm in (7, 8, 13):
        cfg = f"--psm {psm} -c tessedit_char_whitelist={whitelist}"
        raw = str(pytesseract.image_to_string(img, config=cfg)).strip().replace(" ", "")
        raw = raw.replace("−", "-").replace("–", "-")
        if pattern.match(raw):
            return raw
    return raw


def _crop_label(ink: np.ndarray, gray: np.ndarray, x0: int, y0: int, x1: int, y1: int
                ) -> tuple[np.ndarray, np.ndarray] | None:
    h, w = ink.shape
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    sub = ink[y0:y1, x0:x1]
    ys, xs = np.nonzero(sub)
    if len(xs) < 5:
        return None
    return sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1], \
        gray[y0 + ys.min():y0 + ys.max() + 1, x0 + xs.min():x0 + xs.max() + 1]


def _read_label(ink: np.ndarray, gray: np.ndarray) -> tuple[str, float | None, bool]:
    """(raw, value, is_power). A superscript is ink whose bottom is above the base's middle."""
    cv2 = _cv()
    n, _lab, stats, _ = _components(ink)
    comps = [tuple(int(v) for v in stats[i]) for i in range(1, n) if stats[i][4] >= 3]
    if not comps:
        return "", None, False
    bottom = max(c[1] + c[3] for c in comps)
    hmax = max(c[3] for c in comps)
    base = [c for c in comps if c[1] + c[3] >= bottom - 0.15 * hmax and c[3] >= 0.5 * hmax]
    if not base:
        base = [max(comps, key=lambda c: c[3])]
    base_top = min(c[1] for c in base)
    base_h = bottom - base_top
    sup = [c for c in comps if c not in base and c[1] + c[3] <= base_top + 0.6 * base_h]
    def big(g: np.ndarray) -> np.ndarray:
        scale = max(1.0, 60.0 / max(1, g.shape[0]))       # OCR likes ~60 px tall text
        return cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    if sup:
        x0 = min(c[0] for c in sup)
        x1 = max(c[0] + c[2] for c in sup)
        y1 = max(c[1] + c[3] for c in sup)
        crop = gray[:y1 + 1, max(0, x0 - 1):x1 + 1]
        crop = cv2.copyMakeBorder(big(crop), 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        raw = _ocr(crop, "-0123456789", EXP)
        if EXP.match(raw):
            return f"10^{raw}", float(10 ** int(raw)), True
        return f"10^{raw}?", None, True
    crop = cv2.copyMakeBorder(big(gray), 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    raw = _ocr(crop, "-.0123456789", NUM)
    if NUM.match(raw):
        return raw, float(raw), False
    return raw, None, False


def _labels(ink: np.ndarray, gray: np.ndarray, f: Frame, orientation: str
            ) -> tuple[list[tuple[int, str, float | None, bool]], set[int]]:
    """Read each tick label and place it at the tick mark nearest its centre."""
    marks = _tick_marks(ink, f, orientation)
    gaps = [b - a for a, b in pairwise(marks)]
    snap = 0.35 * float(np.median(gaps)) if gaps else 6.0
    out = []
    snapped: set[int] = set()
    xs, ys = _label_groups(ink, f)
    for bx in xs if orientation == "x" else ys:
        sub, g = ink[bx[1]:bx[3], bx[0]:bx[2]], gray[bx[1]:bx[3], bx[0]:bx[2]]
        raw, val, power = _read_label(sub, g)
        if orientation == "x":
            c = (bx[0] + bx[2]) / 2
        else:
            c = _base_centre(sub) + bx[1]
        near = min(marks, key=lambda m: abs(m - c)) if marks else None
        if near is not None and abs(near - c) <= snap:
            snapped.add(int(near))
            pos = near
        else:
            pos = round(c)
        out.append((int(pos), raw, val, power))
    out.sort()
    return out, snapped


def _base_centre(sub: np.ndarray) -> float:
    """Vertical centre of the full-height glyphs (a superscript would bias the box centre)."""
    rows = np.flatnonzero(sub.any(axis=1))
    n, _l, stats, _ = _components(sub)
    comps = [stats[i] for i in range(1, n) if stats[i][4] >= 3]
    if not comps:
        return float(rows.mean()) if len(rows) else 0.0
    hmax = max(int(c[3]) for c in comps)
    base = [c for c in comps if c[3] >= 0.75 * hmax]
    top = min(int(c[1]) for c in base)
    bottom = max(int(c[1] + c[3]) for c in base)
    return (top + bottom) / 2


def calibrate(orientation: str, read: tuple[list[tuple[int, str, float | None, bool]], set[int]]
              ) -> Axis:
    """Fit pixel → value. For 10^k labels the exponents must step by one per major tick; the
    majority offset decides, so one misread exponent cannot shift the axis. Positions taken
    from tick marks are exact; when at least two labels sit on tick marks, only those are fit."""
    labels, snapped = read
    axis = Axis(orientation)
    if len(labels) < 2:
        axis.notes.append(f"{len(labels)} tick label(s) read; cannot calibrate")
        return axis
    powers = sum(p for *_, p in labels) > len(labels) / 2
    if powers:
        dropped = sum(not p for *_, p in labels)
        labels = [lab for lab in labels if lab[3]]       # stray text read as a plain number
        if dropped:
            axis.notes.append(f"{dropped} non-power label(s) ignored on a 10^k axis")
        exps = [(t, round(math.log10(v))) if v else (t, None) for t, _, v, _ in labels]
        gaps = [b[0] - a[0] for a, b in pairwise(exps) if b[0] > a[0]]
        step = float(np.median(gaps)) if gaps else 0.0
        if step <= 0:
            axis.notes.append("tick labels overlap; not calibrated")
            return axis
        # label index along the axis, allowing for a label that could not be found
        idx = [round((t - exps[0][0]) / step) for t, _ in exps]
        votes: dict[int, int] = {}
        for k, (_, e) in zip(idx, exps, strict=True):
            if e is not None:
                sign = -1 if orientation == "y" else 1      # y pixels grow downwards
                votes[e - sign * k] = votes.get(e - sign * k, 0) + 1
        if not votes:
            axis.notes.append("no exponent could be read")
            return axis
        off, n = max(votes.items(), key=lambda kv: kv[1])
        if n < 2:
            axis.notes.append("tick exponents disagree; not calibrated")
            return axis
        sign = -1 if orientation == "y" else 1
        pts = [(float(t), float(off + sign * k)) for k, (t, _) in zip(idx, exps, strict=True)]
        bad = sum(1 for k, (_, e) in zip(idx, exps, strict=True)
                  if e is not None and e != off + sign * k)
        if bad:
            axis.notes.append(f"{bad} exponent(s) misread; corrected by sequence")
        axis.scale = "log"
        axis.ticks = [Tick(t, f"10^{int(v)}", 10 ** v) for t, v in pts]
    else:
        pts = [(float(t), v) for t, _, v, _ in labels if v is not None]
        if len(pts) < 2:
            axis.notes.append("tick labels unreadable; not calibrated")
            return axis
        axis.scale = "linear"
        axis.ticks = [Tick(t, str(v), v) for t, v in pts]
    if sum(p in snapped for p, _ in pts) >= 2:
        pts = [(p, v) for p, v in pts if p in snapped]
    xs = np.array([p for p, _ in pts])
    ys = np.array([v for _, v in pts])
    if len(set(xs.tolist())) < 2 or len(set(ys.tolist())) < 2:
        axis.scale = None
        axis.notes.append("tick labels do not span the axis")
        return axis
    b, a = np.polyfit(xs, ys, 1)
    resid = np.abs((ys - a) / b - xs)
    if resid.max() > max(3.0, 0.02 * (xs.max() - xs.min())):
        # one bad linear label: retry without the worst
        if axis.scale == "linear" and len(pts) >= 4:
            k = int(resid.argmax())
            xs, ys = np.delete(xs, k), np.delete(ys, k)
            b, a = np.polyfit(xs, ys, 1)
            resid = np.abs((ys - a) / b - xs)
            axis.notes.append("one tick label disagrees with the others; left out")
        if resid.max() > max(3.0, 0.02 * (xs.max() - xs.min())):
            axis.scale = None
            axis.notes.append("tick positions do not fit the labels")
            return axis
    axis.a, axis.b, axis.residual_pt = float(a), float(b), float(resid.max())
    return axis


# ───────────────────────────── series ─────────────────────────────

def _hue_clusters(rgb: np.ndarray, colored: np.ndarray) -> list[np.ndarray]:
    """One mask per series colour: hue histogram split at its valleys (red and orange, or
    blue and cyan, are neighbours on the hue circle and must not merge)."""
    cv2 = _cv()
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue = hsv[..., 0].astype(int)            # 0..179
    hist = np.bincount(hue[colored], minlength=180).astype(float)
    if hist.sum() == 0:
        return []
    k = np.array([1, 2, 3, 2, 1], float) / 9
    sm = np.convolve(np.concatenate((hist[-2:], hist, hist[:2])), k, mode="same")[2:-2]
    floor = max(0.01 * sm.max(), 1.0)
    # peaks: local maxima above the floor
    peaks = [h for h in range(180) if sm[h] > floor and sm[h] >= sm[(h - 1) % 180]
             and sm[h] > sm[(h + 1) % 180]]
    if not peaks:
        return []
    # merge peaks not separated by a valley below 30 % of the smaller peak
    def valley(a: int, b: int) -> float:
        span = [(a + i) % 180 for i in range((b - a) % 180 + 1)]
        return float(min(sm[h] for h in span))

    merged: list[int] = [peaks[0]]
    for p in peaks[1:]:
        q = merged[-1]
        if valley(q, p) >= 0.3 * min(sm[q], sm[p]):
            if sm[p] > sm[q]:
                merged[-1] = p
        else:
            merged.append(p)
    if len(merged) > 1 and valley(merged[-1], merged[0]) >= 0.3 * min(sm[merged[-1]],
                                                                     sm[merged[0]]):
        merged.pop()
    masks = []
    for i, p in enumerate(merged):
        prev, nxt = merged[i - 1], merged[(i + 1) % len(merged)]
        if len(merged) == 1:
            band = [h for h in range(180) if sm[h] > floor]
        else:
            # band edges at the valley minima towards the neighbouring peaks
            lo, hi = _argmin_between(sm, prev, p), _argmin_between(sm, p, nxt)
            band = [(lo + j) % 180 for j in range((hi - lo) % 180 + 1)]
        sel = colored & np.isin(hue, band)
        if sel.sum() >= 200:
            masks.append(sel)
    return masks


def _argmin_between(sm: np.ndarray, a: int, b: int) -> int:
    span = [(a + j) % 180 for j in range((b - a) % 180 + 1)]
    return min(span, key=lambda h: float(sm[h]))


def _markers(mask: np.ndarray) -> list[tuple[float, float]]:
    """Centres of compact blobs clearly thicker than the series' lines.

    Rings, arrows and the joining lines have a uniform stroke and fail the compactness test;
    overlapping neighbours that split one marker are merged."""
    cv2 = _cv()
    m = mask.astype(np.uint8)
    dt = cv2.distanceTransform(m, cv2.DIST_L2, 3)
    top = float(dt.max())
    if top < 2.5:
        return []
    thr = 0.55 * top
    core = (dt >= thr).astype(np.uint8)
    n, _lab, stats, cents = _components(core)
    pts = []
    for i in range(1, n):
        w, h, area = int(stats[i][2]), int(stats[i][3]), int(stats[i][4])
        if max(w, h) > 4 * top or area < 0.25 * math.pi * thr * thr:
            continue
        pts.append((float(cents[i][0]), float(cents[i][1])))
    merged: list[tuple[float, float]] = []
    for p in sorted(pts):
        for k, q in enumerate(merged):
            if math.hypot(p[0] - q[0], p[1] - q[1]) < 1.5 * top:
                merged[k] = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
                break
        else:
            merged.append(p)
    return merged


def _bars(mask: np.ndarray) -> list[tuple[float, float, float]]:
    """Filled rectangles of one colour: (x centre, y top, y bottom) in pixels."""
    n, _lab, stats, _ = _components(mask)
    out = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if w >= 6 and h >= 3 and area >= 0.85 * w * h and w <= 0.25 * mask.shape[1]:
            out.append((x + w / 2, float(y), float(y + h)))
    return out


def _color_name(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def digitize(rgb: np.ndarray, figure: str, page: int, to_page: Any = None
             ) -> tuple[list[PlotBox], list[Curve], list[str]]:
    """Digitise one bitmap. ``to_page`` maps image (x, y) to page coordinates."""
    cv2 = _cv()
    notes: list[str] = []
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    sat = rgb.max(axis=2).astype(int) - rgb.min(axis=2).astype(int)
    dark = (gray < DARK) & (sat < 60)
    ink = (gray < 140) & (sat < 60)
    colored = (sat > 70) & (gray > 25)
    frames = find_frames(dark, colored=colored)
    panels = [f for f in frames if not any(g.contains(f) for g in frames)]
    if not panels:
        return [], [], ["no framed plot found in bitmap"]
    to_page = to_page or (lambda x, y: (x, y))
    boxes: list[PlotBox] = []
    curves: list[Curve] = []
    skipped = 0
    for k, f in enumerate(sorted(panels, key=lambda f: (f.y0 // max(1, f.h // 2), f.x0))):
        xa = calibrate("x", _labels(ink, gray, f, "x"))
        ya = calibrate("y", _labels(ink, gray, f, "y"))
        if xa.scale is None and ya.scale is None:
            skipped += 1                     # a framed box without readable axes: not a plot
            continue
        p0, p1 = to_page(f.x0, f.y0), to_page(f.x1, f.y1)
        boxes.append(PlotBox((p0[0], p0[1], p1[0], p1[1]), xa, ya, "raster"))
        inner = np.zeros_like(colored)
        m = int(0.015 * max(f.w, f.h))           # markers centred on the frame edge
        inner[max(0, f.y0 - m):f.y1 + m, max(0, f.x0 - m):f.x1 + m] = True
        for g in frames:                       # legends and insets
            if f.contains(g):
                inner[max(0, g.y0 - 3):g.y1 + 4, max(0, g.x0 - 3):g.x1 + 4] = False
        sel = colored & inner
        for j, cm in enumerate(_hue_clusters(rgb, sel)):
            kind = "markers"
            pts = sorted(_markers(cm))
            bars = _bars(cm)
            if len(bars) >= 2 and len(bars) >= len(pts):
                kind = "bars"
                pts = sorted((x, top) for x, top, _ in bars)
            if len(pts) < 2 or (kind == "markers" and len(pts) < 3):
                continue
            ys, xs = np.nonzero(cm)
            cr, cg, cb = (int(v) for v in rgb[ys, xs].mean(axis=0))
            mean = (cr, cg, cb)
            data = None
            x_scale = xa.scale
            if ya.scale and (xa.scale or kind == "bars"):
                data = []
                for k2, (x, y) in enumerate(pts, 1):
                    vx = xa.value(x) if xa.scale else float(k2)   # category axis: position
                    vy = ya.value(y)
                    if vx is not None and vy is not None:
                        data.append((vx, vy))
                if not xa.scale:
                    x_scale = "category"
            curves.append(Curve(
                id=f"{figure}/r{k}/s{j}", figure=figure, page=page, panel=k, kind=kind,
                style={"color": _color_name(mean), "source": "raster"},
                pts_pdf=[to_page(x, y) for x, y in pts], points=data,
                x_scale=x_scale, y_scale=ya.scale,
                x_res=xa.resolution(pts[0][0]) if xa.scale else None,
                y_res=ya.resolution(pts[0][1]) if ya.scale else None,
                status="ok" if data else "uncalibrated",
                notes=[f"raster: {len(pts)} {kind}"] + xa.notes + ya.notes,
            ))
        notes.extend(f"raster panel {k}: {n}" for n in xa.notes + ya.notes)
    if skipped:
        notes.append(f"{skipped} framed box(es) without readable axes ignored")
    return boxes, curves, notes


def raster_curves(doc: PdfDocument, page: int, region: BBox, figure: str) -> FigureCurves | None:
    """Digitise the largest bitmap inside a figure region, if any."""
    if _cv() is None:
        return None
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        return None
    ims = [im for im in doc.image_objects(page)
           if (im.src_width or 0) * (im.src_height or 0) >= MIN_PIXELS
           and _overlap(im.bbox, region) > 0.5]
    if not ims:
        return None
    im = max(ims, key=lambda i: (i.src_width or 0) * (i.src_height or 0))
    rgb = doc.image_array(page, im)
    if rgb is None:
        return None
    sx = (im.bbox[2] - im.bbox[0]) / rgb.shape[1]
    sy = (im.bbox[3] - im.bbox[1]) / rgb.shape[0]

    def to_page(x: float, y: float) -> tuple[float, float]:
        return (im.bbox[0] + x * sx, im.bbox[1] + y * sy)

    try:
        boxes, curves, notes = digitize(rgb, figure, page, to_page)
    except (ValueError, ZeroDivisionError, IndexError) as e:
        # an unusual bitmap must never stop the audit; the figure is reported as unread
        return FigureCurves(figure, page, [], [], [f"raster digitisation failed: {e!r}"])
    return FigureCurves(figure, page, boxes, curves, notes)


def _overlap(a: BBox, b: BBox) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))
    return ix * iy / area
