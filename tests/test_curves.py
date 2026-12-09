"""Vector curve extraction on synthetic matplotlib figures (EXT-07) and dup.curves_intra."""

from __future__ import annotations

import math

import pytest

pytest.importorskip("pdfplumber")
matplotlib = pytest.importorskip("matplotlib")
matplotlib.use("pdf")

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import PathPatch, Polygon
from matplotlib.textpath import TextPath

from paperaudit.detectors import DetectorContext, execute
from paperaudit.detectors.t0.dup_curves import DupCurvesIntra
from paperaudit.extract.curves import curves_in_region
from paperaudit.extract.pdf import PdfDocument
from paperaudit.models import Status

X = np.array([0.0, 1, 2, 3, 4, 5])


def extract(path, reader=None):
    with PdfDocument(path) as doc:
        w, h = doc.page_size(1)
        return curves_in_region(doc, 1, (0, 0, w, h), "Fig. 1", reader=reader, use_ocr=False)


def close(points, expected, span_x, span_y, tol=0.005):
    assert len(points) == len(expected)
    for (x, y), (ex, ey) in zip(sorted(points), sorted(expected), strict=True):
        assert abs(x - ex) <= tol * span_x and abs(y - ey) <= tol * span_y, ((x, y), (ex, ey))


def test_lines_markers_and_legend(tmp_path):
    fig, ax = plt.subplots(figsize=(4, 3))
    ax.plot(X, 2 * X + 1, "-o", label="first")
    ax.plot(X, X**2 / 2, "--s", label="second", mfc="none")
    ax.plot(X, 10 - X, "^", label="third")
    ax.legend()
    fig.savefig(tmp_path / "f.pdf")
    plt.close(fig)

    fc = extract(tmp_path / "f.pdf")
    assert len(fc.boxes) == 1
    box = fc.boxes[0]
    assert box.x_axis.scale == box.y_axis.scale == "linear"
    kinds = sorted(c.kind for c in fc.curves)
    assert kinds == ["line", "line", "markers", "markers", "markers"]   # legend left out
    by = {(c.kind, round(c.points[0][1], 1)): c for c in fc.curves if c.points}
    close(by[("line", 1.0)].points, list(zip(X, 2 * X + 1, strict=True)), 5, 12.5)
    close(by[("line", 0.0)].points, list(zip(X, X**2 / 2, strict=True)), 5, 12.5)
    # triangles: matplotlib centres the bounding box on the data point
    tri = next(c for c in fc.curves if c.style.get("shape") == "4-pt")
    close(tri.points, list(zip(X, 10 - X, strict=True)), 5, 12.5)
    assert all(c.x_res and c.y_res for c in fc.curves)


def test_log_axes_with_superscript_labels_and_error_bars(tmp_path):
    tau = np.array([1, 10, 100, 1000, 10000.0])
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(6, 2.6))
    a1.loglog(tau, 3e-12 / np.sqrt(tau), "o-")
    a1.grid(True, which="both")
    x = np.linspace(-2, 2, 9)
    a2.errorbar(x, x**3 - 1, yerr=0.5, fmt="s", capsize=2, color="k")
    fig.tight_layout()
    fig.savefig(tmp_path / "g.pdf")
    plt.close(fig)

    fc = extract(tmp_path / "g.pdf")
    assert len(fc.boxes) == 2
    left = fc.boxes[0]
    assert left.x_axis.scale == "log" and left.y_axis.scale == "log"
    line = next(c for c in fc.curves if c.panel == 0 and c.kind == "line")
    for (x, y), (ex, ey) in zip(line.points, zip(tau, 3e-12 / np.sqrt(tau), strict=True),
                                strict=True):
        assert abs(math.log10(x) - math.log10(ex)) < 0.005 * 4
        assert abs(math.log10(y) - math.log10(ey)) < 0.005 * 2
    bars = [c for c in fc.curves if c.kind == "errorbars"]
    assert len(bars) == 1 and bars[0].bars is not None
    assert all(abs((hi - lo) - 1.0) < 0.02 for lo, hi in bars[0].bars)
    assert any("caps" in n for n in fc.notes)


def test_outlined_labels_and_filled_line(tmp_path):
    """Tick labels drawn as glyph outlines, the data line drawn as a filled outline."""
    fig = plt.figure(figsize=(4, 3), dpi=72)
    ax = fig.add_axes((0.15, 0.15, 0.8, 0.8))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 100)
    ax.set_xticks([0, 2, 4, 6, 8, 10])
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_xticklabels([])
    ax.set_yticklabels([])
    xs = np.linspace(0, 10, 21)
    ys = 5 + 8 * xs + 3 * np.sin(xs)
    # filled outline of a 0.6-pt line, in data units scaled to points
    disp = ax.transData.transform(np.column_stack([xs, ys]))
    nx, ny = np.gradient(disp[:, 1]), -np.gradient(disp[:, 0])
    n = np.hypot(nx, ny)
    off = np.column_stack([nx / n, ny / n]) * 0.3
    outline = np.vstack([disp + off, (disp - off)[::-1]])
    ax.add_patch(Polygon(ax.transData.inverted().transform(outline), closed=True,
                         facecolor="tab:red", edgecolor="none"))
    labels = {}
    for v in [0, 2, 4, 6, 8, 10]:
        px, py = ax.transData.transform((v, 0))
        tp = TextPath((px - 3, py - 14), str(v), size=8)
        fig.patches.append(PathPatch(tp, transform=None, facecolor="k", edgecolor="none"))
        labels[("x", round(px))] = str(v)
    for v in [0, 25, 50, 75, 100]:
        px, py = ax.transData.transform((0, v))
        tp = TextPath((px - 16, py - 3), str(v), size=8)
        fig.patches.append(PathPatch(tp, transform=None, facecolor="k", edgecolor="none"))
        labels[("y", round(py))] = str(v)
    height = fig.get_size_inches()[1] * 72
    fig.savefig(tmp_path / "o.pdf")
    plt.close(fig)

    def reader(page, bbox):   # stands in for OCR: knows where each label was drawn
        cx, cy = (bbox[0] + bbox[2]) / 2, height - (bbox[1] + bbox[3]) / 2
        best = min(labels, key=lambda k: abs((cx + 0 if k[0] == "x" else cy) - k[1])
                   + (0 if (k[0] == "x") == (cy < 0.15 * height + 2) else 1e6))
        return labels[best]

    fc = extract(tmp_path / "o.pdf", reader=reader)
    box = fc.boxes[0]
    assert box.x_axis.scale == "linear" and box.y_axis.scale == "linear"
    assert any("OCR" in n for n in box.x_axis.notes)
    line = [c for c in fc.curves if c.kind == "line"]
    assert len(line) == 1 and line[0].style["dash"] == "outline"
    pts = dict(line[0].points)
    for x, y in zip(xs, ys, strict=True):
        near = min(pts, key=lambda k: abs(k - x))
        assert abs(near - x) < 0.05 and abs(pts[near] - y) < 0.5


def test_dup_curves_intra(tmp_path):
    y = np.array([3.1, 4.7, 2.2, 8.9, 6.3, 5.5, 7.4])
    xs = np.arange(len(y), dtype=float)
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(6, 2.6))
    a1.plot(xs, y, "o-", label="sample A")           # line + markers: same series, not a hit
    a2.plot(xs, y, "s-", color="g", label="sample B")  # same numbers in another panel: a hit
    a2.plot(xs, y[::-1], "r-")                         # different data: no hit
    fig.tight_layout()
    fig.savefig(tmp_path / "d.pdf")
    plt.close(fig)

    fc = extract(tmp_path / "d.pdf")
    ctx = DetectorContext(doc_id="D1", curves=fc.curves, available={"curves"})
    run = execute(DupCurvesIntra(), ctx)
    assert run.result == Status.candidate
    locs = {tuple(sorted(a.locator.split(",")[1] for a in f.anchors)) for f in run.findings}
    assert all(p == (" panel 0", " panel 1") for p in locs)
    # panel 0 {line, markers} × panel 1 {green line, markers}; the reversed red line matches none
    assert len(run.findings) == 4


def test_bar_chart_values_with_categorical_x(tmp_path):
    heights = {"A": [61.0, 43.5, 31.0], "B": [78.5, 65.0, 54.0]}
    fig, ax = plt.subplots(figsize=(4, 3))
    idx = np.arange(3)
    ax.bar(idx - 0.2, heights["A"], 0.4, label="A", edgecolor="k")
    ax.bar(idx + 0.2, heights["B"], 0.4, label="B", edgecolor="k")
    ax.set_xticks(idx)
    ax.set_xticklabels(["small", "medium", "large"])
    ax.legend()
    fig.savefig(tmp_path / "bars.pdf")
    plt.close(fig)

    fc = extract(tmp_path / "bars.pdf")
    bars = [c for c in fc.curves if c.kind == "bars"]
    assert len(bars) == 2
    assert all(c.status == "y_only" for c in bars)     # categorical x: page coordinates
    got = sorted(sorted(round(y, 1) for _, y in c.points) for c in bars)
    want = sorted(sorted(v) for v in heights.values())
    for g, w in zip(got, want, strict=True):
        assert all(abs(a - b) < 0.5 for a, b in zip(g, w, strict=True)), (g, w)
