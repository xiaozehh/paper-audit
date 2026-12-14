from __future__ import annotations

from paperaudit.detectors import execute
from paperaudit.detectors.base import DetectorContext
from paperaudit.detectors.t0.dup_images import DupImagesIntra
from paperaudit.extract.images import ImageRecord


def rec(i: int, h: int, sha: str, hint: str = "photo_like", role: str = "content") -> ImageRecord:
    rot = ((h << 8) | (h >> 56)) & (2**64 - 1)
    return ImageRecord(page=1, index=i, bbox=(0, 0, 10, 10), px_width=100, px_height=100,
                       pixel_sha256=sha, phash={"identity": h, "rot90": rot}, role=role,
                       hint=hint, figure_id=f"Fig. {i}")


def run(*imgs: ImageRecord):
    return execute(DupImagesIntra(), DetectorContext(doc_id="D", images=list(imgs),
                                                     available={"images"}))


def test_exact_rotated_and_excluded():
    h = 0x0F0F_3355_AA00_FF11
    assert run(rec(1, h, "x"), rec(2, h, "x")).findings[0].extra["exact"]
    rotated = rec(2, 0, "y")
    rotated.phash = {"identity": 0x1234, "rot90": h}
    f = run(rec(1, h, "x"), rotated).findings
    assert f and f[0].extra["orientation"] == "rot90"
    assert run(rec(1, h, "x", hint="chart_like"), rec(2, h, "x", hint="chart_like")).findings == []
    assert run(rec(1, h, "x"), rec(2, ~h & (2**64 - 1), "z")).findings == []
