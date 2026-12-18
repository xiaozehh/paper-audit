"""Table second path (EXT-04): a vision model or agent reads each extracted table from its
rendered image; cells where the two readings disagree become ``extraction_uncertain``, so no
finding can rest on them at more than minor severity. Optional Docling adapter (MIT) when
installed. The vision answer never adds values: it can only cast doubt on extracted cells."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..llm.tasks import Resolver, Task


class VisionCell(BaseModel):
    row: str = Field(description="row label exactly as printed in the first column")
    col: str = Field(description="column header exactly as printed")
    text: str = Field(description="the cell's printed text, exactly as seen")


class VisionTable(BaseModel):
    cells: list[VisionCell] = Field(default_factory=list)


def _norm(s: str) -> str:
    s = s.replace("−", "-").replace("–", "-").replace("×", "x").replace(" ", "")
    return re.sub(r"[^0-9A-Za-z.\-+%x]", "", s).lower()


def _crop(doc: Any, table: Any, out_dir: Path, dpi: int = 200) -> str | None:
    boxes = [c.bbox for r in table.rows for c in r.cells if c.bbox]
    if not boxes or not table.pages:
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    page = table.pages[0]
    png = doc.render(page, dpi, out_dir)
    s = dpi / 72.0
    x0 = min(b[0] for b in boxes) - 40
    y0 = min(b[1] for b in boxes) - 40
    x1 = max(b[2] for b in boxes) + 10
    y1 = max(b[3] for b in boxes) + 10
    out = out_dir / f"table_{re.sub(r'[^A-Za-z0-9]+', '_', str(table.id))}.png"
    with Image.open(png) as im:
        im.crop((int(max(0, x0) * s), int(max(0, y0) * s), int(x1 * s), int(y1 * s))).save(out)
    return str(out)


def vision_task(table: Any, image: str) -> Task:
    return Task(
        kind="table_vision", answer_model=VisionTable, images=[image],
        context=f"{table.id}: {table.caption or ''}"[:500], meta={"table": str(table.id)},
        instructions=("The image shows one table from a paper. Read every numeric cell "
                      "exactly as printed (keep signs, exponents, decimal places). Give the "
                      "row label and column header for each. Do not compute or correct "
                      "anything; skip cells you cannot read."))


def vision_check(resolver: Resolver, doc: Any, tables: list[Any], out_dir: Path) -> list[str]:
    """Compare extracted cells with the vision reading; mark disagreements uncertain."""
    notes: list[str] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for t in tables:
        if t.status != "ok":
            continue
        img = _crop(doc, t, out_dir)
        if img is None:
            continue
        ans = resolver.resolve(vision_task(t, img), "")
        if ans is None:
            continue
        assert isinstance(ans, VisionTable)
        seen = {(_norm(c.row), _norm(c.col)): _norm(c.text) for c in ans.cells}
        n_diff = 0
        for r in t.rows:
            for ci, c in enumerate(r.cells):
                if ci == 0 or c.status != "ok" or ci >= len(t.columns):
                    continue
                v = seen.get((_norm(r.key), _norm(str(t.columns[ci]))))
                if v is not None and v != _norm(c.raw):
                    c.status = "extraction_uncertain"
                    c.notes.append(f"vision read {v!r}, text layer {c.raw!r}")
                    n_diff += 1
        notes.append(f"{t.id}: vision second path read {len(seen)} cells, {n_diff} disagree "
                     "(marked uncertain)")
    return notes


def docling_tables(pdf: Path) -> list[list[list[str]]] | None:
    """Tables as cell grids from Docling, if installed; None when not available."""
    try:
        from docling.document_converter import DocumentConverter
    except ImportError:
        return None
    res = DocumentConverter().convert(str(pdf))
    grids = []
    for tb in res.document.tables:
        df = tb.export_to_dataframe()
        grids.append([[str(x) for x in row] for row in df.astype(str).values.tolist()])
    return grids
