"""Figure, table and equation locator (task EXT-06).

Finds captions, estimates the page region of the object each caption belongs to, detects panel
letters and equation numbers, and indexes in-text mentions ("as shown in Fig. 3b").

A line is a **caption** only if it starts with a label *and* the label is set off as a caption:
followed by punctuation (``Fig. 3.``, ``Table 2:``, ``Figure 1 |``), set in a bold font, or in
upper case (``TABLE II``). "Fig. 4 shows …" at the start of a sentence is a mention, not a caption.

Region estimation is geometric and records its basis so that a reviewer can judge it:

* figures — graphics (lines, rectangles, curves, images) and short text lines between the caption
  and the nearest prose line, searched above the caption first, then below;
* tables — non-prose lines and horizontal rules between the caption and the next prose line,
  searched below the caption first, then above.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise

from .layout import DocumentLayout, Line, PageLayout
from .pdf import BBox, Graphic, PdfDocument

_LABEL = re.compile(
    r"""^(?P<word>
        (?:Supplementary|Extended\s+Data)\s+(?:Figure|Fig\.?|Table)
      | Figure | Fig\.? | FIGURE | FIG\.?
      | Table | TABLE | Tab\.?
      | Scheme | SCHEME
      | 图 | 表
    )\s*(?P<num>S?\d+[A-Za-z]?|[IVXLC]+)(?P<after>\s*[.:|—–-]|\s|$)""",
    re.VERBOSE,
)
_MENTION = re.compile(
    r"(?P<word>Figs?\.|Figures?|Tables?|Tab\.|Eqs?\.|Equations?|图|表)\s*"
    r"\(?(?P<num>S?\d+[A-Za-z]?)\)?(?:\s*\((?P<panel>[a-h])\))?"
)
_CONTINUED = re.compile(r"^\s*[.:]?\s*\(?\s*(?:continued|cont\.?|contd\.?)\s*\)?", re.IGNORECASE)
_PANEL = re.compile(r"^\(?([a-hA-H])\)$|^\(([a-hA-H])\)?$")
_EQNUM = re.compile(r"^\((\d{1,3}[a-z]?)\)$")
_ROMAN = re.compile(r"^[IVXLC]+$")

MAX_CAPTION_LINES = 15
PROSE_MIN_WORDS = 6
PROSE_MIN_WIDTH = 0.55       # of the column width


@dataclass
class Located:
    kind: str                        # figure | table | scheme | equation
    label: str                       # "3", "S2", "II", "12"
    page: int
    caption: str
    caption_bbox: BBox
    column: int | None
    supplementary: bool = False
    region: BBox | None = None
    region_basis: str = "none"       # graphics | rules | text | line | none
    confidence: str = "high"         # high | medium
    panels: list[tuple[str, BBox]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    continued: bool = False          # "Table 4 (continued)"
    extra_font: str | None = None    # font of the label word

    @property
    def id(self) -> str:
        prefix = {"figure": "Fig.", "table": "Table", "scheme": "Scheme", "equation": "Eq."}
        return f"{prefix[self.kind]} {self.label}"


@dataclass(frozen=True)
class Mention:
    kind: str
    label: str
    panel: str | None
    page: int
    text: str


def _kind(word: str) -> str:
    w = word.lower()
    if "table" in w or w.startswith("tab") or w == "表":
        return "table"
    if "scheme" in w:
        return "scheme"
    return "figure"


def caption_label(line: Line, body_size: float) -> tuple[str, str, str] | None:
    """Return (kind, label, confidence) if ``line`` starts a caption, else None."""
    m = _LABEL.match(line.text.strip())
    if not m:
        return None
    after = m.group("after").strip()
    first = line.words[0]
    bold = bool(first.font and "bold" in first.font.lower())
    upper = m.group("word").isupper() and len(m.group("word")) > 1
    smaller = first.size is not None and first.size < body_size - 0.4
    if after in {".", ":", "|", "—", "–", "-"} or bold or upper or is_continued(line):
        confidence = "high"
    elif smaller and not _starts_sentence(line, m.end()):
        confidence = "medium"
    elif _title_case_heading(line, m.end()):
        # "Table S3 Thermal Properties of …" — no punctuation, body font (common in SI
        # documents exported from word processors): a short line whose next word is capitalised
        confidence = "medium"
    else:
        return None
    num = m.group("num")
    if _ROMAN.match(num) and not upper and after not in {".", ":", "|"}:
        return None
    return _kind(m.group("word")), num, confidence


def _title_case_heading(line: Line, pos: int) -> bool:
    rest = line.text.strip()[pos:].strip()
    return bool(rest) and rest[0].isupper() and len(line.words) <= 15 and not rest.endswith(".")


def is_continued(line: Line) -> bool:
    m = _LABEL.match(line.text.strip())
    if m is None:
        return False
    return bool(_CONTINUED.match(line.text.strip()[m.end("num"):]))


def _starts_sentence(line: Line, pos: int) -> bool:
    """'Fig. 4 shows …' — a lower-case word right after the label reads as running text."""
    rest = line.text.strip()[pos:].lstrip()
    return bool(rest) and rest[0].islower()


def is_prose(line: Line, column_width: float, body_size: float) -> bool:
    words = line.words
    if len(words) < PROSE_MIN_WORDS:
        return False
    x0, _, x1, _ = line.bbox
    if x1 - x0 < PROSE_MIN_WIDTH * column_width:
        return False
    # tabular spacing: a header row of words ("Alpha   Beta   Ours") is not prose
    gaps = [b.bbox[0] - a.bbox[2] for a, b in pairwise(words)]
    if gaps and max(gaps) > 2.5 * body_size:
        return False
    text = line.text
    letters = sum(ch.isalpha() for ch in text)
    numeric = sum(bool(re.search(r"\d", w.text)) for w in words)
    sizes = [w.size for w in words if w.size]
    size_ok = not sizes or abs(sum(sizes) / len(sizes) - body_size) <= 0.6
    return letters >= 0.6 * len(text.replace(" ", "")) and numeric < 0.3 * len(words) and size_ok


def _column_range(page: PageLayout, column: int | None) -> tuple[float, float]:
    xs0 = [ln.bbox[0] for ln in page.lines] or [0.0]
    xs1 = [ln.bbox[2] for ln in page.lines] or [page.width]
    lo, hi = min(xs0), max(xs1)
    if page.gutter is None or column is None:
        return lo, hi
    return (lo, page.gutter[0]) if column == 0 else (page.gutter[1], hi)


def _union(boxes: list[BBox]) -> BBox | None:
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _in_range(b: BBox, x_lo: float, x_hi: float, tol: float = 2.0) -> bool:
    cx = (b[0] + b[2]) / 2
    return x_lo - tol <= cx <= x_hi + tol


def _same_column(line: Line, column: int | None) -> bool:
    return column is None or line.column in (None, column)


def body_font_size(layout: DocumentLayout) -> float:
    sizes = Counter(round(w.size * 2) / 2 for p in layout.pages for ln in p.lines
                    for w in ln.words if w.size)
    return sizes.most_common(1)[0][0] if sizes else 10.0


def _caption_block(lines: list[Line], start: int, body_size: float) -> list[Line]:
    """The caption's first line plus continuation lines directly below it.

    Continuations are found by geometry, not reading order: on two-column pages a caption line
    that spans both columns is read after the other column, not right after the label line.
    """
    first = lines[start]
    block = [first]
    height = max(first.bbox[3] - first.bbox[1], 6.0)
    max_gap = 0.8 * height
    size0 = first.words[0].size or 0.0
    candidates = sorted((ln for k, ln in enumerate(lines) if k != start
                         and ln.column in (first.column, None)
                         and ln.bbox[0] < first.bbox[2] + 200 and ln.bbox[2] > first.bbox[0]),
                        key=lambda ln: ln.bbox[1])
    for ln in candidates:
        if len(block) >= MAX_CAPTION_LINES:
            break
        gap = ln.bbox[1] - block[-1].bbox[3]
        if gap < -1:
            continue                      # above or overlapping the current block
        if gap > max_gap:
            break
        if caption_label(ln, body_size) or _looks_tabular(ln):
            break
        if abs((ln.words[0].size or 0.0) - size0) > 0.6:
            break
        block.append(ln)
    return block


def _looks_tabular(line: Line) -> bool:
    """Table rows have wide gaps between cells or are mostly numbers; caption text has neither."""
    ws = line.words
    gaps = [b.bbox[0] - a.bbox[2] for a, b in pairwise(ws)]
    size = ws[0].size or 10.0
    numeric = sum(bool(re.search(r"\d", w.text)) for w in ws)
    return any(g > 1.2 * size for g in gaps) or numeric >= max(1, 0.5 * len(ws))


def _region(page: PageLayout, graphics: list[Graphic], kind: str, column: int | None,
            cap_top: float, cap_bottom: float, caption_lines: set[int],
            body_size: float) -> tuple[BBox | None, str]:
    x_lo, x_hi = _column_range(page, column)
    width = x_hi - x_lo
    def overlaps_column(ln: Line) -> bool:
        # full-width lines (tables spanning both columns) count if they overlap this column
        if ln.column is None and kind == "table":
            return ln.bbox[0] < x_hi and ln.bbox[2] > x_lo
        return _in_range(ln.bbox, x_lo, x_hi)

    others = [ln for ln in page.lines if id(ln) not in caption_lines and _same_column(ln, column)
              and overlaps_column(ln)]

    def span(direction: str) -> tuple[float, float]:
        if direction == "up":
            prose = [ln.bbox[3] for ln in others
                     if ln.bbox[3] <= cap_top and (is_prose(ln, width, body_size)
                                                   or caption_label(ln, body_size))]
            return (max(prose, default=0.0), cap_top)
        below = sorted((ln for ln in others if ln.bbox[1] >= cap_bottom),
                       key=lambda ln: ln.bbox[1])

        def header_of_numbers(i: int) -> bool:
            # a word row right above numeric rows is a table header, however prose-like
            nxt = below[i + 1] if i + 1 < len(below) else None
            if nxt is None or nxt.bbox[1] - below[i].bbox[3] > 2.5 * body_size:
                return False
            nums = sum(bool(re.search(r"\d", w.text)) for w in nxt.words)
            return len(nxt.words) >= 3 and nums >= 0.6 * len(nxt.words)

        prose = [ln.bbox[1] for i, ln in enumerate(below)
                 if (is_prose(ln, width, body_size) and not header_of_numbers(i))
                 or caption_label(ln, body_size)]
        return (cap_bottom, min(prose, default=page.height))

    def collect(lo: float, hi: float) -> tuple[list[BBox], list[BBox], list[BBox]]:
        g = [x.bbox for x in graphics if lo - 1 <= x.bbox[1] and x.bbox[3] <= hi + 1
             and _in_range(x.bbox, x_lo, x_hi)]
        rules = [x.bbox for x in graphics if x.kind != "image"
                 and lo - 1 <= x.bbox[1] and x.bbox[3] <= hi + 1
                 and (x.bbox[2] - x.bbox[0]) > 0.15 * width and (x.bbox[3] - x.bbox[1]) < 2.0]
        t = [ln.bbox for ln in others if lo - 1 <= ln.bbox[1] and ln.bbox[3] <= hi + 1
             and not is_prose(ln, width, body_size)]
        return g, rules, t

    order = ("up", "down") if kind in ("figure", "scheme") else ("down", "up")
    for direction in order:
        lo, hi = span(direction)
        g, rules, t = collect(lo, hi)
        if kind in ("figure", "scheme") and g:
            return _union(g + t), "graphics"
        if kind == "table" and t:
            region = _union(t + rules)
            if region is not None:
                region = _extend_across_gutter(page, region, column, body_size)
            return region, "rules" if rules else "text"
    return None, "none"


def _extend_across_gutter(page: PageLayout, region: BBox, column: int | None,
                          body_size: float) -> BBox:
    """A table anchored in one column whose rows continue at the same heights in the other
    column is a full-width table whose cells happen to leave the gutter empty."""
    if page.gutter is None or column is None:
        return region
    x0, top, x1, bottom = region
    mine = [ln for ln in page.lines if ln.column == column and top - 1 <= ln.bbox[1]
            and ln.bbox[3] <= bottom + 1]
    other = [ln for ln in page.lines if ln.column == 1 - column and top - 2 <= ln.bbox[1]
             and ln.bbox[3] <= bottom + 2]
    if not mine or not other:
        return region
    partners = [o for o in other if any(abs(o.bbox[1] - m.bbox[1]) <= 1.5 for m in mine)]
    col_width = abs(page.gutter[0] - x0) if column == 0 else abs(x1 - page.gutter[1])
    prose = [o for o in partners if is_prose(o, col_width, body_size)]
    if len(partners) >= 0.6 * len(mine) and len(prose) <= 0.2 * len(partners):
        return _union([region, *[o.bbox for o in partners]]) or region
    return region


def _panels(page: PageLayout, region: BBox) -> list[tuple[str, BBox]]:
    found = []
    for ln in page.lines:
        for w in ln.words:
            m = _PANEL.match(w.text)
            x0, top, x1, bottom = w.bbox
            if m and region[0] - 1 <= x0 and x1 <= region[2] + 1 and region[1] - 1 <= top \
                    and bottom <= region[3] + 1:
                found.append(((m.group(1) or m.group(2)).lower(), w.bbox))
    found.sort(key=lambda p: (round(p[1][1] / 20), p[1][0]))
    unique: dict[str, BBox] = {}
    for letter, box in found:
        unique.setdefault(letter, box)
    return list(unique.items())


def _equations(page: PageLayout) -> list[Located]:
    out = []
    for ln in page.lines:
        last = ln.words[-1]
        m = _EQNUM.match(last.text)
        if not m or len(ln.words) < 2:
            continue
        _, col_hi = _column_range(page, ln.column)
        if col_hi - last.bbox[2] > 25:
            continue
        gap = last.bbox[0] - ln.words[-2].bbox[2]
        if gap < 15:          # "(12)" glued to text is a citation-like bracket, not an eq. number
            continue
        out.append(Located(kind="equation", label=m.group(1), page=page.page, caption=ln.text,
                           caption_bbox=ln.bbox, column=ln.column, region=ln.bbox,
                           region_basis="line"))
    return out


def locate(doc: PdfDocument, layout: DocumentLayout) -> list[Located]:
    body_size = body_font_size(layout)
    fonts = Counter(w.font for p in layout.pages for ln in p.lines for w in ln.words if w.font)
    body_fonts = {f for f, _ in fonts.most_common(2)}
    found: list[Located] = []
    for page in layout.pages:
        graphics = doc.graphics(page.page)
        lines = page.lines
        for i, ln in enumerate(lines):
            lab = caption_label(ln, body_size)
            if not lab:
                continue
            kind, label, confidence = lab
            block = _caption_block(lines, i, body_size)
            box = _union([b.bbox for b in block]) or ln.bbox
            region, basis = _region(page, graphics, kind, ln.column, box[1], box[3],
                                    {id(b) for b in block}, body_size)
            item = Located(kind=kind, label=label, page=page.page, extra_font=ln.words[0].font,
                           caption=" ".join(b.text for b in block), caption_bbox=box,
                           column=ln.column, supplementary=label.startswith("S"),
                           region=region, region_basis=basis, confidence=confidence,
                           continued=is_continued(ln))
            if region is None:
                item.notes.append("object region not found near the caption")
            elif kind in ("figure", "scheme"):
                item.panels = _panels(page, region)
            found.append(item)
        found += _equations(page)

    return _resolve_duplicates(found, body_fonts)


def _caption_score(x: Located, body_fonts: set[str]) -> int:
    score = 0
    if x.confidence == "high":
        score += 1
    if x.region is not None:
        score += 2 if x.region_basis in ("graphics", "rules") else 1
    font = x.extra_font
    if font and "bold" in font.lower():
        score += 2
    if font and font not in body_fonts:
        score += 1
    return score


def _resolve_duplicates(found: list[Located], body_fonts: set[str]) -> list[Located]:
    """Keep one caption per label. A sentence starting "Table 1. The ..." in running text looks
    like a caption; the candidate that is set like a caption (bold or caption font, with an
    object region) wins, the others are dropped with a note on the winner."""
    groups: dict[tuple[str, str], list[Located]] = {}
    for x in found:
        if x.kind != "equation" and not x.continued:
            groups.setdefault((x.kind, x.label), []).append(x)
    drop: set[int] = set()
    for items in groups.values():
        if len(items) < 2:
            continue
        ranked = sorted(items, key=lambda x: -_caption_score(x, body_fonts))
        best = ranked[0]
        if _caption_score(best, body_fonts) == _caption_score(ranked[1], body_fonts):
            for x in items:
                x.notes.append(f"{x.id} has {len(items)} equally plausible caption candidates")
            continue
        for x in ranked[1:]:
            drop.add(id(x))
            best.notes.append(f"another '{x.id}' line on page {x.page} treated as running text")
    return [x for x in found if id(x) not in drop]


def mentions(layout: DocumentLayout) -> list[Mention]:
    """In-text references to figures, tables and equations (captions excluded)."""
    body_size = body_font_size(layout)
    out = []
    for page in layout.pages:
        for ln in page.lines:
            cap = caption_label(ln, body_size)
            text = ln.text
            for m in _MENTION.finditer(text):
                if cap and m.start() == 0:
                    continue
                out.append(Mention(kind=_kind(m.group("word")) if not m.group("word").lower()
                                   .startswith("eq") else "equation",
                                   label=m.group("num"), panel=m.group("panel"),
                                   page=page.page, text=text))
    return out
