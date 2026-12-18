from __future__ import annotations

from test_table_detectors import ctx, mk

from paperaudit.detectors import execute
from paperaudit.detectors.base import DetectorContext
from paperaudit.detectors.t0.benchmarks import (
    BaselineTagging,
    MetricOntology,
    OptimisationBenchmarks,
)
from paperaudit.detectors.t0.physics import PhysicsBounds


def with_text(c: DetectorContext, text: str) -> DetectorContext:
    c.text = text
    c.available = {*c.available, "text"}
    return c


def test_baseline_tagging():
    t = mk(["Method", "PSNR", "SSIM"], [["AlphaNet", "31.2", "0.91"], ["BetaNet", "31.9", "0.92"],
                                        ["GammaNet", "32.4", "0.93"]], caption="Table 2. Results.")
    run = execute(BaselineTagging(), with_text(ctx(t), "We compare with several methods."))
    assert run.n_candidates == 1
    run = execute(BaselineTagging(), with_text(ctx(t), "All baselines were re-trained with the "
                                                       "official code."))
    assert run.n_candidates == 0
    cited = mk(["Method", "PSNR", "SSIM"], [["AlphaNet [3]", "31.2", "0.91"],
                                            ["BetaNet [4]", "31.9", "0.92"],
                                            ["GammaNet [7]", "32.4", "0.93"]])
    assert execute(BaselineTagging(), with_text(ctx(cited), "We compare.")).n_candidates == 0


def test_optimisation_rules():
    t = mk(["Function", "Best", "Mean"], [["Sphere", "0.0E+00", "-3.2E-05"],
                                          ["Rastrigin", "1.2E+01", "2.3E+01"]])
    assert execute(OptimisationBenchmarks(), ctx(t)).n_candidates == 1
    w = mk(["Fn", "A", "B"], [["F1", "1", "2"], ["F2", "1", "2"], ["F3", "1", "2"],
                              ["W/T/L", "2/0/0", "1/1/1"]])
    run = execute(OptimisationBenchmarks(), ctx(w))
    assert run.n_candidates == 1 and "2/0/0" in run.findings[0].observed


def test_metric_ontology():
    t = mk(["Model", "mIoU", "FPS"], [["A", "70.1", "30"], ["B", "71.3", "25"]], tid="Table 3",
           caption="Table 3. Comparison on the city dataset.")
    text = "In Table 3 the baselines report class accuracy taken from their papers."
    assert execute(MetricOntology(), with_text(ctx(t), text)).n_candidates == 1
    assert execute(MetricOntology(), with_text(ctx(t), "Table 3 lists mIoU.")).n_candidates == 0


def test_video_pack_rule():
    c = DetectorContext(doc_id="D", available={"text"},
                        text="BD-rate is computed over 3 QPs for each sequence.")
    run = execute(PhysicsBounds(), c)
    assert any("bd_needs_four_rd_points" in f.observed for f in run.findings)
