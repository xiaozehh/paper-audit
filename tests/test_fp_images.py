"""FP-04 on synthetic ledgers: real figure reuse is found, page furniture is not."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace as NS

from paperaudit.fingerprint.corpus import Paper, compare

BIG = [60.0, 300.0, 300.0, 520.0]          # a figure panel
LOGO = [40.0, 40.0, 140.0, 110.0]          # first-page header band
ICON = [10.0, 10.0, 30.0, 30.0]            # tiny


def _paper(tmp: Path, name: str, images: list[tuple[int, str, list[float]]]) -> Paper:
    out = tmp / name
    out.mkdir()
    with sqlite3.connect(out / "ledger.sqlite") as c:
        c.execute("CREATE TABLE images (id, doc_id, page, bbox_json, sha256_pixels, phash, role)")
        for i, (page, sha, bbox) in enumerate(images):
            c.execute("INSERT INTO images VALUES (?,?,?,?,?,?,?)",
                      (f"{name}:p{page}-img{i}", name, page, json.dumps(bbox), sha, None, "photo"))
    res = NS(out_dir=out, doc_id=f"D-{name}", figures=[], tables=[], values=[])
    return Paper(name, res, None, name, "")  # type: ignore[arg-type]


def test_reused_figure_found_furniture_ignored(tmp_path: Path) -> None:
    a = _paper(tmp_path, "a", [(1, "logo", LOGO), (2, "banner", BIG), (3, "banner", BIG),
                               (4, "fig", BIG), (5, "icon", ICON)])
    b = _paper(tmp_path, "b", [(1, "logo", LOGO), (2, "fig", BIG), (3, "icon", ICON)])
    found = [f for f in compare([a, b]) if f.detector.startswith("fingerprint.image")]
    assert len(found) == 1 and "identical pixels" in found[0].observed


def test_image_in_three_papers_is_publisher_artwork(tmp_path: Path) -> None:
    ps = [_paper(tmp_path, n, [(2, "art", BIG)]) for n in ("a", "b", "c")]
    assert [f for f in compare(ps) if f.detector.startswith("fingerprint.image")] == []
    two = [_paper(tmp_path, n, [(2, "data", BIG)]) for n in ("d", "e")]
    assert len([f for f in compare(two) if f.detector.startswith("fingerprint.image")]) == 1
