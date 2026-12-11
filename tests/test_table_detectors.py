"""Known-positive / known-negative fixtures for the table detectors (all synthetic)."""

from __future__ import annotations

from decimal import Decimal

from paperaudit.detectors import DetectorContext, execute
from paperaudit.detectors.t0.derived import RecomputeDerived
from paperaudit.detectors.t0.dup_rows import DupTableRows
from paperaudit.detectors.t0.metric_domain import MetricDomain
from paperaudit.detectors.t0.stats_constraints import StatsConstraints, role_of, violations
from paperaudit.extract.numparse import parse_number
from paperaudit.extract.table_values import is_own, metric_of, table_values
from paperaudit.extract.tables import Cell, Table, TableRow
from paperaudit.models import IntentTag, Status


def mk(columns: list[str], rows: list[list[str]], tid: str = "Table 1",
       caption: str = "Table 1. Synthetic.") -> Table:
    out = []
    for i, r in enumerate(rows):
        cells = []
        for j, raw in enumerate(r):
            c = Cell(row=i, col=j, raw=raw, bbox=(10.0 * j, 10.0 * i, 10.0 * j + 8, 10.0 * i + 8))
            pn = parse_number(raw) if j else None
            if raw in ("", "/", "—"):
                c.status = "empty"
            elif pn is not None and pn.status == "ok":
                c.value, c.decimals = pn.value, pn.decimals
            else:
                c.status = "text"
            cells.append(c)
        out.append(TableRow(index=i, key=r[0], cells=cells, page=1))
    return Table(id=tid, pages=[1], caption=caption, columns=columns, header_rows=[], rows=out)


def ctx(*tables: Table) -> DetectorContext:
    values = [v for t in tables for v in table_values("D1", t)]
    available = {"tables", "values"}
    if any(v.metric for v in values):
        available.add("metric_labels")
    return DetectorContext(doc_id="D1", tables=list(tables), values=values, available=available)


# ───────────────────────── labels ─────────────────────────

def test_metric_labels():
    assert metric_of("Ours / BD-rate (%)") == "BD-rate"
    assert metric_of("BD-PSNR (dB)") == "BD-PSNR"         # not PSNR
    assert metric_of("PSNR / SSIM") is None               # two metrics → none
    assert metric_of("P.Avg (%)") is None                 # no bare "p"
    assert metric_of("p-value") == "p-value"
    assert is_own("Ours (full)") and is_own("Proposed") and not is_own("Hours")


def test_caption_metric_needs_compatible_units():
    t = mk(["Method", "Throughput (img/s)", "Score"],
           [["A", "733.20", "71.2"], ["B", "118.40", "73.0"]],
           caption="Table 1. Accuracy of the methods.")
    vals = {v.anchor.locator: v.metric for v in table_values("D1", t)}
    assert set(vals.values()) == {None}


# ───────────────────────── recompute.derived ─────────────────────────

AVG = ["Method", "Set A", "Set B", "Ours"]


def test_average_row_consistent_passes():
    t = mk(AVG, [["s1", "1.0", "2.0", "3.0"], ["s2", "2.0", "4.0", "5.0"],
                 ["Average", "1.5", "3.0", "4.0"]])
    run = execute(RecomputeDerived(), ctx(t))
    assert run.result == Status.pass_at_tested_scope and run.n_tested == 3


def test_average_row_mismatch_flags_with_direction():
    t = mk(["Seq", "Base / PSNR (dB)", "Ours / PSNR (dB)"],
           [["s1", "30.00", "31.00"], ["s2", "32.00", "33.00"], ["s3", "34.00", "35.00"],
            ["Average", "32.00", "34.50"]])
    run = execute(RecomputeDerived(), ctx(t))
    assert run.n_candidates == 1
    f = run.findings[0]
    assert "Ours" in f.anchors[0].locator and f.status == Status.candidate
    assert f.direction.favors_authors is True and f.intent_tags == [IntentTag.D]


def test_average_with_empty_members_uses_available():
    t = mk(AVG, [["s1", "/", "2.0", "3.0"], ["s2", "1.0", "/", "5.0"], ["s3", "3.0", "4.0", "4.0"],
                 ["Average", "2.0", "3.0", "4.0"]])
    run = execute(RecomputeDerived(), ctx(t))
    assert run.n_candidates == 0 and run.n_tested == 3


def test_rounding_never_triggers():
    # true mean of 1.04, 1.04, 1.05 is 1.0433…; members shown at 2 d.p., mean at 1 d.p.
    t = mk(AVG[:2], [["a", "1.04"], ["b", "1.04"], ["c", "1.05"], ["Mean", "1.0"]])
    assert execute(RecomputeDerived(), ctx(t)).n_candidates == 0


def test_median_summary_is_explained():
    t = mk(AVG[:2], [["a", "1.0"], ["b", "2.0"], ["c", "9.0"], ["Average", "2.0"]])
    run = execute(RecomputeDerived(), ctx(t))
    assert run.n_candidates == 0 and len(run.findings) == 1
    f = run.findings[0]
    assert f.status == Status.explained_benign and "median" in f.benign_explanations_tried[-1]


def test_total_column():
    ok = mk(["Cat", "A", "B", "C", "Total"], [["x", "10.0", "20.0", "70.0", "100.0"],
                                              ["y", "5.0", "5.0", "5.0", "15.0"]])
    assert execute(RecomputeDerived(), ctx(ok)).n_candidates == 0
    bad = mk(["Cat", "A", "B", "C", "Total"], [["x", "10.0", "20.0", "70.0", "104.0"]])
    run = execute(RecomputeDerived(), ctx(bad))
    assert run.n_candidates == 1 and "sum" in run.findings[0].observed


def test_heterogeneous_columns_not_averaged():
    t = mk(["Method", "G / GFLOPs (G)", "G / Acc. (%)", "G / Avg"],
           [["A", "512.40", "70.15", "77.90"]])
    assert execute(RecomputeDerived(), ctx(t)).n_tested == 0


def test_no_tables_is_not_run():
    run = execute(RecomputeDerived(), DetectorContext(doc_id="D1"))
    assert run.result == Status.not_run


# ───────────────────────── stats.constraints ─────────────────────────

def test_roles_and_violations():
    assert role_of("Min.") == "min" and role_of("Std") == "sd" and role_of("Best") == "best"
    D = Decimal
    assert violations({"min": (D("1"), D("1")), "mean": (D("0.5"), D("0.5"))}) == ["min > mean"]
    assert violations({"min": (D(0), D(0)), "max": (D(1), D(1)), "sd": (D(2), D(2))})


def test_stats_columns():
    good = mk(["Run", "Err / Min", "Err / Mean", "Err / Max", "Err / SD"],
              [["r1", "1.2", "2.0", "3.1", "0.6"]])
    run = execute(StatsConstraints(), ctx(good))
    assert run.n_tested == 1 and run.n_candidates == 0
    bad = mk(["Run", "Err / Min", "Err / Mean", "Err / Max", "Err / SD"],
             [["r1", "1.2", "3.5", "3.1", "0.6"], ["r2", "1.0", "1.5", "2.0", "4.0"]])
    run = execute(StatsConstraints(), ctx(bad))
    assert run.n_candidates == 2
    assert "mean > max" in run.findings[0].expected
    assert "SD >" in run.findings[1].expected


def test_stats_rows():
    t = mk(["Stat", "Sample A", "Sample B"],
           [["Min", "1.0", "2.0"], ["Mean", "0.5", "2.5"], ["Max", "3.0", "3.0"]])
    run = execute(StatsConstraints(), ctx(t))
    assert run.n_tested == 2 and run.n_candidates == 1
    assert "Sample A" in run.findings[0].anchors[0].locator


# ───────────────────────── dup.table_rows ─────────────────────────

def test_duplicate_rows_different_labels():
    t = mk(["S", "a", "b", "c"], [["x1", "12.34", "56.78", "90.12"],
                                  ["x2", "12.35", "56.78", "90.12"],
                                  ["x3", "12.34", "56.78", "90.12"]])
    run = execute(DupTableRows(), ctx(t))
    assert run.n_candidates == 1
    assert run.findings[0].status == Status.candidate


def test_duplicate_rows_same_label_across_tables_is_benign():
    t1 = mk(["M", "a", "b", "c"], [["Full model", "12.34", "56.78", "90.12"]], tid="Table 2")
    t2 = mk(["M", "a", "b", "c"], [["Full model", "12.34", "56.78", "90.12"]], tid="Table 5")
    run = execute(DupTableRows(), ctx(t1, t2))
    assert run.result == Status.pass_at_tested_scope and run.n_candidates == 0
    assert run.findings[0].status == Status.explained_benign


def test_trivial_rows_ignored():
    t = mk(["S", "a", "b", "c"], [["x1", "0", "1", "100"], ["x2", "0", "1", "100"],
                                  ["x3", "1.5", "2", "3"], ["x4", "1.5", "2", "3"]])
    assert execute(DupTableRows(), ctx(t)).findings == []


# ───────────────────────── range.metric_domain on tables ─────────────────────────

def test_metric_domain_on_table_cells():
    t = mk(["Seq", "Base / BD-rate (%)", "Ours / BD-rate (%)"],
           [["s1", "-20.1", "-40.2"], ["s2", "-22.0", "-104.5"], ["s3", "-25.3", "-50.0"]])
    run = execute(MetricDomain(), ctx(t))
    assert run.n_candidates == 1
    f = run.findings[0]
    assert f.intent_tags == [IntentTag.D] and "s2" in f.anchors[0].locator


def test_metric_domain_whole_column_out_means_wrong_label():
    t = mk(["Seq", "Acc. (%)"], [["a", "455.5"], ["b", "512.0"], ["c", "380.1"]])
    run = execute(MetricDomain(), ctx(t))
    assert run.n_candidates == 0
    assert all(f.status == Status.explained_benign for f in run.findings)
