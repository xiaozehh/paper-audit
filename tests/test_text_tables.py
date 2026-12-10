"""consistency.text_vs_tables on synthetic findings, values and claims."""

from __future__ import annotations

from decimal import Decimal

from paperaudit.detectors import text_tables
from paperaudit.models import Anchor, Category, Finding, IntentTag, LedgerValue, Severity, Status
from paperaudit.understand import ClaimCard

TEXT = ("Abstract: The proposed coder reduces the rate by 63% and raises quality by 1.42 dB "
        "on average. Sequences were recorded in 2021.\n1. Introduction\n...")


def derived(printed: str, lo: str, hi: str) -> Finding:
    return Finding(finding_id="F1", doc_id="D", category=Category.numeric_inconsistency,
                   detector="recompute.derived.v1", severity=Severity.major,
                   intent_tags=[IntentTag.D_neg], observed=f"mean reported as {printed}",
                   anchors=[Anchor(doc_id="D", page=1, locator="Table 1", verbatim=printed)],
                   extra={"recomputed": [lo, hi]})


def value(raw: str) -> LedgerValue:
    return LedgerValue(value_id=f"D:Table 1:r0c{raw}", doc_id="D", raw=raw,
                       parsed=Decimal(raw), anchor=Anchor(doc_id="D", page=1, locator="x",
                                                          verbatim=raw))


def test_text_agreeing_with_recomputation_marks_misprint():
    f_rate = derived("-41.20", "-63.375", "-63.365")     # text 63% = truncated |−63.37|
    f_other = derived("2.10", "2.495", "2.505")          # text says nothing about 2.5
    text_tables.apply("D", TEXT, [], [f_rate, f_other])
    assert "text_agrees_with_recomputation" in f_rate.extra["flags"]
    assert f_rate.severity == Severity.minor and f_rate.intent_tags == []
    assert "flags" not in f_other.extra and f_other.severity == Severity.major


def test_claim_numbers_must_be_traceable():
    card = ClaimCard.model_validate({"claims": [
        {"statement": "rate", "quote": "reduces the rate by 63% and raises quality by 1.42 dB"},
        {"statement": "speed", "quote": "decodes 4.75 times faster"}]})
    out = text_tables.apply("D", TEXT, [value("1.42")], [derived("-41.20", "-63.375", "-63.365")],
                            card)
    assert [f.observed.split(";")[0] for f in out] == ["claim states 4.75"]
    assert out[0].status == Status.insufficient_evidence
