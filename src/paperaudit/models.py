"""Core data models (design.md §5)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Tier(str, Enum):
    T0 = "T0"
    T1 = "T1"
    T2 = "T2"


class Category(str, Enum):
    numeric_inconsistency = "numeric_inconsistency"
    identity_conflict = "identity_conflict"
    data_reuse = "data_reuse"
    statistical_anomaly = "statistical_anomaly"
    methodology = "methodology"
    overclaim = "overclaim"
    provenance = "provenance"
    citation = "citation"
    reproducibility = "reproducibility"
    publication_status = "publication_status"
    typo_or_formula = "typo_or_formula"
    other = "other"


class Status(str, Enum):
    candidate = "candidate"
    confirmed_inconsistency = "confirmed_inconsistency"
    explained_benign = "explained_benign"
    downgraded = "downgraded"
    insufficient_evidence = "insufficient_evidence"
    extraction_uncertain = "extraction_uncertain"
    pass_at_tested_scope = "pass_at_tested_scope"
    not_run = "not_run"


class IntentTag(str, Enum):
    """Intent-relevant dimensions (design.md §5.1). D_neg records errors against the authors."""

    D = "D"          # favours the authors' claim
    D_neg = "D-"     # goes against the authors' claim
    P = "P"          # provenance / identity misrepresentation
    G = "G"          # generation signature
    R = "R"          # recurrence
    E = "E"          # benign explanations exhausted


class Severity(str, Enum):
    info = "info"
    minor = "minor"
    major = "major"
    critical = "critical"


class DataNature(str, Enum):
    measured = "measured"
    fitted = "fitted"
    simulated = "simulated"
    cited = "cited"
    derived = "derived"
    unknown = "unknown"


class ReuseClass(str, Enum):
    """Outcome of the four P-dimension questions (design.md §5.2)."""

    legit_reuse = "legit_reuse"
    reporting_issue = "reporting_issue"
    p_candidate = "P-candidate"
    p_strong = "P-strong"


class Anchor(BaseModel):
    doc_id: str
    page: int | None = None
    bbox: tuple[float, float, float, float] | None = None
    locator: str = Field("", description="e.g. 'Table 3, row Ours, col BD-rate' or 'Fig. 4b'")
    verbatim: str = Field("", description="exact source text or raw cell string")


class Direction(BaseModel):
    favors_authors: bool | None = None
    reason: str = ""


class PQuestions(BaseModel):
    disclosed: bool | None = None
    identity_consistent: bool | None = None
    role: str | None = Field(None, description="'background' | 'control' | 'new_evidence'")
    core: bool | None = None

    def classify(self) -> ReuseClass | None:
        if self.identity_consistent is None or self.disclosed is None:
            return None
        if self.identity_consistent:
            return ReuseClass.legit_reuse if self.disclosed else ReuseClass.reporting_issue
        if self.role == "new_evidence" and self.core:
            return ReuseClass.p_strong
        return ReuseClass.p_candidate


class RefuterNote(BaseModel):
    model: str = ""
    contested: bool = False
    notes: str = ""


class HumanReview(BaseModel):
    required: bool = True
    decision: str | None = None
    reviewer: str | None = None
    note: str = ""


class Finding(BaseModel):
    finding_id: str
    root_cause_id: str | None = None
    doc_id: str
    category: Category
    status: Status = Status.candidate
    intent_tags: list[IntentTag] = Field(default_factory=list)
    severity: Severity = Severity.info
    detector: str
    anchors: list[Anchor] = Field(default_factory=list)
    observed: str
    expected: str = ""
    p_questions: PQuestions | None = None
    direction: Direction = Field(default_factory=Direction)
    benign_explanations_tried: list[str] = Field(default_factory=list)
    counterchecks: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    refuter: RefuterNote = Field(default_factory=RefuterNote)
    human_review: HumanReview = Field(default_factory=HumanReview)
    extra: dict[str, Any] = Field(default_factory=dict)


class DetectorRun(BaseModel):
    """One record of audit_run.jsonl (design.md §4 M11)."""

    run_id: str
    document_id: str
    detector_id: str
    tier: Tier
    result: Status
    n_tested: int = 0
    n_candidates: int = 0
    coverage_limit: str = ""
    duration_ms: float | None = None
    findings: list[Finding] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ExpansionEdge(BaseModel):
    from_doc: str
    to_doc: str
    trigger: str = Field(..., description="trigger id from triggers.yaml, e.g. X2")
    reason: str
    reusable_detector: str | None = None
    approved_by_human: bool = False
    outcome: str = ""
    status: str = "proposed"


class LedgerValue(BaseModel):
    """In-memory view of one ledger value, as passed to detectors."""

    value_id: str
    doc_id: str
    raw: str
    parsed: Decimal | None
    decimals: int | None = None
    unit: str | None = None
    metric: str | None = None
    method: str | None = None
    dataset: str | None = None
    is_own_method: bool | None = None
    data_nature: DataNature = DataNature.unknown
    anchor: Anchor
    extraction_status: str = "ok"
    label_source: str = "rule"          # rule | llm (an LLM proposal filled a missing label)
