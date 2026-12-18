from decimal import Decimal as D

import pytest
from click.testing import CliRunner

from paperaudit.case import init_case
from paperaudit.cli import main
from paperaudit.detectors import DetectorContext, all_detectors, execute
from paperaudit.ledger import open_ledger
from paperaudit.models import Anchor, IntentTag, LedgerValue, PQuestions, ReuseClass, Status


def _value(raw, metric, own=None, status="ok", unit=None):
    from paperaudit.extract.numparse import parse_number
    return LedgerValue(value_id=raw, doc_id="doc", raw=raw, parsed=parse_number(raw).value,
                       metric=metric, unit=unit, is_own_method=own, extraction_status=status,
                       anchor=Anchor(doc_id="doc", page=1, locator="Table 1", verbatim=raw))


def _metric_domain():
    return all_detectors()["range.metric_domain.v1"]()


CAPS = {"values", "metric_labels"}


def test_metric_domain_flags_impossible_bd_rate_in_authors_favour():
    ctx = DetectorContext(doc_id="doc", available=CAPS,
                          values=[_value("−105.2", "BD-rate", own=True),
                                  _value("−39.5", "BD-rate", own=False)])
    run = execute(_metric_domain(), ctx)
    assert run.n_tested == 2 and run.n_candidates == 1
    f = run.findings[0]
    assert IntentTag.D in f.intent_tags and f.direction.favors_authors is True


def test_metric_domain_opposite_direction_recorded():
    ctx = DetectorContext(doc_id="doc", available=CAPS,
                          values=[_value("−105.2", "BD-rate", own=False)])
    f = execute(_metric_domain(), ctx).findings[0]
    assert IntentTag.D_neg in f.intent_tags and f.direction.favors_authors is False


def test_metric_domain_rounding_does_not_trigger():
    # -100.0 displayed could be -100.04 → interval touches the bound → not flagged
    ctx = DetectorContext(doc_id="doc", available=CAPS, values=[_value("-100.0", "BD-rate")])
    run = execute(_metric_domain(), ctx)
    assert run.result == Status.pass_at_tested_scope and run.n_tested == 1


def test_metric_domain_skips_uncertain_extraction():
    ctx = DetectorContext(doc_id="doc", available=CAPS,
                          values=[_value("-105.2", "BD-rate", status="extraction_uncertain")])
    run = execute(_metric_domain(), ctx)
    assert run.n_tested == 0


@pytest.mark.parametrize("raw, metric, unit", [
    ("0.82", "accuracy", "ratio"),
    ("82", "SSIM", "%"),
    ("82%", "accuracy", "%"),
])
def test_metric_domain_normalizes_explicit_percentage_units(raw, metric, unit):
    run = execute(_metric_domain(), DetectorContext(
        doc_id="doc", available=CAPS, values=[_value(raw, metric, unit=unit)]))
    assert run.n_candidates == 0


def test_metric_domain_missing_unit_alone_is_not_a_finding():
    # 1.5 is impossible as a fraction but fine as a percentage: no finding on its own.
    run = execute(_metric_domain(), DetectorContext(
        doc_id="doc", available=CAPS, values=[_value("1.5", "accuracy")]))
    assert run.n_candidates == 0


def test_metric_domain_missing_unit_flags_mixed_scale_column():
    vals = [_value(r, "accuracy") for r in ("0.83", "0.91", "1.5")]
    for i, v in enumerate(vals):
        v.value_id = f"doc:T1:r{i}c2"
    run = execute(_metric_domain(), DetectorContext(doc_id="doc", available=CAPS, values=vals))
    assert run.n_candidates == 1
    finding = run.findings[0]
    assert finding.severity.value == "minor"
    assert "proportion or percentage" in finding.missing[0]


def test_metric_domain_missing_unit_still_flags_both_impossible_scales():
    run = execute(_metric_domain(), DetectorContext(
        doc_id="doc", available=CAPS, values=[_value("101", "accuracy")]))
    assert run.n_candidates == 1
    assert run.findings[0].severity.value == "major"


def test_missing_prerequisite_is_not_run_not_pass():
    ctx = DetectorContext(doc_id="doc", available={"values"}, values=[_value("1.2", "SSIM")])
    run = execute(_metric_domain(), ctx)
    assert run.result == Status.not_run


@pytest.mark.parametrize("disclosed, consistent, role, core, expected", [
    (True, True, "new_evidence", True, ReuseClass.legit_reuse),
    (False, True, "background", False, ReuseClass.reporting_issue),
    (True, False, "background", False, ReuseClass.p_candidate),
    (False, False, "new_evidence", True, ReuseClass.p_strong),
])
def test_p_questions(disclosed, consistent, role, core, expected):
    q = PQuestions(disclosed=disclosed, identity_consistent=consistent, role=role, core=core)
    assert q.classify() == expected


def test_case_init_and_ledger(tmp_path):
    d = init_case(tmp_path, "c1", "10.0000/x", "agent-hosted")
    for sub in ["sources", "inbox", "findings", "logs", "report"]:
        assert (d / sub).is_dir()
    assert (d / "needs.md").exists()
    conn = open_ledger(d / "ledger.sqlite")
    tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"documents", "values", "curves", "images", "identities", "claims"} <= tables


def test_case_init_rejects_unknown_mode(tmp_path):
    with pytest.raises(ValueError):
        init_case(tmp_path, "c2", None, "deterministic")


def test_cli_smoke(tmp_path):
    r = CliRunner()
    assert r.invoke(main, ["--version"]).exit_code == 0
    out = r.invoke(main, ["parse-number", "4.2817E + 03"])
    assert out.exit_code == 0 and '"4281.7' in out.output
    out = r.invoke(main, ["detectors", "list"])
    assert "range.metric_domain.v1" in out.output
    out = r.invoke(main, ["case", "init", "c1", "--root", str(tmp_path)])
    assert out.exit_code == 0
    assert r.invoke(main, ["schema", "finding"]).exit_code == 0


def test_interval_value_types():
    from paperaudit.extract.numparse import parse_number
    lo, hi = parse_number("-39.47").interval()
    assert lo == D("-39.475") and hi == D("-39.465")
