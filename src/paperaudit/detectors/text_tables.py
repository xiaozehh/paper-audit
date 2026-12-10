"""consistency.text_vs_tables (task DET-07, v1) — numbers in the text against the tables.

Runs after the T0 detectors, because it uses their recomputations.

1. **Text agrees with a recomputation.** When the abstract or conclusion states a number that
   equals a recomputed summary (e.g. the mean of a table's rows) while the table prints a
   different summary, the misprint is in the table and the authors' stated result is the
   correct one. That is evidence for a benign cause; it is added to the summary finding as a
   benign explanation and the finding drops to minor (never removed).
2. **Claim number found nowhere.** With a claim card (LLM proposal), each number in a quoted
   claim is looked up among the table values and recomputed summaries (absolute values,
   allowing rounding or truncation of the text number). Numbers found nowhere become a
   finding for review (status insufficient_evidence: text numbers often refer to things that
   are not in a table).
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from typing import Any

from ..extract.numparse import find_numbers
from ..models import Anchor, Category, Finding, Severity, Status

ABSTRACT = re.compile(r"\babstract\b", re.IGNORECASE)
CONCLUSION = re.compile(r"^\s*(\d+\.?\s*)?conclusions?\b", re.IGNORECASE | re.MULTILINE)


def _text_interval(raw: str, value: Decimal) -> tuple[Decimal, Decimal]:
    """Interval of |value| allowing rounding or truncation of the printed text number."""
    s = raw.replace(",", "")
    decimals = len(s.split(".")[1].rstrip("%").strip()) if "." in s else 0
    u = Decimal(10) ** -decimals
    v = abs(value)
    return (v - u / 2, v + u)


def _hit(iv: tuple[Decimal, Decimal], lo: Decimal, hi: Decimal) -> bool:
    a, b = sorted((abs(lo), abs(hi)))
    return not (iv[1] < a or b < iv[0])


def text_numbers(text: str) -> list[tuple[str, Decimal]]:
    out = []
    for pn in find_numbers(text):
        if pn.value is None or pn.status != "ok":
            continue
        digits = len(re.sub(r"\D", "", pn.raw).lstrip("0"))
        if digits >= 2 and not (1900 <= abs(pn.value) <= 2100 and "." not in pn.raw):
            out.append((pn.raw, pn.value))
    return out


def summary_sections(doc_text: str) -> str:
    a = ABSTRACT.search(doc_text)
    abstract = doc_text[a.start():a.start() + 2500] if a else doc_text[:2500]
    c = CONCLUSION.search(doc_text)
    conclusion = doc_text[c.start():c.start() + 3000] if c else ""
    return abstract + "\n" + conclusion


def apply(doc_id: str, doc_text: str, values: list[Any], findings: list[Finding],
          claim_card: Any = None) -> list[Finding]:
    """Annotate summary findings and return new claim-number findings."""
    nums = text_numbers(summary_sections(doc_text))
    for f in findings:
        if not f.detector.startswith("recompute.derived") or "recomputed" not in f.extra:
            continue
        lo, hi = (Decimal(x) for x in f.extra["recomputed"])
        printed = re.search(r"reported as (\S+)", f.observed)
        pv = Decimal(printed.group(1).replace("−", "-")) if printed else None
        for raw, v in nums:
            iv = _text_interval(raw, v)
            if _hit(iv, lo, hi) and (pv is None or not _hit(iv, pv, pv)):
                f.benign_explanations_tried.append(
                    f"the text states {raw}, which equals the recomputed value, not the printed "
                    "one: the printed summary is probably a typesetting/copying error")
                f.extra.setdefault("flags", []).append("text_agrees_with_recomputation")
                if f.severity in (Severity.major, Severity.critical):
                    f.severity = Severity.minor
                f.intent_tags = []
                break

    out: list[Finding] = []
    if claim_card is None:
        return out
    pool: list[tuple[Decimal, Decimal]] = []
    for v in values:
        if v.parsed is not None:
            pool.append((v.parsed, v.parsed))
    for f in findings:
        if "recomputed" in f.extra:
            lo, hi = (Decimal(x) for x in f.extra["recomputed"])
            pool.append((lo, hi))
    for claim in claim_card.claims:
        for raw, v in text_numbers(claim.quote):
            iv = _text_interval(raw, v)
            if any(_hit(iv, lo, hi) for lo, hi in pool):
                continue
            out.append(Finding(
                finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id,
                category=Category.numeric_inconsistency, status=Status.insufficient_evidence,
                severity=Severity.minor, detector="consistency.text_vs_tables.v1",
                anchors=[Anchor(doc_id=doc_id, locator="claim: " + claim.statement[:80],
                                verbatim=claim.quote)],
                observed=f"claim states {raw}; no table value or recomputed summary matches",
                expected="a stated result traceable to a table or figure",
                benign_explanations_tried=["rounding or truncation of the text number",
                                           "absolute value (reductions stated as positive)"],
                missing=["is the number from a figure, another paper, or a derived quantity?"],
                extra={"supports_claims": [claim.statement], "core": claim.core},
            ))
    return out
