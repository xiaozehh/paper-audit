"""Refuter, human triage and root causes (tasks REV-02, REV-04, SYN-01, SYN-02).

* **Stable ids.** A finding's id is a hash of its detector, anchors and observation, so a human
  decision made on one run applies to the same finding on the next.
* **Refuter.** A model — ideally of another family than the annotator — looks for a benign
  explanation of each open finding. It can only mark the finding CONTESTED with reasons (quotes
  must be in the paper); it cannot remove or downgrade it. A refuter of the same family, or the
  agent-hosted agent refuting its own annotations, is recorded as such.
* **Triage.** Decisions (confirmed / false_positive / needs_raw_data / note) are appended to
  ``review_decision.jsonl`` and re-applied on every run.
* **Root causes.** Findings from one source (same table row or column, same figure, same pair
  of papers) are grouped; direction is counted per root cause, not per finding, so one
  misprinted row does not count five times.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..llm.tasks import Resolver, Task
from ..models import Finding, IntentTag, Status

DECISIONS = {"confirmed": Status.confirmed_inconsistency, "false_positive": Status.explained_benign,
             "needs_raw_data": Status.insufficient_evidence, "note": None}


# ───────────────────────────── stable ids ─────────────────────────────

def stable_id(f: Finding) -> str:
    key = "|".join([f.detector, *(a.locator for a in f.anchors), f.observed])
    return "F-" + hashlib.sha1(key.encode()).hexdigest()[:8]


def assign_ids(findings: list[Finding]) -> None:
    seen: Counter[str] = Counter()
    for f in findings:
        fid = stable_id(f)
        seen[fid] += 1
        f.finding_id = fid if seen[fid] == 1 else f"{fid}-{seen[fid]}"


# ───────────────────────────── refuter ─────────────────────────────

class Reason(BaseModel):
    explanation: str
    quote: str = Field("", description="verbatim support from the paper, if any")


class Refutation(BaseModel):
    contested: bool = Field(description="true if a benign explanation is plausible")
    reasons: list[Reason] = Field(default_factory=list)


def refute_task(f: Finding, excerpt: str) -> Task:
    where = "; ".join(a.locator for a in f.anchors)
    return Task(
        kind="refute", answer_model=Refutation, meta={"finding": f.finding_id},
        context=f"FINDING ({f.detector}) at {where}\nobserved: {f.observed}\n"
                f"expected: {f.expected}\nalready considered: "
                f"{'; '.join(f.benign_explanations_tried) or 'none'}\n\nPAPER EXCERPT\n{excerpt}",
        instructions=("You are the refuter. Look for an innocent explanation of this finding "
                      "(extraction error, different definition, weighted average, different "
                      "setting, typo that does not change conclusions). Set contested=true only "
                      "if one is plausible; give reasons, quoting the paper where possible. You "
                      "cannot dismiss the finding; a human decides."))


def _find(text: str, quote: str) -> int:
    """Position of ``quote`` in ``text``, ignoring whitespace differences (line breaks)."""
    if not quote:
        return -1
    i = text.find(quote)
    if i >= 0:
        return i
    words = quote.split()[:8]
    if len(words) < 3:
        return -1
    m = re.search(r"\s+".join(re.escape(w) for w in words), text)
    return m.start() if m else -1


def _excerpt(f: Finding, text: str, width: int = 2500) -> str:
    """The passages the finding is about: one window per anchor, centred on its verbatim quote,
    else on the table/figure label in its locator; the start of the paper only as a last resort."""
    spots: list[int] = []
    for a in f.anchors:
        i = _find(text, (a.verbatim or "").strip())
        if i < 0:
            m = re.search(r"((?:Table|Fig\.?|Figure)\s*S?\d+)", a.locator)
            i = text.find(m.group(1)) if m else -1
        if i >= 0 and all(abs(i - j) > width // 2 for j in spots):
            spots.append(i)
    if not spots:
        return text[:width]
    w = max(width // len(spots), 600)
    return "\n[…]\n".join(text[max(0, i - w // 4): i + w - w // 4] for i in sorted(spots))


def refute(findings: list[Finding], resolver: Resolver, doc_text: str,
           annotator_family: str | None) -> int:
    """Ask the refuter about every open finding; returns how many are still pending."""
    pending = 0
    family = resolver.provider.name if resolver.provider else "agent"
    for f in findings:
        if f.status not in (Status.candidate, Status.insufficient_evidence):
            continue
        source = _excerpt(f, doc_text)
        ans = resolver.resolve(refute_task(f, source), doc_text)
        if ans is None:
            pending += 1
            continue
        assert isinstance(ans, Refutation)
        same = annotator_family is not None and family == annotator_family
        f.refuter.model = family + (" (same family as annotator)" if same else "")
        f.refuter.contested = ans.contested
        f.refuter.notes = " | ".join(r.explanation + (f" — “{r.quote}”" if r.quote else "")
                                     for r in ans.reasons)
    return pending


# ───────────────────────────── triage ─────────────────────────────

def record_decision(out_dir: Path, finding_id: str, decision: str, note: str = "",
                    reviewer: str = "user") -> Path:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {sorted(DECISIONS)}")
    path = out_dir / "review_decision.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"finding": finding_id, "decision": decision, "note": note,
                             "reviewer": reviewer, "at": datetime.now(UTC).isoformat()},
                            ensure_ascii=False) + "\n")
    return path


def apply_decisions(out_dir: Path, findings: list[Finding]) -> int:
    path = out_dir / "review_decision.jsonl"
    if not path.exists():
        return 0
    latest: dict[str, dict[str, str]] = {}
    for line in path.read_text("utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            latest[d["finding"]] = d
    n = 0
    for f in findings:
        d = latest.get(f.finding_id)
        if d is None:
            continue
        f.human_review.decision = d["decision"]
        f.human_review.reviewer = d.get("reviewer")
        f.human_review.note = d.get("note", "")
        status = DECISIONS.get(d["decision"])
        if status is not None:
            f.status = status
        n += 1
    return n


# ───────────────────────────── root causes ─────────────────────────────

@dataclass
class RootCause:
    key: str
    findings: list[Finding] = field(default_factory=list)

    @property
    def direction(self) -> Literal["favours", "against", "mixed", "unknown"]:
        tags = {t for f in self.findings for t in f.intent_tags}
        d, dn = IntentTag.D in tags, IntentTag.D_neg in tags
        return "mixed" if d and dn else "favours" if d else "against" if dn else "unknown"

    @property
    def benign_evidence(self) -> bool:
        return any("text_agrees_with_recomputation" in f.extra.get("flags", [])
                   for f in self.findings)


def root_key(f: Finding) -> str:
    if "papers" in f.extra:
        return f"papers {' & '.join(f.extra['papers'])}"
    a = f.anchors[0] if f.anchors else None
    if a is None:
        return f.finding_id
    m = re.match(r"(.+?), row '(.*?)', col '(.*?)'$", a.locator)
    if m:
        table, row, col = m.groups()
        if f.detector.startswith("recompute.derived"):
            return f"{table} row {row!r}"            # one summary row, one cause
        if f.detector.startswith("range.metric_domain"):
            return f"{table} col {col!r}"            # one column, one convention
        return f"{table} row {row!r}"
    m = re.match(r"((?:Table|Fig\.?|Figure)\s*\S+?),", a.locator)
    return m.group(1) if m else a.locator


def root_causes(findings: list[Finding]) -> list[RootCause]:
    groups: dict[str, RootCause] = {}
    for f in findings:
        if f.status in (Status.explained_benign, Status.not_run, Status.pass_at_tested_scope):
            continue
        k = root_key(f)
        groups.setdefault(k, RootCause(k)).findings.append(f)
    for rc in groups.values():
        for f in rc.findings:
            f.extra["root_cause"] = rc.key
    return sorted(groups.values(), key=lambda r: (-len(r.findings), r.key))


def direction_summary(roots: list[RootCause]) -> dict[str, int]:
    c = Counter(r.direction for r in roots)
    return {k: c.get(k, 0) for k in ("favours", "against", "mixed", "unknown")} | {
        "benign_evidence": sum(r.benign_evidence for r in roots)}
