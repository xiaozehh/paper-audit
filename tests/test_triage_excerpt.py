from __future__ import annotations

import json

from paperaudit.models import Anchor, Category, Finding, Severity, Status
from paperaudit.review.triage import _excerpt


def _f(anchors: list[Anchor]) -> Finding:
    return Finding(finding_id="F-1", doc_id="d", category=Category.numeric_inconsistency,
                   status=Status.candidate, severity=Severity.minor, detector="x",
                   anchors=anchors, observed="o", expected="e")


def test_excerpt_centres_on_quotes() -> None:
    text = "TITLE PAGE " * 400 + "As seen in Fig. 9 the\nratio reaches 0.77 at high load. " + \
        "filler " * 800 + "Later we state a value of 0.81 for the same load."
    f = _f([Anchor(doc_id="d", locator="text citing Fig. 9",
                   verbatim="As seen in Fig. 9 the ratio reaches 0.77"),
            Anchor(doc_id="d", locator="text: value", verbatim="Later we state a value of 0.81")])
    ex = _excerpt(f, text, width=1200)
    assert "0.77" in ex and "0.81" in ex and len(ex) < 1400 and "As seen in Fig. 9" in ex
    assert _excerpt(_f([Anchor(doc_id="d", locator="nowhere", verbatim="")]), text, 50).startswith(
        "TITLE")


def test_stale_tasks_are_retired(tmp_path) -> None:
    from paperaudit.llm.tasks import TaskStore

    store = TaskStore(tmp_path)
    store.tasks.mkdir(parents=True)
    for tid in ("old-1", "old-2", "cur-1"):
        (store.tasks / f"{tid}.json").write_text(json.dumps({"id": tid, "schema": {}}))
    store.answers.mkdir(parents=True)
    store.answer_path("old-2").write_text("{}")
    store.requested = {"cur-1"}
    assert store.retire_unrequested() == 1
    assert [t["id"] for t in store.pending()] == ["cur-1"]
    assert (store.tasks / "stale" / "old-1.json").exists()
