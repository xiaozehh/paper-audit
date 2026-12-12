"""PDF loading and deterministic page rendering (task EXT-01).

Conventions used everywhere in paper-audit:

* **Page numbers are 1-based.**
* **Coordinates are PDF points with the origin at the top-left of the page**:
  ``bbox = (x0, top, x1, bottom)``. Convert to pixels of a rendering with :func:`bbox_to_pixels`.
* **Render file names are deterministic**: ``p{page:04d}@{dpi}dpi.png``. Zero-padding is fixed,
  so lexical order equals page order regardless of page count (inconsistent padding once caused
  the wrong page to be read during a manual audit).

Backends: pdfplumber / pdfminer.six (MIT) for text and geometry, pypdfium2 (Apache-2.0/BSD-3) for
rendering. Both are optional dependencies (``pip install paper-audit[pdf]``).
"""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

BBox = tuple[float, float, float, float]

WORD_GAP_RATIO = 0.15     # gap between characters, as a fraction of font size, that splits words

# Control characters that legitimately appear in extracted text.
_ALLOWED_CONTROL = {"\n", "\t", "\r"}


def _require_backends() -> tuple[Any, Any]:
    try:
        import pdfplumber
        import pypdfium2
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise ImportError(
            "PDF support needs the 'pdf' extra: pip install 'paper-audit[pdf]'"
        ) from exc
    return pdfplumber, pypdfium2


def sha256_file(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def _on_page(bbox: BBox, width: float, height: float, tol: float = 1.0) -> bool:
    x0, top, x1, bottom = bbox
    return x1 > -tol and x0 < width + tol and bottom > -tol and top < height + tol


def render_name(page: int, dpi: int) -> str:
    if page < 1:
        raise ValueError("pages are 1-based")
    return f"p{page:04d}@{dpi}dpi.png"


def bbox_to_pixels(bbox: BBox, dpi: int) -> tuple[int, int, int, int]:
    """Convert a point-space bbox to pixel coordinates in a rendering at ``dpi``."""
    s = dpi / 72.0
    x0, top, x1, bottom = bbox
    return (round(x0 * s), round(top * s), round(x1 * s), round(bottom * s))


@dataclass(frozen=True)
class Word:
    text: str
    page: int
    bbox: BBox
    font: str | None = None
    size: float | None = None
    upright: bool = True


@dataclass(frozen=True)
class Char:
    text: str
    page: int
    bbox: BBox
    font: str | None = None
    size: float = 0.0
    upright: bool = True


@dataclass(frozen=True)
class ImageObject:
    page: int
    bbox: BBox
    src_width: int | None
    src_height: int | None
    stream_sha256: str | None
    name: str | None = None


@dataclass(frozen=True)
class Graphic:
    """A vector or raster drawing object: kind is 'line', 'rect', 'curve' or 'image'."""

    kind: str
    page: int
    bbox: BBox


def _color(c: Any) -> Any:
    """Hashable colour: tuples of rounded floats, a rounded gray level, or None."""
    if c is None:
        return None
    if isinstance(c, (list, tuple)):
        try:
            return tuple(round(float(v), 3) for v in c)
        except (TypeError, ValueError):
            return str(c)
    try:
        return round(float(c), 3)
    except (TypeError, ValueError):
        return str(c)


@dataclass
class VectorPath:
    """One painted vector path (line, rect or curve) with its geometry and style.

    ``pts`` are path vertices in page points, origin top-left. ``bezier`` is True if the path has
    curve segments (circles, smooth markers); then ``pts`` holds only the segment end points.
    Colours are as reported by pdfminer: a gray level, an RGB/CMYK tuple, or None.
    """

    kind: str
    page: int
    bbox: BBox
    pts: list[tuple[float, float]]
    stroke: bool
    fill: bool
    stroke_color: Any
    fill_color: Any
    linewidth: float
    dash: Any = None
    bezier: bool = False


@dataclass
class TextQuality:
    """Signals that the text layer may be unreliable (see design.md §4 M2 gates)."""

    page: int
    n_chars: int
    n_control: int = 0
    n_private_use: int = 0
    n_replacement: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def suspicious(self) -> bool:
        return bool(self.notes)


def assess_text(text: str, page: int) -> TextQuality:
    q = TextQuality(page=page, n_chars=len(text))
    for ch in text:
        cat = unicodedata.category(ch)
        if cat == "Cc" and ch not in _ALLOWED_CONTROL:
            q.n_control += 1
        elif cat == "Co":
            q.n_private_use += 1
        elif ch == "�":
            q.n_replacement += 1
    if q.n_control:
        q.notes.append(f"{q.n_control} control characters (symbols may be mis-encoded)")
    if q.n_private_use:
        q.notes.append(f"{q.n_private_use} private-use code points (custom font encoding)")
    if q.n_replacement:
        q.notes.append(f"{q.n_replacement} replacement characters (undecodable glyphs)")
    if q.n_chars == 0:
        q.notes.append("no text layer (scanned page or text converted to outlines)")
    return q


class PdfDocument:
    """Read-only access to one PDF. Use as a context manager."""

    def __init__(self, path: str | Path):
        pdfplumber, _ = _require_backends()
        self.path = Path(path)
        self.sha256 = sha256_file(self.path)
        self._pdf = pdfplumber.open(str(self.path))
        self.n_pages: int = len(self._pdf.pages)
        # words lying entirely outside the visible page (hidden text), per page; filled by words()
        self.offpage_words: dict[int, int] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._pdf.close()

    def _page(self, page: int) -> Any:
        if not 1 <= page <= self.n_pages:
            raise IndexError(f"page {page} out of range 1..{self.n_pages}")
        return self._pdf.pages[page - 1]

    @property
    def metadata(self) -> dict[str, Any]:
        return dict(self._pdf.metadata or {})

    def page_size(self, page: int) -> tuple[float, float]:
        p = self._page(page)
        return (float(p.width), float(p.height))

    def words(self, page: int, dedupe: bool = False) -> list[Word]:
        """Words with bounding boxes in reading order as stored in the PDF (no column repair).

        ``dedupe=True`` drops glyphs drawn twice at the same position before words are built;
        otherwise a duplicate text layer yields words like ``vvaalluuee``.
        """
        p = self._page(page)
        if dedupe:
            p = p.dedupe_chars(tolerance=1)
        # Word gaps relative to font size: tightly set PDFs without space characters would
        # otherwise merge whole lines into one "word" with the default 3 pt tolerance.
        raw = p.extract_words(extra_attrs=["fontname", "size"], keep_blank_chars=False,
                              use_text_flow=False, x_tolerance_ratio=WORD_GAP_RATIO)
        words = [
            Word(text=w["text"], page=page,
                 bbox=(float(w["x0"]), float(w["top"]), float(w["x1"]), float(w["bottom"])),
                 font=w.get("fontname"), size=float(w["size"]) if "size" in w else None,
                 upright=bool(w.get("upright", True)))
            for w in raw
        ]
        visible = [w for w in words if _on_page(w.bbox, float(p.width), float(p.height))]
        self.offpage_words[page] = len(words) - len(visible)
        return visible

    def chars(self, page: int) -> list[Char]:
        p = self._page(page)
        return [
            Char(text=c["text"], page=page,
                 bbox=(float(c["x0"]), float(c["top"]), float(c["x1"]), float(c["bottom"])),
                 font=c.get("fontname"), size=float(c.get("size", 0.0)),
                 upright=bool(c.get("upright", True)))
            for c in p.chars
        ]

    def image_objects(self, page: int) -> list[ImageObject]:
        """Image placements on a page; ``stream_sha256`` hashes the raw (encoded) stream bytes."""
        from pdfminer.psexceptions import PSException

        p = self._page(page)
        out = []
        for im in p.images:
            stream = im.get("stream")
            try:
                raw = stream.get_rawdata() if stream is not None else None
            except (PSException, ValueError, TypeError, OSError):
                raw = None  # a malformed stream must not abort extraction
            src = im.get("srcsize") or (None, None)
            out.append(ImageObject(
                page=page,
                bbox=(float(im["x0"]), float(im["top"]), float(im["x1"]), float(im["bottom"])),
                src_width=int(src[0]) if src[0] is not None else None,
                src_height=int(src[1]) if src[1] is not None else None,
                stream_sha256=hashlib.sha256(raw).hexdigest() if raw else None,
                name=im.get("name"),
            ))
        return out

    def graphics(self, page: int) -> list[Graphic]:
        p = self._page(page)
        out = []
        for kind, objs in (("line", p.lines), ("rect", p.rects), ("curve", p.curves),
                           ("image", p.images)):
            for o in objs:
                out.append(Graphic(kind=kind, page=page, bbox=(
                    float(o["x0"]), float(o["top"]), float(o["x1"]), float(o["bottom"]))))
        return out

    def paths(self, page: int) -> list[VectorPath]:
        """Every vector path on the page with points and style (images excluded)."""
        p = self._page(page)
        out = []
        for kind, objs in (("line", p.lines), ("rect", p.rects), ("curve", p.curves)):
            for o in objs:
                pts = [(float(x), float(y)) for x, y in (o.get("pts") or [])]
                path = o.get("path") or []
                out.append(VectorPath(
                    kind=kind, page=page,
                    bbox=(float(o["x0"]), float(o["top"]), float(o["x1"]), float(o["bottom"])),
                    pts=pts, stroke=bool(o.get("stroke")), fill=bool(o.get("fill")),
                    stroke_color=_color(o.get("stroking_color")),
                    fill_color=_color(o.get("non_stroking_color")),
                    linewidth=float(o.get("linewidth") or 0.0), dash=o.get("dash"),
                    bezier=any(seg and seg[0] == "c" for seg in path)))
        return out

    def text(self, page: int) -> str:
        return self._page(page).extract_text() or ""

    def text_quality(self, page: int) -> TextQuality:
        return assess_text(self.text(page), page)

    def image_array(self, page: int, image: ImageObject) -> Any:
        """Decoded RGB pixels (numpy uint8, H×W×3) of one image placement, at its native
        resolution; ``None`` if no matching image object can be decoded."""
        import numpy as np

        _, pdfium = _require_backends()
        doc = pdfium.PdfDocument(str(self.path))
        try:
            # images inside form XObjects report local bounds, so match by pixel size
            best = None
            for obj in doc[page - 1].get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE],
                                                 max_depth=3):
                try:
                    size = tuple(obj.get_px_size())
                except Exception:       # noqa: BLE001, S112 - undecodable object
                    continue
                if size == (image.src_width, image.src_height):
                    best = obj
                    break
            if best is None:
                return None
            try:
                pil = best.get_bitmap(render=False).to_pil().convert("RGB")
            except Exception:       # noqa: BLE001 - undecodable filter: skip the image
                return None
            return np.array(pil, dtype=np.uint8, copy=True)   # own the pixels before close
        finally:
            doc.close()

    def render(self, page: int, dpi: int, out_dir: str | Path) -> Path:
        """Render one page to ``out_dir/p{page:04d}@{dpi}dpi.png`` and return the path."""
        _, pdfium = _require_backends()
        self._page(page)  # range check
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        target = out / render_name(page, dpi)
        doc = pdfium.PdfDocument(str(self.path))
        try:
            bitmap = doc[page - 1].render(scale=dpi / 72.0)
            bitmap.to_pil().save(target)
        finally:
            doc.close()
        return target
