"""Synthetic error injection benchmark (task EVA-01).

Generates single-page synthetic papers with one results table each, half of them clean and the
rest carrying exactly one injected error of a known type, runs the full pipeline (PDF → tables
→ detectors) on every paper and reports, per type, how often the expected detector raised an
open finding at the injected place, and how many open findings appear on clean papers.

Injection types and the detector expected to catch them:

* ``summary``   — one cell of the Average row changed beyond rounding → recompute.derived
* ``domain``    — a percentage above 100 or a BD-rate below −100 % → range.metric_domain
* ``dup_row``   — one method's numbers copied into another method's row → dup.table_rows
* ``stats``     — a mean outside [min, max] in a Min/Mean/Max/SD table → stats.constraints

Everything is synthetic and seeded (reproducible). Needs reportlab (dev extra).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROSE = ("The synthetic results below are generated for testing only and describe no real "
         "experiment or method.")
METHODS = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Eta", "Theta"]
SETS = ["SetA", "SetB", "SetC", "SetD", "SetE"]
METRICS = [("PSNR (dB)", (28.0, 38.0), 2), ("Acc. (%)", (60.0, 95.0), 2),
           ("BD-rate (%)", (-60.0, -5.0), 2), ("Error", (0.5, 9.5), 3)]
TYPES = ("summary", "domain", "dup_row", "stats")
EXPECTED = {"summary": "recompute.derived", "domain": "range.metric_domain",
            "dup_row": "dup.table_rows", "stats": "stats.constraints"}


@dataclass
class Sample:
    name: str
    kind: str                         # clean | one of TYPES
    ops: list[tuple[Any, ...]]
    target_row: str | None = None
    target_col: str | None = None


def _fmt(v: float, d: int) -> str:
    return f"{v:.{d}f}"


SHORT = "Synthetic text for testing; it describes no real experiment."


def _table_ops(caption: str, header: list[str], rows: list[list[str]], x0: float = 56,
               col_w: float = 78, group: str | None = None,
               two_column: bool = False) -> list[tuple[Any, ...]]:
    """One page; ``group`` adds a left-aligned spanning label above the value columns,
    ``two_column`` puts the table in the left column with prose beside it."""
    prose = SHORT if two_column else PROSE
    ops: list[tuple[Any, ...]] = [("text", 56, 60 + 14 * i, prose) for i in range(3)]
    if two_column:
        ops += [("text", 310, 60 + 14 * i, SHORT) for i in range(40)]
    width = col_w * len(header)
    top = 134 if group is None else 148
    ops += [("text", 56, 112, caption), ("line", x0, 120, x0 + width, 120)]
    if group is not None:
        ops.append(("text", x0 + col_w, 134, group))
    ops += [("text", x0 + i * col_w, top, h) for i, h in enumerate(header)]
    ops.append(("line", x0, top + 6, x0 + width, top + 6))
    for r, row in enumerate(rows):
        ops += [("text", x0 + i * col_w, top + 20 + 14 * r, v) for i, v in enumerate(row)]
    bottom = top + 20 + 14 * len(rows) - 6
    ops.append(("line", x0, bottom, x0 + width, bottom))
    ops += [("text", 56, bottom + 30 + 14 * i, prose) for i in range(20)]
    return ops


def _results_table(rng: random.Random, kind: str, name: str, hard: bool = False) -> Sample:
    metric, (lo, hi), d = METRICS[rng.randrange(len(METRICS))]
    if kind == "domain":
        metric, (lo, hi), d = rng.choice([METRICS[1], METRICS[2]])
    methods = rng.sample(METHODS, rng.randint(3, 6))
    sets = SETS[:rng.randint(3, 5)]
    vals = [[round(rng.uniform(lo, hi), d) for _ in sets] for _ in methods]
    target_row = target_col = None
    if kind == "dup_row":
        i, j = rng.sample(range(len(methods)), 2)
        vals[j] = list(vals[i])
        target_row = methods[j]
    if kind == "domain":
        r, c = rng.randrange(len(methods)), rng.randrange(len(sets))
        vals[r][c] = (round(rng.uniform(100.5, 120.0), d) if metric.startswith("Acc")
                      else round(rng.uniform(-125.0, -100.5), d))
        target_row, target_col = methods[r], f"{sets[c]} {metric}"
    avg = [round(sum(v[c] for v in vals) / len(vals), d) for c in range(len(sets))]
    if kind == "summary":
        c = rng.randrange(len(sets))
        # hard: 3-6 units in the last place (≤2 can be truncation instead of rounding)
        shift = (rng.randint(3, 6) * 10 ** -d if hard else
                 max(abs(avg[c]) * rng.uniform(0.05, 0.2), 10 ** -d * 5))
        avg[c] = round(avg[c] + rng.choice([-1, 1]) * shift, d)
        target_row, target_col = "Average", f"{sets[c]} {metric}"
    two = hard and rng.random() < 0.5
    grouped = two or (hard and rng.random() < 0.5)    # long headers do not fit a column
    header = ["Method", *(sets if grouped else (f"{s} {metric}" for s in sets))]
    if grouped and target_col:
        target_col = f"{metric} / {target_col.split(' ')[0]}"
    rows = [[m, *(_fmt(v, d) for v in row)] for m, row in zip(methods, vals, strict=True)]
    rows.append(["Average", *(_fmt(v, d) for v in avg)])
    caption = f"Table 1. {metric.split(' (')[0]} of the synthetic methods on the test sets."
    col_w = rng.uniform(44, 52) if two else rng.uniform(52, 80) if hard else 78
    if two and len(header) * col_w > 250:
        col_w = 250 / len(header)
    ops = _table_ops(caption, header, rows, col_w=col_w, group=metric if grouped else None,
                     two_column=two)
    return Sample(name, kind, ops, target_row, target_col)


def _stats_table(rng: random.Random, kind: str, name: str, hard: bool = False) -> Sample:
    runs = [f"Run{k}" for k in range(1, rng.randint(4, 7))]
    rows, target_row = [], None
    bad = rng.randrange(len(runs)) if kind == "stats" else -1
    for k, run in enumerate(runs):
        xs = [rng.gauss(10, 2) for _ in range(rng.randint(8, 30))]
        mn, mx = min(xs), max(xs)
        mean = sum(xs) / len(xs)
        sd = (sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5
        if k == bad:
            mean = mx + rng.uniform(0.5, 2.0)
            target_row = run
        rows.append([run, *(_fmt(v, 2) for v in (mn, mean, mx, sd))])
    caption = "Table 1. Descriptive statistics of the synthetic runs."
    return Sample(name, kind, _table_ops(caption, ["Run", "Min", "Mean", "Max", "SD"], rows),
                  target_row, "Mean" if kind == "stats" else None)


def generate(n_per_type: int = 20, n_clean: int = 40, seed: int = 0,
             hard: bool = False) -> list[Sample]:
    rng = random.Random(seed)
    out = []
    for i in range(n_clean):
        make = _stats_table if i % 4 == 0 else _results_table
        out.append(make(rng, "clean", f"clean-{i:03d}", hard))
    for kind in TYPES:
        for i in range(n_per_type):
            make = _stats_table if kind == "stats" else _results_table
            out.append(make(rng, kind, f"{kind}-{i:03d}", hard))
    return out


def _write_pdf(path: Path, ops: list[tuple[Any, ...]]) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 9)
    for op in ops:
        if op[0] == "text":
            c.drawString(op[1], A4[1] - op[2], op[3])
        elif op[0] == "line":
            c.line(op[1], A4[1] - op[2], op[3], A4[1] - op[4])
    c.showPage()
    c.save()


@dataclass
class InjectResult:
    caught: dict[str, int] = field(default_factory=dict)
    total: dict[str, int] = field(default_factory=dict)
    clean_papers: int = 0
    clean_with_findings: int = 0
    clean_findings: int = 0
    misses: list[str] = field(default_factory=list)
    false_positives: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [f"{'type':<10} caught / injected"]
        for k in TYPES:
            lines.append(f"{k:<10} {self.caught.get(k, 0):>3} / {self.total.get(k, 0)}")
        lines.append(f"clean papers with any open finding: {self.clean_with_findings} / "
                     f"{self.clean_papers} ({self.clean_findings} findings)")
        return "\n".join(lines)


def run(out_dir: Path, n_per_type: int = 20, n_clean: int = 40, seed: int = 0,
        hard: bool = False) -> InjectResult:
    from ..pipeline import run_pdf

    out_dir.mkdir(parents=True, exist_ok=True)
    res = InjectResult()
    for s in generate(n_per_type, n_clean, seed, hard):
        pdf = out_dir / f"{s.name}.pdf"
        _write_pdf(pdf, s.ops)
        r = run_pdf(pdf, out_dir / s.name, evidence=False, curves=False)
        # synthetic papers carry no citations: provenance notes are expected, not errors
        found = [f for f in r.open_findings if f.category.value != "provenance"]
        if s.kind == "clean":
            res.clean_papers += 1
            res.clean_findings += len(found)
            if found:
                res.clean_with_findings += 1
                res.false_positives += [f"{s.name}: {f.detector} {f.observed[:60]}"
                                        for f in found]
            continue
        res.total[s.kind] = res.total.get(s.kind, 0) + 1
        want = EXPECTED[s.kind]
        hit = any(f.detector.startswith(want) and any(
            (s.target_row is None or repr(s.target_row) in a.locator or s.target_row
             in f.observed) for a in f.anchors) for f in found)
        if hit:
            res.caught[s.kind] = res.caught.get(s.kind, 0) + 1
        else:
            res.misses.append(f"{s.name}: {[f.detector for f in found]}")
    return res
