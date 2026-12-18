"""On-demand second-path verification (EXT-09).

Given an anchor (page + bbox in PDF points) and the value the first path read (the PDF text
layer), render that region at high resolution and read it with OCR — an independent path that
does not use the text layer. Returns agree / disagree / unreadable. Used by ``paperaudit
verify`` before a finding is reported, and available to the review step.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .pdf import PdfDocument


@dataclass
class Verification:
    raw: str
    ocr: str
    verdict: str           # agree | disagree | unreadable | not_run


def _norm(s: str) -> str:
    s = s.replace("−", "-").replace("–", "-").replace(",", "").replace(" ", "")
    return re.sub(r"[^0-9.\-eE+%]", "", s)


def verify_region(pdf: str | Path, page: int, bbox: tuple[float, float, float, float],
                  raw: str, dpi: int = 600) -> Verification:
    try:
        import cv2
        import pytesseract
    except ImportError:
        return Verification(raw, "", "not_run")
    with PdfDocument(pdf) as doc:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            png = doc.render(page, dpi, td)
            img = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE)
    if img is None:
        return Verification(raw, "", "unreadable")
    s = dpi / 72.0
    pad = 2.0
    x0, y0, x1, y1 = (int((bbox[0] - pad) * s), int((bbox[1] - pad) * s),
                      int((bbox[2] + pad) * s), int((bbox[3] + pad) * s))
    crop = img[max(0, y0):y1, max(0, x0):x1]
    if crop.size == 0:
        return Verification(raw, "", "unreadable")
    crop = cv2.copyMakeBorder(crop, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    text, conf = "", -1.0
    for psm in (7, 8, 13):
        d = pytesseract.image_to_data(
            crop, config=f"--psm {psm} -c tessedit_char_whitelist=0123456789.-−+eE%,",
            output_type=pytesseract.Output.DICT)
        words = [(w, float(c)) for w, c in zip(d["text"], d["conf"], strict=False) if w.strip()]
        if words:
            text = "".join(w for w, _ in words)
            conf = min(c for _, c in words)
            break
    got, want = _norm(text).rstrip("."), _norm(raw).rstrip(".")
    if not got:
        return Verification(raw, text, "unreadable")
    if got == want:
        return Verification(raw, text, "agree")
    # OCR of tiny glyphs misreads E/8, 3/9: disagreement counts only when OCR is confident
    return Verification(raw, text, "disagree" if conf >= 80 else "unreadable")


