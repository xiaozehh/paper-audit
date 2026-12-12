"""Raster plot digitisation and partial curve matching, on synthetic plots."""

from __future__ import annotations

import math
import random
import shutil

import pytest

from paperaudit.detectors.t0.dup_curves import partial_match
from paperaudit.extract.curves import Curve

TAUS = [1, 2, 4, 10, 20, 40, 100, 200, 400, 1000, 2000, 4000, 10000]


def adev(scale: float, seed: int) -> list[float]:
    rng = random.Random(seed)
    return [scale * t ** -0.75 * math.exp(rng.gauss(0, 0.08)) for t in TAUS]


def curve(cid: str, ys: list[float], dec_per_px: float = 0.003) -> Curve:
    pts = list(zip(TAUS, ys, strict=True))
    return Curve(id=cid, figure=cid.split("/")[0], page=1, panel=0, kind="markers", style={},
                 pts_pdf=[(0.0, 0.0)] * len(pts), points=pts, x_scale="log", y_scale="log",
                 x_res=0.003, y_res=ys[0] * math.log(10) * dec_per_px)


def test_partial_copy_is_found_with_a_calibration_offset():
    a = adev(1e-13, 1)
    b = adev(1e-13, 2)
    for i in (2, 5, 6, 7, 9):                  # five points copied, digitised slightly off
        b[i] = a[i] * 10 ** (0.0025 + random.Random(i).uniform(-0.001, 0.001))
    pm = partial_match(curve("Fig. 1/a", a), curve("Fig. 1/b", b))
    assert pm is not None and pm["matched"] == 5 and abs(abs(pm["offset"]) - 0.0025) < 0.002


def test_whole_copy_and_independent_curves():
    a = adev(1e-13, 3)
    whole = [y * 10 ** random.Random(k).uniform(-0.004, 0.004) for k, y in enumerate(a)]
    pm = partial_match(curve("Fig. 1/a", a), curve("Fig. 2/a", whole))
    assert pm is not None and pm["matched"] >= 12
    assert partial_match(curve("Fig. 1/a", a), curve("Fig. 1/c", adev(1e-13, 4))) is None


def test_converging_curves_are_not_a_partial_copy():
    a = [1e-13 * t ** -0.75 for t in TAUS]
    b = [y * (1 + 0.5 / (1 + t / 50)) for y, t in zip(a, TAUS, strict=True)]   # meets a
    assert partial_match(curve("Fig. 1/a", a), curve("Fig. 1/b", b)) is None


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract binary not installed")
def test_digitise_log_log_markers():
    pytest.importorskip("cv2")
    pytest.importorskip("pytesseract")
    mpl = pytest.importorskip("matplotlib")
    mpl.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    from paperaudit.extract.raster_curves import digitize

    series = {"tab:blue": adev(3e-14, 5), "tab:red": adev(1e-13, 6)}
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), dpi=200)
    for ax in axes:
        for color, ys in series.items():
            ax.loglog(TAUS, ys, "-o", color=color, markersize=7, linewidth=1.5)
        ax.set_xlim(1, 1e4)
        ax.set_ylim(1e-17, 1e-12)
        ax.tick_params(direction="in", which="both", labelsize=13)
        ax.set_xlabel("Averaging time (s)")
    fig.tight_layout()
    fig.canvas.draw()
    rgb = np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()
    plt.close(fig)
    boxes, curves, _notes = digitize(rgb, "Fig. 9", 1)
    assert len(boxes) == 2 and all(b.x_axis.scale == b.y_axis.scale == "log" for b in boxes)
    got = [c for c in curves if c.points and c.panel == 0]
    assert len(got) == 2
    for c in got:
        truth = min(series.values(), key=lambda ys: abs(math.log10(ys[3] / c.points[3][1])))
        assert len(c.points) >= 11
        for x, y in c.points:
            k = min(range(len(TAUS)), key=lambda i: abs(math.log10(TAUS[i] / x)))
            assert abs(math.log10(y / truth[k])) < 0.02
