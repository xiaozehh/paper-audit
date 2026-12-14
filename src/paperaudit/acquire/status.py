"""Publication status as findings (ACQ-03 / DET-11).

Crossref's ``updated-by`` relations (retractions, corrections, expressions of concern, including
those Crossref imports from Retraction Watch) become ``publication_status`` findings. They are
context for the reviewer, not misconduct signals: a correction may already explain a finding.
"""

from __future__ import annotations

import uuid

from ..models import Anchor, Category, Finding, Severity, Status
from .metadata import Work

SEVERITY = {"retraction": Severity.critical, "expression_of_concern": Severity.major,
            "removal": Severity.critical, "withdrawal": Severity.major}


def status_findings(doc_id: str, work: Work) -> list[Finding]:
    out = []
    for u in work.updates:
        out.append(Finding(
            finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id,
            category=Category.publication_status, status=Status.candidate,
            severity=SEVERITY.get(u.type, Severity.info), detector="meta.publication_status.v1",
            anchors=[Anchor(doc_id=doc_id, locator=f"Crossref updated-by: {u.doi or '?'}",
                            verbatim=u.label or u.type)],
            observed=f"{u.type} notice {u.doi or ''} ({u.date or 'undated'}) for {work.doi}",
            expected="—", benign_explanations_tried=[],
            missing=["read the notice: does it already explain or correct a finding?"],
            extra={"update": u.model_dump()}))
    return out
