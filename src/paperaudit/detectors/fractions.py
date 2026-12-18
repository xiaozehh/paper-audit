"""Bounded-ratio check in text: a quantity written as A/(A + B) (a share of a total) lies in
[0, 1] (or 0–100 %). A sentence that defines such a ratio and states a value above the bound
reports an impossible number — or a mislabelled ratio (A/B was meant). Deterministic."""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

from ..models import Anchor, Category, Finding, Severity, Status
from .text_tables import text_numbers

SHARE = re.compile(r"(?P<a>[A-Za-z*][\w*+\-]{0,12})\s*/\s*\(\s*(?P=a)\s*\+\s*[\w*+\-]{1,12}\s*\)")
# no split after abbreviations such as "Fig." in "Fig. S2" or "et al."
SENT = re.compile(r"(?<!\bFig\.)(?<!\bFigs\.)(?<!\bEq\.)(?<!\bEqs\.)(?<!\bRef\.)(?<!\bRefs\.)"
                  r"(?<!\bal\.)(?<!\bvs\.)(?<!\bNo\.)(?<!\bSec\.)(?<=[.!?])\s+(?=[A-Z])")


def apply(doc_id: str, text: str) -> list[Finding]:
    flat = re.sub(r"-\n(?=[a-z])", "", text).replace("\n", " ")
    out = []
    for s in SENT.split(flat):
        m = SHARE.search(s)
        if not m:
            continue
        # stop at the end of the clause: a period followed by a citation superscript ("coupling.45")
        tail = re.split(r"(?<=[A-Za-z)])[.;](?=\s|\d|$)|;", s[m.end():])[0]
        for raw, value in text_numbers(tail):
            percent = tail[tail.find(raw) + len(raw):].lstrip().startswith("%")
            bound = Decimal(100) if percent else Decimal(1)
            if value > bound:
                out.append(Finding(
                    finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id,
                    category=Category.numeric_inconsistency,
                    status=Status.confirmed_inconsistency, severity=Severity.major,
                    detector="text.bounded_ratio.v1",
                    anchors=[Anchor(doc_id=doc_id, locator="text", verbatim=s[:300])],
                    observed=f"{m.group(0)} is stated as {raw}{'%' if percent else ''}",
                    expected=f"a share {m.group(0)} lies between 0 and {bound}",
                    benign_explanations_tried=["percent vs fraction"],
                    missing=["was a different ratio (e.g. A/B) meant? check the SI figure"],
                    extra={"ratio": m.group(0), "value": raw}))
    return out
