"""Text numbers checked against the table or figure the sentence cites (DET-07, v2).

A sentence such as "… reaches 95% (Fig. 4b)" or "Table 2 shows an error of 0.31 mm" names its
source. Each number in it (≥2 significant digits, not a year, not the reference number itself)
is looked for in that source: the table's printed values, or the calibrated curve values of
that figure (x and y; 3 % relative tolerance for read-off precision). A number found nowhere
in the cited source is reported as ``insufficient_evidence`` — it may be derived (a ratio, a
percentage change) or come from text outside the extracted data; a reviewer decides.

Sources that could not be extracted are skipped (not_run), never passed.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from typing import Any

from ..models import Anchor, Category, Finding, Severity, Status
from .text_tables import _text_interval, text_numbers

REF = re.compile(r"\b(Fig(?:ure)?s?\.?|Table)\s*(S?\d+)\s*\(?([a-h])?\)?", re.IGNORECASE)
# no split after abbreviations such as "Fig." in "Fig. S2" or "et al."
SENT = re.compile(r"(?<!\bFig\.)(?<!\bFigs\.)(?<!\bEq\.)(?<!\bEqs\.)(?<!\bRef\.)(?<!\bRefs\.)"
                  r"(?<!\bal\.)(?<!\bvs\.)(?<!\bNo\.)(?<!\bSec\.)(?<=[.!?])\s+(?=[A-Z])")
CURVE_REL_TOL = Decimal("0.03")


CAPTION_START = re.compile(r"^\s*(Fig(?:ure)?\.?|Table)\s*S?\d+[a-z]?\s*[.:|]?\s", re.IGNORECASE)


# "Fig. 3 shows …" starts with a label too, but a reporting verb right after it makes it prose.
CITING_START = re.compile(r"^\s*(Fig(?:ure)?s?\.?|Tables?)\s*S?\d+[a-z]?(?:\s*\([a-h]\))?\s+"
                          r"(shows?|presents?|illustrates?|depicts?|displays?|compares?|gives?|"
                          r"lists?|summari[sz]es?|reveals?|demonstrates?|indicates?|plots?|"
                          r"reports?|provides?|contains?|is|are|was|were|and)\b", re.IGNORECASE)


def _prose(s: str) -> bool:
    """Not a caption or flattened table body: captions start with their label, table text is
    mostly numbers."""
    toks = s.split()
    nums = sum(bool(re.fullmatch(r"[-+−]?[\d.,]+(E[-+]?\d+)?%?", t, re.IGNORECASE)) for t in toks)
    caption_like = bool(CAPTION_START.match(s)) and not CITING_START.match(s)
    return not caption_like and len(toks) >= 5 and nums <= 0.3 * len(toks)


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"-\n(?=[a-z])", "", text).replace("\n", " ")
    return [s for s in SENT.split(flat) if REF.search(s) and _prose(s)]


def _source_key(kind: str, num: str) -> str:
    return ("Table " if kind.lower().startswith("tab") else "Fig. ") + num.upper()


def _pools(values: list[Any], curves: list[Any], tables: list[Any] | None = None
           ) -> dict[str, list[tuple[Decimal, bool]]]:
    """Source → values (value, from_curve). Numbers in a table's caption, headers and row keys
    (conditions such as '100 km', '10 s', an alloy grade) count as present too."""
    pools: dict[str, list[tuple[Decimal, bool]]] = {}
    for t in tables or []:
        key = re.sub(r"\s+", " ", str(t.id))
        labels = " ".join([t.caption or "", *map(str, t.columns), *(r.key for r in t.rows)])
        for _raw, v in text_numbers(labels):
            pools.setdefault(key, []).append((abs(v), False))
    for v in values:
        loc = getattr(v.anchor, "locator", "") or ""
        m = re.match(r"(Table\s*S?\d+)", loc)
        val = getattr(v, "parsed", None)
        if m and val is not None:
            pools.setdefault(re.sub(r"\s+", " ", m.group(1)), []).append((abs(val), False))
    for c in curves:
        if c.status != "ok" or not c.points:
            continue
        key = re.sub(r"^Figure", "Fig.", c.figure)
        for x, y in c.points:
            for z in (x, y):
                pools.setdefault(key, []).append((abs(Decimal(repr(z))), True))
    return pools


FURNITURE = re.compile(r"Downloaded from|doi\.org|https?://|pubs\.|Cite This", re.IGNORECASE)


def _citation_or_furniture(sentence: str, raw: str) -> bool:
    """Reference superscripts ('coupling.45,46', 'activity.24'), DOIs, page furniture."""
    if FURNITURE.search(sentence):
        return True
    for m in re.finditer(re.escape(raw), sentence):
        before = sentence[max(0, m.start() - 1):m.start()]
        after = sentence[m.end():m.end() + 1]
        if before and (before.isalpha() or before in ".)") and after in ("", ",", " ", "−", "-"):
            return True        # glued to the preceding word/period: a citation number
        if before == "/" or sentence[max(0, m.start() - 3):m.start()] == "10.":
            return True
    return False


def _found(raw: str, value: Decimal, pool: list[tuple[Decimal, bool]]) -> bool:
    lo, hi = _text_interval(raw, value)
    v = abs(value)
    for p, from_curve in pool:
        if lo <= p <= hi:
            return True
        if from_curve and v and abs(p - v) <= CURVE_REL_TOL * v:
            return True
    return False


def apply(doc_id: str, text: str, values: list[Any], curves: list[Any],
          tables: list[Any] | None = None) -> list[Finding]:
    pools = _pools(values, curves, tables)
    out: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for s in _sentences(text):
        refs = {_source_key(m.group(1), m.group(2)) for m in REF.finditer(s)}
        ref_nums = {m.group(2) for m in REF.finditer(s)}
        avail = [r for r in refs if pools.get(r)]
        if not avail:
            continue
        pool = [p for r in avail for p in pools[r]]
        for raw, value in text_numbers(s):
            if raw in ref_nums or (raw, s[:60]) in seen or _citation_or_furniture(s, raw):
                continue
            seen.add((raw, s[:60]))
            if _found(raw, value, pool):
                continue
            out.append(Finding(
                finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id,
                category=Category.numeric_inconsistency, status=Status.insufficient_evidence,
                severity=Severity.minor, detector="consistency.text_vs_source.v1",
                anchors=[Anchor(doc_id=doc_id, locator=f"text citing {', '.join(sorted(avail))}",
                                verbatim=s[:300])],
                observed=(f"text states {raw} citing {', '.join(sorted(avail))}; no value of "
                          "that source matches (tables: printed precision; curves: ±3 %)"),
                expected="a number attributed to a table or figure appears in it",
                benign_explanations_tried=["rounding of the text number",
                                           "curve read-off precision (±3 %)"],
                missing=["is it derived (ratio, % change, difference) or from another panel?",
                         "check against the page render"],
                extra={"sources": sorted(avail), "number": raw},
            ))
    return out
