from __future__ import annotations

import pytest

from paperaudit.detectors import execute
from paperaudit.detectors.base import DetectorContext
from paperaudit.detectors.t0.physics import PhysicsBounds, evaluate, extract


def ctx(text: str, tmp_path=None) -> DetectorContext:
    return DetectorContext(doc_id="D", values=[], tables=[], curves=[], available={"text"},
                           text=text, config={"work_dir": str(tmp_path) if tmp_path else ""})


def test_evaluator_is_safe():
    assert evaluate("a <= 2*sqrt(2)*b / c", {"a": 1.0, "b": 1.0, "c": 1.0})
    with pytest.raises(ValueError):
        evaluate("__import__('os')", {})


def test_extract_units():
    got = extract("an RMS jitter of 3.5 ps was measured", {
        "patterns": ["RMS (?:time )?(?:jitter)[^.]{0,40}?(?P<v>NUM)\\s*(?P<u>ps)"],
        "units": {"ps": 1e-12}})
    assert got and abs(got[0][0] - 3.5e-12) < 1e-20


def test_violation_needs_all_inputs_and_respects_unless():
    bad = "Each frame passes a stage with a latency of 50 ms. The system runs at 60 fps."
    run = execute(PhysicsBounds(), ctx(bad))
    assert any("throughput_vs_latency" in f.observed for f in run.findings)
    run = execute(PhysicsBounds(), ctx(bad + " The stages are pipelined."))
    assert not any("throughput_vs_latency" in f.observed for f in run.findings)
    run = execute(PhysicsBounds(), ctx("The system runs at 60 fps."))
    assert not run.findings and "stage_latency_s" in run.coverage_limit


def test_supplied_quantities_need_a_verbatim_quote(tmp_path):
    text = "The link was characterised over one day. The RMS wander stayed small."
    (tmp_path / "quantities.yaml").write_text(
        "time_deviation_rms_s: [{value: 1.0e-12, quote: 'The RMS wander stayed small'}]\n"
        "tau_s: [{value: 1.0, quote: 'characterised over one day'}]\n"
        "adev: [{value: 1.0e-11, quote: 'not in the paper'}]\n")
    run = execute(PhysicsBounds(), ctx(text, tmp_path))
    assert not [f for f in run.findings if f.extra.get("rule") == "adev_vs_time_jitter"]


def test_materials_and_quantum_packs():
    t = ("The crystallite size of 20 nm gives a dislocation density of 2.5 × 10^14 m-2. "
         "The emitter shows g(2)(0) = 0.62 and a secret key rate of 5 Mbps at a repetition "
         "rate of 1 MHz.")
    run = execute(PhysicsBounds(), ctx(t))
    hit = {f.extra["rule"] for f in run.findings}
    assert {"single_photon_claim", "key_rate_vs_clock"} <= hit
    assert "dislocation_density_from_size" in hit          # 1/D² = 2.5e15, stated 2.5e14
