"""Vector curve extraction (design.md §4 M3; task EXT-07).

For each figure region the steps are:

1. **Plot boxes.** Long horizontal and vertical stroked segments that meet at a lower-left corner
   (or a stroked rectangle) delimit one set of axes. A figure may hold several (panels).
2. **Ticks and labels.** Short segments perpendicular to an axis are ticks. Numeric labels are read
   from glyphs next to the axis, including powers of ten written with a superscript
   ("10" + "−3"). Each label is snapped to the nearest tick when one is close.
3. **Calibration.** A straight-line fit of label value against position: linear if it fits, else
   log10 if every value is positive and that fits. The fit residual is kept; an axis that fits
   neither is left uncalibrated and its curves keep page coordinates only.
4. **Series.** Inside a box, stroked polylines are line series (segments of the same style that
   join end to start are merged); small closed paths are markers, grouped by shape, size and
   colour, located at the vertex mean (polygons) or box centre (Bezier shapes), with markers drawn
   twice (outline + fill) merged. Axes, ticks, grid lines, backgrounds and the legend (its frame,
   samples next to legend text) are excluded.

Everything is deterministic. Each curve records the resolution of one PDF point in data units so
that later comparisons can use the right tolerance.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from itertools import pairwise
from statistics import median
from typing import Any

from .captions import Located
from .numparse import parse_number
from .pdf import BBox, Char, PdfDocument, VectorPath

LONG_FRACTION = 0.2      # an axis is at least this fraction of the figure width/height
MIN_AXIS_PT = 30.0
TICK_MAX_PT = 12.0
MARKER_MAX_PT = 14.0
EPS = 1.0


# ───────────────────────────── data model ─────────────────────────────

@dataclass
class Tick:
    pos: float          # page coordinate along the axis (x for the x axis, top-down y for y)
    raw: str
    value: float


@dataclass
class Axis:
    orientation: str                    # "x" | "y"
    scale: str | None = None            # "linear" | "log" | None (uncalibrated)
    a: float = 0.0                      # value (or log10 value) = a + b * pos
    b: float = 0.0
    ticks: list[Tick] = field(default_factory=list)
    residual_pt: float | None = None    # largest label misfit, in points
    notes: list[str] = field(default_factory=list)

    def value(self, pos: float) -> float | None:
        if self.scale == "linear":
            return self.a + self.b * pos
        if self.scale == "log":
            return float(10 ** (self.a + self.b * pos))
        return None

    def resolution(self, pos: float) -> float | None:
        """Data units spanned by one point at ``pos``."""
        if self.scale == "linear":
            return abs(self.b)
        if self.scale == "log":
            v = self.value(pos)
            return None if v is None else abs(v * math.log(10) * self.b)
        return None


@dataclass
class PlotBox:
    bbox: BBox
    x_axis: Axis
    y_axis: Axis
    basis: str                          # "corner" | "frame"


@dataclass
class Curve:
    id: str
    figure: str
    page: int
    panel: int
    kind: str                           # "line" | "markers"
    style: dict[str, Any]
    pts_pdf: list[tuple[float, float]]
    points: list[tuple[float, float]] | None
    x_scale: str | None
    y_scale: str | None
    x_res: float | None
    y_res: float | None
    status: str = "ok"                  # ok | y_only (categorical x) | uncalibrated
    notes: list[str] = field(default_factory=list)
    # for kind "errorbars": data-space (low, high) of each bar along its own direction
    bars: list[tuple[float, float]] | None = None


@dataclass
class FigureCurves:
    figure: str
    page: int
    boxes: list[PlotBox]
    curves: list[Curve]
    notes: list[str] = field(default_factory=list)


# ───────────────────────────── geometry helpers ─────────────────────────────

@dataclass
class Seg:
    x0: float
    y0: float
    x1: float
    y1: float
    path: int

    @property
    def horizontal(self) -> bool:
        return abs(self.y1 - self.y0) < 0.5

    @property
    def vertical(self) -> bool:
        return abs(self.x1 - self.x0) < 0.5

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)


THIN_PT = 2.0


def _thin(p: VectorPath) -> bool:
    """A filled sliver: axes, ticks and grid lines are often drawn as thin filled rectangles."""
    w, h = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
    return p.fill and not p.stroke and not p.bezier and min(w, h) < THIN_PT and \
        max(w, h) >= 1.0 and (p.kind == "rect" or len(p.pts) in (4, 5))


AXIS_MAX_PTS = 6        # axes, ticks and frames are simple paths; data polylines are not


def _segments(paths: list[VectorPath], simple_only: bool = True) -> list[Seg]:
    out = []
    for i, p in enumerate(paths):
        if simple_only and len(p.pts) > AXIS_MAX_PTS:
            continue
        if _thin(p):
            x0, t, x1, b = p.bbox
            if x1 - x0 < THIN_PT and b - t >= x1 - x0:
                out.append(Seg((x0 + x1) / 2, t, (x0 + x1) / 2, b, i))
            else:
                out.append(Seg(x0, (t + b) / 2, x1, (t + b) / 2, i))
            continue
        if not p.stroke or p.bezier:
            continue
        pts = p.pts
        if p.kind == "rect":
            x0, t, x1, b = p.bbox
            pts = [(x0, t), (x1, t), (x1, b), (x0, b), (x0, t)]
        for (ax, ay), (bx, by) in pairwise(pts):
            s = Seg(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by), i)
            if s.length > 0 and (s.horizontal or s.vertical):
                out.append(s)
    return out


def _inside(b: BBox, box: BBox, pad: float = EPS) -> bool:
    return (b[0] >= box[0] - pad and b[1] >= box[1] - pad and b[2] <= box[2] + pad
            and b[3] <= box[3] + pad)


def _iou(a: BBox, b: BBox) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


# ───────────────────────────── plot boxes ─────────────────────────────

def find_boxes(paths: list[VectorPath], region: BBox) -> list[tuple[BBox, str, set[int]]]:
    """Plot boxes in ``region``: (bbox, basis, indices of the paths that draw the axes)."""
    w, h = region[2] - region[0], region[3] - region[1]
    segs = [s for s in _segments(paths) if _inside((s.x0, s.y0, s.x1, s.y1), region, 3)]
    hs = [s for s in segs if s.horizontal and s.length >= max(MIN_AXIS_PT, LONG_FRACTION * w)]
    vs = [s for s in segs if s.vertical and s.length >= max(MIN_AXIS_PT, LONG_FRACTION * h)]
    found: list[tuple[BBox, str, set[int]]] = []
    for v in vs:
        for hz in hs:
            # lower-left corner: bottom of the vertical meets the left end of the horizontal
            if abs(v.y1 - hz.y0) <= 2 and abs(v.x0 - hz.x0) <= 2:
                box = (v.x0, v.y0, hz.x1, hz.y0)
                if box[2] - box[0] >= MIN_AXIS_PT and box[3] - box[1] >= MIN_AXIS_PT:
                    found.append((box, "corner", {v.path, hz.path}))
    for i, p in enumerate(paths):
        if p.kind == "rect" and p.stroke and _inside(p.bbox, region, 3):
            bw, bh = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
            if bw >= max(MIN_AXIS_PT, LONG_FRACTION * w) and \
                    bh >= max(MIN_AXIS_PT, LONG_FRACTION * h):
                found.append((p.bbox, "frame", {i}))
    # merge duplicates (frame + corner of the same axes); keep the larger box
    found.sort(key=lambda f: -(f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
    out: list[tuple[BBox, str, set[int]]] = []
    for box, basis, used in found:
        for j, (ob, obasis, oused) in enumerate(out):
            if _iou(box, ob) > 0.8:
                out[j] = (ob, obasis, oused | used)
                break
        else:
            # a box nested in another one is a legend or inset frame unless it has its own ticks;
            # keep it, the series step decides
            out.append((box, basis, used))
    out.sort(key=lambda f: (round(f[0][1] / 20), f[0][0]))
    return out


# ───────────────────────────── tick labels ─────────────────────────────

_MINUS = str.maketrans({"−": "-", "–": "-", "—": "-"})


@dataclass
class _Token:
    text: str
    script: str
    bbox: BBox

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2

    def value(self) -> float | None:
        main = self.text.translate(_MINUS).replace(" ", "")
        exp = self.script.translate(_MINUS).replace(" ", "")
        if exp:
            m = re.fullmatch(r"(?:([-+]?\d+(?:\.\d+)?)[×x·])?10", main)
            if m and re.fullmatch(r"[-+]?\d+", exp):
                mant = float(m.group(1)) if m.group(1) else 1.0
                return mant * 10.0 ** int(exp)
            return None
        if re.search(r"[A-Za-z%]", main):
            return None
        pn = parse_number(main)
        return float(pn.value) if pn.status == "ok" and pn.value is not None else None


def _tokens(chars: list[Char]) -> list[_Token]:
    chars = [c for c in chars if c.upright and c.text.strip()]
    if not chars:
        return []
    # superscript exponents can outnumber the mantissa glyphs ("10" + "−12"): take the size of
    # the largest digits as the main size
    digit_sizes = [c.size for c in chars if c.text.isdigit()]
    size = (max(digit_sizes) if digit_sizes else median(c.size for c in chars)) or 1.0
    main = [c for c in chars if c.size >= 0.85 * size]
    script = [c for c in chars if c.size < 0.85 * size]
    lines: list[list[Char]] = []
    for c in sorted(main, key=lambda c: (c.bbox[1], c.bbox[0])):
        for ln in lines:
            ref = ln[0].bbox
            overlap = min(ref[3], c.bbox[3]) - max(ref[1], c.bbox[1])
            if overlap > 0.5 * (c.bbox[3] - c.bbox[1]):
                ln.append(c)
                break
        else:
            lines.append([c])
    toks: list[tuple[list[Char], list[Char]]] = []
    for ln in lines:
        ln.sort(key=lambda c: c.bbox[0])
        cur = [ln[0]]
        for c in ln[1:]:
            if c.bbox[0] - cur[-1].bbox[2] < 0.3 * size:
                cur.append(c)
            else:
                toks.append((cur, []))
                cur = [c]
        toks.append((cur, []))
    for s in sorted(script, key=lambda c: c.bbox[0]):
        best, dist = None, 0.6 * size
        for t in toks:
            tb = t[0][-1].bbox if not t[1] else t[1][-1].bbox
            if tb[1] - size <= s.bbox[1] <= t[0][0].bbox[3]:     # raised, beside the token
                d = s.bbox[0] - tb[2]
                if -0.2 * size <= d < dist:
                    best, dist = t, d
        if best is not None:
            best[1].append(s)
    out = []
    for m, sc in toks:
        allc = m + sc     # labels are centred as a whole, exponent included
        bb = (min(c.bbox[0] for c in allc), min(c.bbox[1] for c in m),
              max(c.bbox[2] for c in allc), max(c.bbox[3] for c in m))
        out.append(_Token("".join(c.text for c in m), "".join(c.text for c in sc), bb))
    return out


def _ticks(segs: list[Seg], box: BBox, orientation: str) -> list[float]:
    """Positions of the major ticks on one axis (the longest tick class; minor ticks on log
    axes would otherwise attract labels)."""
    x0, top, x1, bottom = box
    out: list[tuple[float, float]] = []
    for s in segs:
        if s.length > TICK_MAX_PT or s.length < 1.0:
            continue
        if orientation == "x" and s.vertical and x0 - 1 <= s.x0 <= x1 + 1 and \
                (abs(s.y0 - bottom) <= 1 or abs(s.y1 - bottom) <= 1):
            out.append((s.x0, s.length))
        if orientation == "y" and s.horizontal and top - 1 <= s.y0 <= bottom + 1 and \
                (abs(s.x0 - x0) <= 1 or abs(s.x1 - x0) <= 1):
            out.append((s.y0, s.length))
    if not out:
        return []
    longest = max(length for _, length in out)
    return sorted({round(t, 2) for t, length in out if length >= 0.8 * longest})


def _calibrate(axis: Axis, labels: list[tuple[float, str, float]], ticks: list[float],
               powers: bool = False, robust: bool = False) -> None:
    """Fit labels; with ``robust`` (OCR'd labels) one misread label may be left out, provided
    at least three agreeing labels remain."""
    _fit(axis, labels, ticks, powers)
    if axis.scale is None and robust and len(labels) >= 4:
        for k in range(len(labels)):
            trial = Axis(axis.orientation)
            _fit(trial, labels[:k] + labels[k + 1:], ticks, powers)
            if trial.scale is not None:
                axis.scale, axis.a, axis.b = trial.scale, trial.a, trial.b
                axis.residual_pt, axis.ticks = trial.residual_pt, trial.ticks
                axis.notes = [f"label {labels[k][1]!r} disagrees with the others; left out"]
                return


def _fit(axis: Axis, labels: list[tuple[float, str, float]], ticks: list[float],
         powers: bool = False) -> None:
    if len(labels) < 2:
        axis.notes.append(f"{len(labels)} numeric tick label(s); cannot calibrate")
        return
    snapped = []
    for pos, raw, val in labels:
        near = min(ticks, key=lambda t: abs(t - pos)) if ticks else None
        if near is not None and abs(near - pos) <= 4.0:
            pos = near
        snapped.append(Tick(pos, raw, val))
    axis.ticks = snapped
    span = max(t.pos for t in snapped) - min(t.pos for t in snapped)
    if span < 5:
        axis.notes.append("tick labels do not span the axis")
        return
    tol = max(1.0, 0.01 * span)
    # labels written as 10^k mean a log axis; with two labels a line fits anything
    order = ("log", "linear") if powers else ("linear", "log")
    for scale in order:
        if scale == "log" and any(t.value <= 0 for t in snapped):
            continue
        ys = [t.value if scale == "linear" else math.log10(t.value) for t in snapped]
        xs = [t.pos for t in snapped]
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx == 0:
            continue
        b = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
        a = my - b * mx
        if b == 0:
            continue
        resid = max(abs((y - a) / b - x) for x, y in zip(xs, ys, strict=True))
        if resid <= tol and (n >= 3 or scale == "linear" or powers):
            axis.scale, axis.a, axis.b, axis.residual_pt = scale, a, b, resid
            return
    axis.notes.append("tick labels fit neither a linear nor a log scale")


def _in_zone(b: BBox, box: BBox, orientation: str) -> bool:
    x0, top, x1, bottom = box
    if orientation == "x":
        return bottom - 1 <= b[1] <= bottom + 30 and x0 - 15 <= (b[0] + b[2]) / 2 <= x1 + 15
    return x0 - 60 <= b[2] <= x0 + 1 and top - 8 <= (b[1] + b[3]) / 2 <= bottom + 8


def _axis(orientation: str, box: BBox, chars: list[Char], segs: list[Seg],
          glyphs: list[tuple[BBox, list[int]]] | None = None, reader: GlyphReader | None = None,
          page: int = 1) -> Axis:
    axis = Axis(orientation)
    if not any(_in_zone(c.bbox, box, orientation) for c in chars if c.text.strip()) and glyphs:
        return _axis_from_glyphs(axis, box, segs, glyphs, reader, page)
    x0, top, x1, bottom = box
    if orientation == "x":
        zone = [c for c in chars if bottom - 1 <= c.bbox[1] <= bottom + 30
                and x0 - 15 <= (c.bbox[0] + c.bbox[2]) / 2 <= x1 + 15]
        toks = [t for t in _tokens(zone) if t.value() is not None]
        if toks:          # the row nearest the axis
            first = min(t.bbox[1] for t in toks)
            toks = [t for t in toks if t.bbox[1] <= first + 4]
        labels = [(t.cx, t.text + (f"^{t.script}" if t.script else ""), t.value()) for t in toks]
    else:
        zone = [c for c in chars if x0 - 60 <= c.bbox[2] <= x0 + 1
                and top - 8 <= (c.bbox[1] + c.bbox[3]) / 2 <= bottom + 8]
        toks = [t for t in _tokens(zone) if t.value() is not None]
        if toks:          # the right-aligned column nearest the axis
            right = max(t.bbox[2] for t in toks)
            toks = [t for t in toks if t.bbox[2] >= right - 6]
        labels = [(t.cy, t.text + (f"^{t.script}" if t.script else ""), t.value())
                  for t in toks]
    clean = [(p, r, v) for p, r, v in labels if v is not None]
    powers = bool(clean) and all("^" in r for _, r, _ in clean)
    _calibrate(axis, clean, _ticks(segs, box, orientation), powers)
    return axis


# ───────────────────────────── text drawn as outlines ─────────────────────────────
# Some tools export figure text as filled glyph outlines, so there are no characters to read.
# Glyph paths are clustered into words; tick labels are then read by OCR (optional dependency)
# and every glyph cluster is kept out of the data series.

GlyphReader = Any        # callable(page: int, bbox: BBox) -> str | None


def _glyph_like(p: VectorPath) -> bool:
    w, h = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
    return p.fill and not p.stroke and not _thin(p) and 1.5 <= h <= 20 and w <= 20 and \
        p.kind != "rect"


def _dot_like(p: VectorPath) -> bool:
    w, h = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
    return p.fill and not p.stroke and 0.3 <= min(w, h) and max(w, h) <= 1.6


def _minus_like(p: VectorPath) -> bool:
    w, h = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
    return p.fill and not p.stroke and h <= 1.5 and 1.5 <= w <= 8


def glyph_clusters(paths: list[VectorPath], region: BBox,
                   exclude: set[int] | None = None) -> list[tuple[BBox, list[int]]]:
    """Clusters of outlined glyphs (words). Short dashes count as glyphs (minus signs) unless
    they are ticks (``exclude``)."""
    exclude = exclude or set()
    idx = [i for i, p in enumerate(paths) if i not in exclude and _inside(p.bbox, region, 3)
           and (_glyph_like(p) or _minus_like(p) or _dot_like(p))]
    idx.sort(key=lambda i: paths[i].bbox[0])
    clusters: list[tuple[list[float], list[int]]] = []
    for i in idx:
        b = paths[i].bbox
        h = max(b[3] - b[1], 1.0)
        for cb, members in clusters:
            ch = max(cb[3] - cb[1], 1.0)
            overlap = min(cb[3], b[3]) - max(cb[1], b[1])
            near = b[0] - cb[2] < 0.5 * max(h, ch) and b[2] > cb[0] - 0.5 * max(h, ch)
            # a minus sign sits at mid-height of the digits: inside their vertical extent
            inside_v = cb[1] - 0.5 <= b[1] and b[3] <= cb[3] + 0.5
            if near and (overlap > 0.4 * min(h, ch) or inside_v):
                cb[0], cb[1] = min(cb[0], b[0]), min(cb[1], b[1])
                cb[2], cb[3] = max(cb[2], b[2]), max(cb[3], b[3])
                members.append(i)
                break
        else:
            clusters.append(([*b], [i]))
    return [((c[0], c[1], c[2], c[3]), m) for c, m in clusters]


def text_paths_of(paths: list[VectorPath], glyphs: list[tuple[BBox, list[int]]]) -> set[int]:
    """Paths that belong to outlined words, including dots and accents just above them."""
    words = [(b, m) for b, m in glyphs if _is_text_cluster(paths, m)]
    out = {i for _, m in words for i in m}
    for b, m in glyphs:
        if len(m) == 1 and m[0] not in out:
            for wb, _ in words:
                h = wb[3] - wb[1]
                if _inside(b, (wb[0], wb[1] - 0.7 * h, wb[2], wb[3] + 0.3 * h), 0.5):
                    out.add(m[0])
                    break
    return out


def _is_text_cluster(paths: list[VectorPath], members: list[int]) -> bool:
    if len(members) < 2:
        return False
    shapes = {(round(paths[i].bbox[2] - paths[i].bbox[0], 1),
               round(paths[i].bbox[3] - paths[i].bbox[1], 1), len(paths[i].pts))
              for i in members}
    return len(shapes) >= 2


def ocr_reader(doc: PdfDocument, dpi: int = 600) -> GlyphReader | None:
    """Tesseract-based reader for outlined tick labels, or None if pytesseract is missing."""
    try:
        import pytesseract
        from PIL import ImageOps
    except ImportError:
        return None
    cache: dict[int, Any] = {}

    def read(page: int, bbox: BBox) -> str | None:
        if page not in cache:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(str(doc.path))
            try:
                cache[page] = pdf[page - 1].render(scale=dpi / 72).to_pil().convert("L")
            finally:
                pdf.close()
        k = dpi / 72
        pad = 1.0
        crop = cache[page].crop((int((bbox[0] - pad) * k), int((bbox[1] - pad) * k),
                                 int((bbox[2] + pad) * k) + 1, int((bbox[3] + pad) * k) + 1))
        crop = ImageOps.expand(crop, border=30, fill=255)
        try:
            text = pytesseract.image_to_string(
                crop, config="--psm 7 -c tessedit_char_whitelist=0123456789.-")
        except Exception:      # noqa: BLE001 - OCR engine missing or failed: no label
            return None
        # OCR adds stray dots at the ends ("-90."); a tick label never ends with one
        text = text.strip().strip(".").rstrip("-").strip(".")
        return text or None

    return read


def _axis_from_glyphs(axis: Axis, box: BBox, segs: list[Seg],
                      glyphs: list[tuple[BBox, list[int]]], reader: GlyphReader | None,
                      page: int) -> Axis:
    o = axis.orientation
    zone = [g for g in glyphs if _in_zone(g[0], box, o)]
    if not zone:
        axis.notes.append("0 numeric tick label(s); cannot calibrate")
        return axis
    if reader is None:
        axis.notes.append("tick labels are drawn as outlines and no OCR engine is installed "
                          "(pip install paper-audit[ocr])")
        return axis
    if o == "x":
        first = min(b[1] for b, _ in zone)
        zone = [g for g in zone if g[0][1] <= first + 4]
    else:
        right = max(b[2] for b, _ in zone)
        zone = [g for g in zone if g[0][2] >= right - 6]
    labels = []
    for b, _ in zone:
        text = reader(page, b)
        if not text:
            continue
        v = _Token(text, "", b).value()
        if v is not None:
            labels.append(((b[0] + b[2]) / 2 if o == "x" else (b[1] + b[3]) / 2, text, v))
    axis.notes.append(f"tick labels read by OCR from outlined glyphs ({len(labels)} of "
                      f"{len(zone)})")
    if len(labels) < 3:
        # two labels always fit a line; one misread sign would invert the axis unnoticed
        axis.notes.append("fewer than 3 OCR labels: not calibrated")
        axis.ticks = [Tick(p, r, v) for p, r, v in labels]
        return axis
    _calibrate(axis, labels, _ticks(segs, box, o), robust=True)
    return axis


# ───────────────────────────── series ─────────────────────────────

def _rect_like(p: VectorPath) -> bool:
    """An axis-aligned rectangle, drawn as a rect or as a closed 4-corner polyline."""
    if p.kind == "rect":
        return True
    if p.bezier or not 4 <= len(p.pts) <= 5:
        return False
    xs = {round(q[0], 1) for q in p.pts}
    ys = {round(q[1], 1) for q in p.pts}
    return len(xs) == 2 and len(ys) == 2


def _is_marker(p: VectorPath) -> bool:
    w, h = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
    if w > MARKER_MAX_PT or h > MARKER_MAX_PT or max(w, h) < 0.5:
        return False
    if p.kind == "line" or len(p.pts) < 3 and not p.bezier:
        return False
    if min(w, h) < 0.25 * max(w, h):
        return False             # slivers (a spike drawn up and back) are not markers
    closed = len(p.pts) >= 3 and math.dist(p.pts[0], p.pts[-1]) < 0.5
    return closed or p.bezier or p.kind == "rect" or (p.fill and len(p.pts) >= 3)


def _marker_centre(p: VectorPath) -> tuple[float, float]:
    if p.bezier or p.kind == "rect" or len(p.pts) < 3:
        return ((p.bbox[0] + p.bbox[2]) / 2, (p.bbox[1] + p.bbox[3]) / 2)
    pts = p.pts[:-1] if math.dist(p.pts[0], p.pts[-1]) < 0.5 else p.pts
    uniq: list[tuple[float, float]] = []
    for q in pts:
        if all(math.dist(q, u) > 0.05 for u in uniq):
            uniq.append(q)
    return (sum(q[0] for q in uniq) / len(uniq), sum(q[1] for q in uniq) / len(uniq))


def _outline_width(p: VectorPath) -> float | None:
    """Mean width of a filled polygon (2·area / perimeter); small for a stroked line that was
    exported as its filled outline."""
    pts = p.pts
    if len(pts) < 8:
        return None
    area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1],
                                                                 strict=True))) / 2
    perim = sum(math.dist(a, b) for a, b in zip(pts, pts[1:] + pts[:1], strict=True))
    return 2 * area / perim if perim else None


def _centerline(p: VectorPath) -> list[tuple[float, float]]:
    """Points along a line exported as its filled outline.

    The outline runs out along one side of the line and back along the other; the two sides
    need not have the same vertices (joins add points on the outer side), so pairing vertices
    across sides is unreliable. One side is used instead: from the start to the vertex farthest
    from it. Each point is then within half the line width of the true line.
    """
    pts = p.pts[:-1] if math.dist(p.pts[0], p.pts[-1]) < 0.3 else list(p.pts)
    far = max(range(len(pts)), key=lambda i: math.dist(pts[0], pts[i]))
    side = pts[:far + 1]
    out: list[tuple[float, float]] = []
    for q in side:
        if not out or math.dist(q, out[-1]) > 0.05:
            out.append(q)
    return out


def _style(p: VectorPath) -> tuple[Any, ...]:
    dash = p.dash[0] if isinstance(p.dash, (list, tuple)) and p.dash else None
    dash_key = tuple(round(float(d), 2) for d in dash) if isinstance(dash, (list, tuple)) else None
    return (p.stroke_color, round(p.linewidth, 2), dash_key or None)


def _legend_zones(paths: list[VectorPath], box: BBox, words: list[Char],
                  skip: set[int]) -> list[BBox]:
    """Legend frames: filled or stroked paths inside the box that contain text."""
    zones = []
    area = (box[2] - box[0]) * (box[3] - box[1])
    for i, p in enumerate(paths):
        if i in skip or not _inside(p.bbox, box, 2):
            continue
        a = (p.bbox[2] - p.bbox[0]) * (p.bbox[3] - p.bbox[1])
        if not 0 < a < 0.6 * area:
            continue
        if p.kind != "rect" and len(p.pts) > 10:
            continue            # a frame is a (rounded) rectangle, not a data outline
        if any(_inside(c.bbox, p.bbox, 0.5) and c.text.strip() and c.text.isalpha()
               for c in words):
            zones.append(p.bbox)
    return zones


def _near_text(b: BBox, words: list[Char]) -> bool:
    """A legend sample: text starts just right of it, at the same height."""
    cy = (b[1] + b[3]) / 2
    for c in words:
        if c.text.strip() and c.bbox[1] - 2 <= cy <= c.bbox[3] + 2 and \
                0 <= c.bbox[0] - b[2] <= 15:
            return True
    return False


def extract_box_curves(paths: list[VectorPath], box: BBox, axes_paths: set[int],
                       chars: list[Char], figure: str, page: int, panel: int,
                       x_axis: Axis, y_axis: Axis) -> tuple[list[Curve], list[str]]:
    notes: list[str] = []
    bw, bh = box[2] - box[0], box[3] - box[1]
    inner_chars = [c for c in chars if _inside(c.bbox, box, 0)]
    legend = _legend_zones(paths, box, inner_chars, axes_paths)
    lines: dict[tuple[Any, ...], list[list[tuple[float, float]]]] = {}
    # marker centres: (bounding-box centre, vertex mean); they differ for asymmetric shapes
    markers: dict[tuple[Any, ...], list[tuple[tuple[float, float], tuple[float, float]]]] = {}
    n_grid = n_legend = n_clipped = n_tiny = n_outline = n_bar_borders = 0
    bars_by_colour: dict[Any, list[BBox]] = {}
    for i, p in enumerate(paths):
        if i in axes_paths:
            continue
        if not _inside(p.bbox, box, 2):
            # a data line drawn past the axes and clipped by the plot area: keep the part inside
            if not (p.stroke and len(p.pts) >= 4 and not _is_marker(p)):
                continue
            inside_pts = [q for q in p.pts if box[0] - 1 <= q[0] <= box[2] + 1
                          and box[1] - 1 <= q[1] <= box[3] + 1]
            if len(inside_pts) < max(3, 0.5 * len(p.pts)):
                continue
            lines.setdefault(_style(p), []).append(inside_pts)
            n_clipped += 1
            continue
        pw, ph = p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]
        if p.fill and not p.stroke and pw > 0.5 * bw and ph > 0.5 * bh and \
                (p.kind == "rect" or len(p.pts) <= 5):
            continue                                      # background
        if any(_inside(p.bbox, z, 0.5) or p.bbox == z for z in legend):
            n_legend += 1
            continue
        if not p.stroke and not p.fill:
            continue
        if p.fill and not p.stroke and not p.bezier and len(p.pts) >= 8 and \
                max(pw, ph) > MARKER_MAX_PT:
            width = _outline_width(p)
            axis_aligned = all(abs(a[0] - b[0]) < 0.3 or abs(a[1] - b[1]) < 0.3
                               for a, b in pairwise(p.pts))
            if width is not None and width < 2.0 and axis_aligned and pw <= 20 and \
                    abs(p.bbox[3] - box[3]) < 2:
                n_bar_borders += 1     # the border of a bar, drawn as a filled frame
                continue
            if width is not None and width < 2.0:
                lines.setdefault((p.fill_color, round(width, 2), "outline"), []).append(
                    _centerline(p))
                n_outline += 1
                continue
        if _thin(p):
            if pw > 0.9 * bw or ph > 0.9 * bh:
                n_grid += 1
            continue
        if _rect_like(p) and pw >= 2 and ph >= 2 and (
                max(pw, ph) > MARKER_MAX_PT or abs(p.bbox[3] - box[3]) < 2):
            # a bar: its value is the edge away from the baseline (top for vertical bars)
            bars_by_colour.setdefault(p.fill_color if p.fill else p.stroke_color,
                                      []).append(p.bbox)
            continue
        if _is_marker(p):
            if max(pw, ph) < 1.5:
                n_tiny += 1          # dots of outlined text, dust; real markers are larger
                continue
            if _near_text(p.bbox, inner_chars):
                n_legend += 1
                continue
            key = ("m", round(pw, 1), round(ph, 1), p.bezier,
                   len(p.pts) if not p.bezier else 0, p.kind)
            box_c = ((p.bbox[0] + p.bbox[2]) / 2, (p.bbox[1] + p.bbox[3]) / 2)
            markers.setdefault(key, []).append((box_c, _marker_centre(p)))
            continue
        if len(p.pts) < 2 or not p.stroke:
            continue
        straight_h = ph < 0.5
        straight_v = pw < 0.5
        if (straight_h and pw > 0.9 * bw) or (straight_v and ph > 0.9 * bh):
            n_grid += 1                                   # grid line or axis extension
            continue
        if len(p.pts) <= 3 and straight_h and pw < 40 and _near_text(p.bbox, inner_chars):
            n_legend += 1
            continue
        if p.kind == "rect":
            continue
        lines.setdefault(_style(p), []).append(list(p.pts))
    if n_grid:
        notes.append(f"{n_grid} grid/axis-extension lines ignored")
    if n_legend:
        notes.append(f"{n_legend} legend paths ignored")
    if n_clipped:
        notes.append(f"{n_clipped} lines extend past the axes; only points inside were kept")
    if n_outline:
        notes.append(f"{n_outline} lines drawn as filled outlines; one edge used "
                     "(± half the line width)")
    if n_bar_borders:
        notes.append(f"{n_bar_borders} bar borders ignored")
    if n_tiny:
        notes.append(f"{n_tiny} closed paths smaller than 1.5 pt ignored")

    curves: list[Curve] = []

    def add(kind: str, style: dict[str, Any], pts: list[tuple[float, float]]) -> None:
        k = len(curves)
        calibrated = x_axis.scale is not None and y_axis.scale is not None
        y_only = not calibrated and y_axis.scale is not None
        points = None
        if calibrated or y_only:
            points = []
            for x, y in pts:
                vx = x_axis.value(x) if calibrated else x      # page x on a categorical axis
                vy = y_axis.value(y)
                assert vx is not None and vy is not None
                points.append((vx, vy))
        mid = pts[len(pts) // 2]
        curves.append(Curve(
            id=f"{figure}:p{panel}:c{k}", figure=figure, page=page, panel=panel, kind=kind,
            style=style, pts_pdf=pts, points=points, x_scale=x_axis.scale, y_scale=y_axis.scale,
            x_res=x_axis.resolution(mid[0]), y_res=y_axis.resolution(mid[1]),
            status="ok" if calibrated else "y_only" if y_only else "uncalibrated",
            notes=([] if calibrated else
                   ["x is a page coordinate (axis not calibrated)", *x_axis.notes] if y_only
                   else [*x_axis.notes, *y_axis.notes])))

    # Error bars: one style drawing ≥3 straight two-point segments in the same direction. Caps
    # are short segments whose midpoint sits on an end of a perpendicular segment.
    def straight(pl: list[tuple[float, float]], vertical: bool) -> bool:
        return len(pl) == 2 and math.dist(pl[0], pl[1]) > 0.5 and (
            abs(pl[0][0] - pl[1][0]) < 0.3 if vertical else abs(pl[0][1] - pl[1][1]) < 0.3)

    def mid(pl: list[tuple[float, float]]) -> tuple[float, float]:
        return ((pl[0][0] + pl[1][0]) / 2, (pl[0][1] + pl[1][1]) / 2)

    all_two = [(pl, v) for pls in lines.values() for pl in pls for v in (True, False)
               if straight(pl, v)]
    ends = {v: [q for pl, vv in all_two if vv == v for q in pl] for v in (True, False)}
    caps = {id(pl) for pl, v in all_two if math.dist(pl[0], pl[1]) <= 10 and any(
        math.dist(mid(pl), e) <= 0.5 for e in ends[not v])}
    n_caps = 0
    for style, polylines in list(lines.items()):
        n_caps += sum(id(pl) in caps for pl in polylines)
        polylines = [pl for pl in polylines if id(pl) not in caps]
        for vertical in (True, False):
            bars = [pl for pl in polylines if straight(pl, vertical)]
            if len(bars) < 3:
                continue
            polylines = [pl for pl in polylines if not any(pl is b for b in bars)]
            add("errorbars", {"stroke": style[0], "linewidth": style[1],
                              "direction": "y" if vertical else "x"}, [mid(b) for b in bars])
            axis = y_axis if vertical else x_axis
            if axis.scale is not None:
                spans = []
                for a, b in bars:
                    va = axis.value(a[1] if vertical else a[0])
                    vb = axis.value(b[1] if vertical else b[0])
                    if va is not None and vb is not None:
                        spans.append((min(va, vb), max(va, vb)))
                curves[-1].bars = spans
        lines[style] = polylines
    if n_caps:
        notes.append(f"{n_caps} error-bar caps ignored")
    for style, polylines in lines.items():
        for pl in _join(polylines):
            if len(pl) >= 2:
                add("line", {"stroke": style[0], "linewidth": style[1], "dash": style[2]}, pl)

    # bar charts: one series per colour; a bar's point is the middle of its far edge
    for colour, rects in bars_by_colour.items():
        distinct: list[BBox] = []
        for r in sorted(rects):
            if all(_iou(r, u) < 0.9 for u in distinct):
                distinct.append(r)
        if len(distinct) < 2:
            continue
        base_bottom = sum(abs(r[3] - box[3]) < 1.5 for r in distinct)
        base_left = sum(abs(r[0] - box[0]) < 1.5 for r in distinct)
        if base_left > base_bottom:        # horizontal bars grow from the left axis
            bar_pts = [(r[2], (r[1] + r[3]) / 2) for r in distinct]
        else:
            bar_pts = [((r[0] + r[2]) / 2, r[1]) for r in distinct]
        add("bars", {"fill": colour}, sorted(bar_pts))

    # Asymmetric markers (triangles): plotting tools disagree on whether the data point is the
    # bounding-box centre (matplotlib) or the vertex mean (some others). Use the convention under
    # which the markers sit on the vertices of a line series; otherwise the box centre, noted.
    line_vertices = [q for pls in lines.values() for pl in pls for q in pl]
    groups: list[tuple[tuple[Any, ...], list[tuple[float, float]]]] = []
    for key, pairs in markers.items():
        box_pts = [b for b, _ in pairs]
        mean_pts = [m for _, m in pairs]
        shift = max(math.dist(b, m) for b, m in pairs)
        if shift <= 0.05:
            groups.append((key, box_pts))
            continue

        def on_lines(pts: list[tuple[float, float]]) -> int:
            return sum(any(math.dist(q, v) <= 0.3 for v in line_vertices) for q in pts)

        hb, hm = on_lines(box_pts), on_lines(mean_pts)
        if hm > hb and hm >= 0.8 * len(pairs):
            groups.append((key, mean_pts))
        else:
            groups.append((key, box_pts))
            if hb < 0.8 * len(pairs):
                notes.append(f"{len(pairs)} asymmetric markers: centre taken as box centre; "
                             f"vertex mean differs by up to {shift:.2f} pt")
    # markers drawn twice (fill + outline) give two groups with the same centres
    merged: list[tuple[tuple[Any, ...], list[tuple[float, float]]]] = []
    for key, pts in groups:
        uniq: list[tuple[float, float]] = []
        for q in pts:
            if all(math.dist(q, u) > 0.3 for u in uniq):
                uniq.append(q)
        for j, (_okey, opts) in enumerate(merged):
            same = sum(any(math.dist(q, o) <= 0.3 for o in opts) for q in uniq)
            if same >= 0.8 * max(len(uniq), len(opts)):
                merged[j] = (merged[j][0], opts)
                break
        else:
            merged.append((key, uniq))
    for key, pts in merged:
        if len(pts) >= 2:
            shape = "round" if key[3] else ("rect" if key[5] == "rect" else f"{key[4]}-pt")
            add("markers", {"shape": shape, "size": [key[1], key[2]]}, sorted(pts))
    return curves, notes


def _join(polylines: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Pieces of one style that belong to one curve.

    First, polylines whose end meets another's start are chained (segmented drawing). Then
    pieces whose x ranges do not overlap are merged in x order: a function drawn in several
    pieces (gaps, clipped spikes). Pieces that overlap in x are different curves.
    """
    chained: list[list[tuple[float, float]]] = []
    for pl in polylines:
        for o in chained:
            if math.dist(o[-1], pl[0]) < 0.3:
                o.extend(pl[1:])
                break
        else:
            chained.append(list(pl))
    if len(chained) < 2:
        return chained
    pieces = sorted(chained, key=lambda pl: min(q[0] for q in pl))
    groups: list[list[list[tuple[float, float]]]] = []
    for pl in pieces:
        lo, hi = min(q[0] for q in pl), max(q[0] for q in pl)
        for g in groups:
            glo = min(q[0] for piece in g for q in piece)
            ghi = max(q[0] for piece in g for q in piece)
            overlap = min(hi, ghi) - max(lo, glo)
            if overlap <= 0.1 * max(0.5, min(hi - lo, ghi - glo)):
                g.append(pl)
                break
        else:
            groups.append([pl])
    out = []
    for g in groups:
        g.sort(key=lambda pl: min(q[0] for q in pl))
        out.append([q for pl in g for q in pl])
    return out


# ───────────────────────────── entry point ─────────────────────────────

def _tick_and_edge_paths(segs: list[Seg], box: BBox, near: float = 1.0) -> set[int]:
    """Paths drawing ticks on any side of the box, or the box edges themselves.

    A tick is a path that is a single short segment touching a box side (a bar's short side
    is part of a four-sided path and does not count). A frame edge is a segment along a side
    that covers at least half of it (a bar standing on the axis does not).
    """
    per_path: dict[int, int] = {}
    for s in segs:
        per_path[s.path] = per_path.get(s.path, 0) + 1
    x0, top, x1, bottom = box
    out = set()
    for s in segs:
        single = per_path[s.path] == 1
        if single and s.length <= TICK_MAX_PT:
            if s.vertical and min(abs(s.y0 - bottom), abs(s.y1 - bottom), abs(s.y0 - top),
                                  abs(s.y1 - top)) <= near:
                out.add(s.path)
                continue
            if s.horizontal and min(abs(s.x0 - x0), abs(s.x1 - x0), abs(s.x0 - x1),
                                    abs(s.x1 - x1)) <= near:
                out.add(s.path)
                continue
        along_h = s.horizontal and s.length >= 0.5 * (x1 - x0) and \
            min(abs(s.y0 - top), abs(s.y0 - bottom)) <= near
        along_v = s.vertical and s.length >= 0.5 * (bottom - top) and \
            min(abs(s.x0 - x0), abs(s.x0 - x1)) <= near
        if along_h or along_v:
            out.add(s.path)
    return out


def extract_figure_curves(doc: PdfDocument, loc: Located) -> FigureCurves:
    if loc.region is None:
        return FigureCurves(loc.id, loc.page, [], [], ["no figure region"])
    fc = curves_in_region(doc, loc.page, loc.region, loc.id)
    if not fc.boxes:
        from .raster_curves import raster_curves

        rc = raster_curves(doc, loc.page, loc.region, loc.id)
        if rc is not None and rc.boxes:
            rc.notes = [*fc.notes, "digitised from the embedded bitmap", *rc.notes]
            return rc
    return fc


def curves_in_region(doc: PdfDocument, page: int, region: BBox, figure: str,
                     reader: GlyphReader | None = None, use_ocr: bool = True) -> FigureCurves:
    paths = doc.paths(page)
    chars = doc.chars(page)
    found = find_boxes(paths, region)
    segs = _segments(paths)
    axis_paths = set()
    for box, _, used in found:
        axis_paths |= used | _tick_and_edge_paths(segs, box)
    glyphs = glyph_clusters(paths, region, axis_paths) if found else []
    if reader is None and use_ocr and glyphs:
        reader = ocr_reader(doc)
    text_paths = text_paths_of(paths, glyphs)
    # outlined words act as text for legend detection
    pseudo = [Char(text="w", page=page, bbox=b, size=b[3] - b[1]) for b, m in glyphs
              if any(i in text_paths for i in m)]
    series_chars = chars + pseudo
    if not found:
        return FigureCurves(figure, page, [], [],
                            ["no vector axes found (raster figure or unframed plot)"])
    boxes: list[PlotBox] = []
    curves: list[Curve] = []
    notes: list[str] = []
    for k, (box, basis, used) in enumerate(found):
        xa = _axis("x", box, chars, segs, glyphs, reader, page)
        ya = _axis("y", box, chars, segs, glyphs, reader, page)
        label_paths = {i for b, m in glyphs if _in_zone(b, box, "x") or _in_zone(b, box, "y")
                       for i in m}
        tick_paths = edge_paths = _tick_and_edge_paths(segs, box)
        boxes.append(PlotBox(box, xa, ya, basis))
        cs, n = extract_box_curves(paths, box, used | tick_paths | edge_paths | text_paths
                                   | label_paths, series_chars, figure, page, k, xa, ya)
        curves.extend(cs)
        notes.extend(f"panel {k}: {x}" for x in n)
    return FigureCurves(figure, page, boxes, curves, notes)


def extract_curves(doc: PdfDocument, located: list[Located]) -> list[FigureCurves]:
    return [extract_figure_curves(doc, loc) for loc in located
            if loc.kind in ("figure", "scheme")]
