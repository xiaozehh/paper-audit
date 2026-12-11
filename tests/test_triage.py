"""Stable ids, persistent human decisions, refuter, root causes."""

from __future__ import annotations

import pytest

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")

from fixtures_pdf import make_pdf
from test_pipeline import GROUPED

from paperaudit.llm import FakeProvider
from paperaudit.llm.tasks import Resolver, TaskStore
from paperaudit.models import Status
from paperaudit.pipeline import run_pdf
from paperaudit.review.triage import record_decision


def test_ids_decisions_roots_and_refuter(tmp_path):
    pdf = make_pdf(tmp_path / "g.pdf", [GROUPED])
    out = tmp_path / "out"
    first = run_pdf(pdf, out, evidence=False)
    again = run_pdf(pdf, out, evidence=False)
    assert [f.finding_id for f in first.findings] == [f.finding_id for f in again.findings]

    # roots: the out-of-domain column and the Average row are two causes, both favouring
    keys = sorted(r.key for r in again.roots)
    assert keys == ["Table 3 col 'Ours / BD-rate (%)'", "Table 3 row 'Average'"]
    assert {r.direction for r in again.roots} == {"favours"}

    dom = next(f for f in again.open_findings if f.detector.startswith("range.metric_domain"))
    record_decision(out, dom.finding_id, "false_positive", note="sign convention")
    fake = FakeProvider({"refute": {"contested": True,
                                    "reasons": [{"explanation": "weighted by frames"}]}},
                        name="otherfamily")
    refuter = Resolver(mode="api", store=TaskStore(out), provider=fake)
    third = run_pdf(pdf, out, evidence=False, refuter=refuter)
    dom3 = next(f for f in third.findings if f.finding_id == dom.finding_id)
    assert dom3.status == Status.explained_benign and dom3.human_review.note == "sign convention"
    assert [r.key for r in third.roots] == ["Table 3 row 'Average'"]
    avg = third.roots[0].findings[0]
    assert avg.refuter.contested and avg.refuter.model == "otherfamily"
    assert "CONTESTED" in avg.extra["flags"] and avg.extra["require_human"]
    report = (out / "report" / "REPORT.md").read_text("utf-8")
    assert "**1 favour the authors**" in report and "Human decisions applied: 1" in report
