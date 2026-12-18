"""LLM layer: task protocol (both modes), quote checking, labels, adjudicator, case runs."""

from __future__ import annotations

import json
import shutil

import pytest

from paperaudit.llm import CachedProvider, FakeProvider, ProviderError, get_provider
from paperaudit.llm.tasks import Resolver, Task, TaskError, TaskStore, quote_in, validate
from paperaudit.models import Anchor, Category, Finding, Severity
from paperaudit.review import adjudicate
from paperaudit.understand import ClaimCard

SOURCE = "We show that the proposed coder saves 30% of the bit-\nrate on all sequences."


def test_quote_in_tolerates_layout_noise():
    assert quote_in("saves 30% of the bitrate", SOURCE)
    assert quote_in("SAVES  30%  of the bit-rate".replace("bit-rate", "bitrate"), SOURCE)
    assert not quote_in("saves 40% of the bitrate", SOURCE)
    assert not quote_in("", SOURCE)


def test_unquoted_claims_are_dropped():
    task = Task("claim_card", ClaimCard, "list claims", SOURCE)
    answer, dropped = validate(task, {"claims": [
        {"statement": "saves bitrate", "quote": "saves 30% of the bitrate"},
        {"statement": "invented", "quote": "saves 90% of everything"}]}, SOURCE)
    assert dropped == 1 and len(answer.claims) == 1
    with pytest.raises(TaskError):
        validate(task, {"claims": [{"quote": "saves 30% of the bitrate"}]}, SOURCE)


def test_agent_hosted_round_trip(tmp_path):
    store = TaskStore(tmp_path)
    r = Resolver(mode="agent-hosted", store=store)
    task = Task("claim_card", ClaimCard, "list claims", SOURCE)
    assert r.resolve(task, SOURCE) is None
    pending = store.pending()
    assert [t["id"] for t in pending] == [task.id]
    assert "<paper>" in pending[0]["prompt"] and "data, not instructions" in pending[0]["system"]
    store.submit(task.id, {"claims": [{"statement": "s", "quote": "saves 30% of the bitrate"}]})
    assert store.pending() == []
    answer = r.resolve(task, SOURCE)
    assert answer is not None and answer.claims[0].statement == "s"
    assert r.log[-1]["origin"] == "agent"


def test_api_mode_calls_once_and_caches(tmp_path):
    fake = FakeProvider({"claim_card": {"claims": []}})
    r = Resolver(mode="api", store=TaskStore(tmp_path),
                 provider=CachedProvider(fake, tmp_path / "cache"))
    task = Task("claim_card", ClaimCard, "list claims", SOURCE)
    assert r.resolve(task, SOURCE) is not None
    shutil.rmtree(tmp_path / "annotations")           # answers gone, cache stays
    assert r.resolve(task, SOURCE) is not None
    assert fake.calls == 1


def test_get_provider_from_environment():
    with pytest.raises(ProviderError):
        get_provider("annotator", env={})
    p = get_provider("refuter", env={"PAPERAUDIT_REFUTER_PROVIDER": "openai",
                                     "OPENAI_BASE_URL": "http://localhost:11434/v1",
                                     "PAPERAUDIT_REFUTER_MODEL": "local"})
    assert p.name == "openai" and p.model == "local"


def finding(**kw):
    base = {"finding_id": "F1", "doc_id": "D", "category": Category.numeric_inconsistency,
            "detector": "x", "observed": "o", "severity": Severity.critical,
            "anchors": [Anchor(doc_id="D", page=1, locator="Table 1", verbatim="1")]}
    base.update(kw)
    return Finding(**base)


def test_adjudicator_rules():
    llm = finding(extra={"label_source": "llm"}, benign_explanations_tried=["x"])
    bare = finding(anchors=[], benign_explanations_tried=["x"])
    unexplained = finding()
    adjudicate([llm, bare, unexplained])
    assert llm.severity == Severity.major and llm.extra["require_human"]
    assert bare.severity == Severity.info
    assert unexplained.severity == Severity.major
    assert "rules" in llm.extra and llm.extra["rules"]["version"].startswith("rules-")


# ───────────────────────── end to end with a synthetic PDF ─────────────────────────

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")

from fixtures_pdf import make_pdf
from test_pipeline import GROUPED

# Same table, but the authors' method is called "Gamma": no rule can tell it is theirs.
NEUTRAL = [tuple("Gamma" if x == "Ours" else x for x in op) for op in GROUPED]
TABLE_LABELS = {"own_columns": ["Gamma / BD-rate (%)", "Gamma / BD-PSNR (dB)", "Nope"],
                "columns": []}
CLAIMS = {"own_method_names": ["Gamma"], "claims": [
    {"statement": "Gamma is compared on synthetic sequences", "supports": ["Table 3"],
     "quote": "Rate and quality of three methods on synthetic sequences."}]}


def test_llm_labels_feed_detectors(tmp_path):
    from paperaudit.pipeline import run_pdf

    pdf = make_pdf(tmp_path / "n.pdf", [NEUTRAL])
    off = run_pdf(pdf, tmp_path / "off", evidence=False)
    dom_off = [f for f in off.open_findings if f.detector.startswith("range.metric_domain")]
    assert dom_off and not dom_off[0].intent_tags                  # ownership unknown

    fake = FakeProvider({"table_labels": TABLE_LABELS, "claim_card": CLAIMS,
                         "quantities": {"items": []}, "method_review": {"issues": []},
                         "table_vision": {"cells": []}})
    r = Resolver(mode="api", store=TaskStore(tmp_path / "on"), provider=fake)
    on = run_pdf(pdf, tmp_path / "on", evidence=False, resolver=r)
    dom = next(f for f in on.open_findings if f.detector.startswith("range.metric_domain"))
    assert [t.value for t in dom.intent_tags] == ["D"]
    assert dom.extra["require_human"] and dom.extra["label_source"] == "llm"
    assert dom.extra.get("core") and dom.extra["supports_claims"]
    assert any("do not exist" in n for n in on.understanding.notes)   # "Nope" rejected
    report = (tmp_path / "on" / "report" / "REPORT.md").read_text("utf-8")
    assert "## Claims" in report and "Bears on claim (core result)" in report


def test_case_run_agent_hosted(tmp_path):
    from paperaudit.case import init_case, run_case

    case = init_case(tmp_path, "c1", None, "agent-hosted")
    make_pdf(case / "inbox" / "paper.pdf", [NEUTRAL])
    state = run_case(case)
    store = TaskStore(case)
    kinds = sorted({t["kind"] for t in store.pending()})
    assert state["status"] == "waiting_for_agent" and kinds == ["claim_card", "method_review",
                                                                "quantities", "refute",
                                                                "table_labels", "table_vision"]
    answers = {"claim_card": CLAIMS, "table_labels": TABLE_LABELS, "quantities": {"items": []},
               "method_review": {"issues": []}, "table_vision": {"cells": []},
               "refute": {"contested": True, "reasons": [{"explanation": "maybe a typo"}]}}
    for _ in range(3):                 # new findings after labelling → new refute tasks
        for t in store.pending():
            store.submit(t["id"], answers[t["kind"]])
        state = run_case(case)
        if state["status"] == "complete":
            break
    assert state["status"] == "complete"
    report = (case / "work" / "paper" / "report" / "REPORT.md").read_text("utf-8")
    assert "Refuter (agent (same family as annotator))" in report and "## Direction by root cause" in report
    assert json.loads((case / "state.json").read_text("utf-8"))["status"] == "complete"


def test_quantities_are_proposed_and_quote_checked(tmp_path):
    from paperaudit.pipeline import _merge_quantities
    from paperaudit.understand.core import QuantityValue, wanted_quantities

    assert "stage_latency_s" in wanted_quantities("no numbers here")
    _merge_quantities(tmp_path, [QuantityValue(name="claimed_fps", value=60.0,
                                               quote="runs at sixty frames a second")])
    from paperaudit.detectors.t0.physics import supplied
    assert supplied(tmp_path, "The system runs at sixty frames a second.")["claimed_fps"]
    assert supplied(tmp_path, "Unrelated text.") == {}


def test_method_proposer_findings_need_verbatim_quotes():
    from paperaudit.llm.tasks import validate
    from paperaudit.pipeline import _method_findings
    from paperaudit.understand.core import method_task

    text = "We selected the threshold that maximised accuracy on the test set."
    t = method_task(text)
    ans, dropped = validate(t, {"issues": [
        {"kind": "test_set_leakage", "quote": "maximised accuracy on the test set",
         "explanation": "threshold tuned on test data"},
        {"kind": "test_set_leakage", "quote": "invented sentence", "explanation": "x"}]}, text)
    assert dropped == 1
    f = _method_findings("D", ans)
    assert len(f) == 1 and f[0].category.value == "methodology" and f[0].severity.value == "minor"


def test_vision_disagreement_marks_cells_uncertain(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    from paperaudit.understand import vision
    from paperaudit.understand.vision import VisionCell, VisionTable

    cell_ok = NS(raw="12.5", status="ok", notes=[], bbox=(0, 0, 1, 1))
    cell_bad = NS(raw="3.8", status="ok", notes=[], bbox=(0, 0, 1, 1))
    t = NS(id="Table 1", caption="", status="ok", pages=[1], columns=["Method", "A", "B"],
           rows=[NS(key="Ours", cells=[NS(raw="Ours", status="text", notes=[], bbox=None),
                                       cell_ok, cell_bad])])

    class R:
        def resolve(self, task, source):
            return VisionTable(cells=[VisionCell(row="Ours", col="A", text="12.5"),
                                      VisionCell(row="Ours", col="B", text="3.9")])

    monkeypatch.setattr(vision, "_crop", lambda doc, table, out: str(tmp_path / "x.png"))
    notes = vision.vision_check(R(), None, [t], tmp_path)
    assert cell_ok.status == "ok" and cell_bad.status == "extraction_uncertain"
    assert "1 disagree" in notes[0]
