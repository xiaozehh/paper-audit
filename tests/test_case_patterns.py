"""Detectors checked on table shapes typical of real integrity problems.

All numbers are synthetic and chosen arbitrarily; only the table structure is realistic.
"""

from __future__ import annotations

import math
import random

from test_table_detectors import ctx, mk

from paperaudit.detectors import execute
from paperaudit.detectors.t0.derived import RecomputeDerived
from paperaudit.detectors.t0.dup_rows import DupTableRows
from paperaudit.detectors.t0.patterns import PatternGrid, PatternSequence
from paperaudit.detectors.t0.stats_constraints import StatsConstraints
from paperaudit.models import IntentTag, Status

ALGOS = ["Stat", "AlgA", "AlgB", "AlgC", "Ours"]


def bench_rows(bad_mean: bool = False, big_sd: bool = False) -> list[list[str]]:
    rows = []
    for f in range(1, 5):
        rows += [["Best", "1.20E-10", "3.40E-12", "5.10E-08", "2.00E-15"],
                 ["Mean", "4.50E-09", "7.70E-11", "9.20E-07", "6.00E-14"],
                 ["Std", "2.10E-09", "5.00E-11", "4.40E-07", "3.10E-14"]]
    if bad_mean:   # a mean far below the best of the same runs
        rows[1][2] = "1.10E-30"
    if big_sd:     # SD above √n·(mean − best)
        rows[5][3] = "8.00E-04"
    return rows


def test_mean_below_best_in_a_minimisation_table():
    run = execute(StatsConstraints(), ctx(mk(ALGOS, bench_rows(bad_mean=True))))
    assert run.n_candidates == 1
    f = run.findings[0]
    assert "min > mean" in f.expected and "AlgB" in f.anchors[0].locator


def test_sd_bound_needs_the_number_of_runs():
    c = ctx(mk(ALGOS, bench_rows(big_sd=True)))
    assert execute(StatsConstraints(), c).n_candidates == 0        # n unknown: not testable
    c.text = "Each algorithm was run 30 independent runs on every function."
    run = execute(StatsConstraints(), c)
    assert run.n_candidates == 1 and "√n·(mean − min)" in run.findings[0].expected


def test_same_row_under_different_conditions_is_not_benign():
    row = ["F3 AlgB", "0.0000", "2.7719", "1.3058"]
    cols = ["Fn", "Best", "Mean", "Std"]
    t30 = mk(cols, [row, ["F9 AlgB", "1.2345", "2.3456", "0.3456"]], tid="Table 2",
             caption="Table 2. Results on 30-dimensional functions.")
    t100 = mk(cols, [row, ["F9 AlgB", "9.8765", "8.7654", "0.7654"]], tid="Table 3",
              caption="Table 3. Results on 100-dimensional functions.")
    run = execute(DupTableRows(), ctx(t30, t100))
    assert run.n_candidates == 1 and run.findings[0].status == Status.candidate
    same = mk(cols, [row], tid="Table 4", caption="Table 4. Results on 30-dimensional functions.")
    run = execute(DupTableRows(), ctx(t30, same))
    assert run.n_candidates == 0                                     # same conditions: reuse


def test_two_methods_identical_over_a_block_of_rows():
    rows, rng = [], random.Random(5)
    for i in range(10):
        a = f"{rng.uniform(1000, 3000):.4f}"
        b = a if i < 7 else f"{rng.uniform(1000, 3000):.4f}"   # 7 rows copied
        rows.append([f"img{i // 4}-k{i % 4 + 5}", f"{rng.uniform(1000, 3000):.4f}", a, b])
    run = execute(DupTableRows(), ctx(mk(["Image", "AlgA", "AlgB", "AlgC"], rows)))
    hits = [f for f in run.findings if "consecutive rows" in f.observed]
    assert len(hits) == 1 and "7 consecutive rows" in hits[0].observed


def test_miou_against_class_mean_both_directions():
    classes = ["Model", "Road", "Car", "Sky", "Tree", "Sign", "mIoU (%)", "FPS"]
    rows = [["BaseNet", "90.1", "80.2", "70.3", "60.4", "50.5", "70.3", "100"],
            ["Ours-S", "91.0", "81.0", "71.0", "61.0", "51.0", "71.6", "90"],   # up: D
            ["Ours-L", "92.0", "82.0", "72.0", "62.0", "52.0", "71.4", "60"]]   # down: D-
    run = execute(RecomputeDerived(), ctx(mk(classes, rows)))
    tags = {f.anchors[0].locator.split("row ")[1].split(",")[0]: f.intent_tags
            for f in run.findings}
    assert tags == {"'Ours-S'": [IntentTag.D], "'Ours-L'": [IntentTag.D_neg]}


def run_table(values: list[str]) -> list[list[str]]:
    return [[str(i + 1), v] for i, v in enumerate(values)]


def test_sawtooth_repeats():
    saw = [5.234, 5.232, 5.230, 5.234, 5.232, 5.230, 5.233, 5.231, 5.229, 5.233]
    t = mk(["No.", "Width (mm)"], run_table([f"{v:.3f}" for v in saw]))
    run = execute(PatternSequence(), ctx(t))
    assert run.n_candidates == 1 and run.findings[0].intent_tags == [IntentTag.G]
    rng = random.Random(11)
    noise = [5.231 + rng.gauss(0, 0.002) for _ in range(10)]
    t = mk(["No.", "Width (mm)"], run_table([f"{v:.3f}" for v in noise]))
    assert execute(PatternSequence(), ctx(t)).n_candidates == 0
    trend = [f"{20 + 5 * i:.1f}" for i in range(10)]                 # a sweep, not repeats
    assert execute(PatternSequence(), ctx(mk(["No.", "T"], run_table(trend)))).n_candidates == 0


def test_polar_grid_and_tilt_grid():
    pts = [(r * math.cos(math.radians(7.77 + 60 * k)), r * math.sin(math.radians(
        7.77 + 60 * k))) for r in (3.5, 9.25) for k in range(6)]
    rows = [[str(i + 1), f"{x:.4f}", f"{y:.4f}"] for i, (x, y) in enumerate(pts)]
    run = execute(PatternGrid(), ctx(mk(["Hole", "x (mm)", "y (mm)"], rows)))
    assert run.n_candidates == 1 and "k·60" in run.findings[0].observed
    rng = random.Random(2)
    jitter = [[r[0], f"{float(r[1]) + rng.gauss(0, 0.003):.4f}",
               f"{float(r[2]) + rng.gauss(0, 0.003):.4f}"] for r in rows]
    assert execute(PatternGrid(), ctx(mk(["Hole", "x (mm)", "y (mm)"], jitter))).n_candidates == 0

    def cosines(theta: float, phi: float) -> list[str]:
        t, p = math.radians(theta), math.radians(phi)
        return [f"{math.sin(t) * math.cos(p):.9f}", f"{math.sin(t) * math.sin(p):.9f}",
                f"{math.cos(t):.9f}"]

    on_grid = [[str(i), *cosines(round(rng.uniform(1, 30), 3), rng.uniform(0, 360))]
               for i in range(12)]
    run = execute(PatternGrid(), ctx(mk(["Axis", "l", "m", "n"], on_grid)))
    assert run.n_candidates == 1 and "0.001° grid" in run.findings[0].observed
    fitted = [[str(i), *cosines(rng.uniform(1, 30), rng.uniform(0, 360))] for i in range(12)]
    assert execute(PatternGrid(), ctx(mk(["Axis", "l", "m", "n"], fitted))).n_candidates == 0


def props(rows: list[tuple[str, str, str]]) -> list[list[str]]:
    return [[t, a, b] for t, a, b in rows]


def test_two_samples_sharing_a_property_column():
    cols = ["T (K)", "k (W/mK)", "cp (J/kgK)"]
    shared = ["101.3", "117.9", "124.6", "131.2", "138.8"]
    a = mk(cols, props([(str(300 + 50 * i), shared[i], f"{700 + 37 * i}") for i in range(5)]),
           tid="Table S2", caption="Table S2 Properties of alloy QX7")
    b = mk(cols, props([(str(300 + 50 * i), shared[i], f"{650 + 41 * i}") for i in range(5)]),
           tid="Table S3", caption="Table S3 Properties of alloy RZ9")
    run = execute(DupTableRows(), ctx(a, b))
    hits = [f for f in run.findings if "whose captions name" in f.observed]
    assert len(hits) == 1 and "k (W/mK)" in hits[0].observed
    same = mk(cols, props([(str(300 + 50 * i), shared[i], f"{650 + 41 * i}") for i in range(5)]),
              tid="Table S4", caption="Table S4 Properties of alloy QX7 (repeated)")
    run = execute(DupTableRows(), ctx(a, same))
    assert not [f for f in run.findings if "whose captions name" in f.observed]


def test_shared_temperature_grid_is_not_a_copy():
    cols = ["T (°C)", "E (GPa)", "T (°C) [2]", "alpha"]
    rows = [[str(t), f"{80 - i * 1.7:.1f}", str(t), f"{2.1 + i * 0.07:.2f}E-05"]
            for i, t in enumerate((25, 120, 215, 330, 410))]
    run = execute(DupTableRows(), ctx(mk(cols, rows[:3] + [[*rows[3][:2], "350", rows[3][3]],
                                                            rows[4]])))
    assert not [f for f in run.findings if "consecutive rows" in f.observed]
