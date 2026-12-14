"""Experimental-identity conflicts (UND-03, deterministic v1).

The same figure or table described with different experimental identities in different places
— its caption says 1000 km, a sentence citing it says 2000 km; the caption names one alloy,
the methods text another — is the textual side of the strongest evidence class in the case
reviews (identity conflicts). For every figure/table, identity facts are collected from its
caption and from each sentence that cites it:

- lengths/distances (number + km | m | mm | μm | nm), temperatures (°C | K),
- material / sample grades: tokens like 2195, 7075-T6, SiCp/2009Al, Ti-6Al-4V.

A conflict is reported when the caption and a citing sentence give *different* values of a
type and *no common* value (a sentence comparing two conditions usually names both). Sentences
that cite several sources are not used: their numbers cannot be assigned to one of them.
An optional ``crosslinks`` argument (two sources holding equal data, e.g. from dup.curves)
reports equal data under different identities.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from ..models import Anchor, Category, Finding, IntentTag, Severity, Status
from .text_refs import REF, _prose, _source_key

DIST = re.compile(r"(\d+(?:\.\d+)?)\s*(km|mm|μm|µm|um|nm|m)\b")
TEMP = re.compile(r"(-?\d+(?:\.\d+)?)\s*(°C|℃|K)\b")
GRADE = re.compile(r"\b(?:[A-Z][A-Za-z]{0,3}p?/)?\d{4}[A-Z]?\d?(?:-T\d+)?(?:/?[A-Z][a-z]?)?\b"
                   r"|\b[A-Z][a-z]?(?:-\d+[A-Z][a-z]?){1,3}\b")
YEAR = re.compile(r"^(19|20)\d\d$")
SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def facts(text: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {"distance": set(), "temperature": set(), "material": set()}
    for m in DIST.finditer(text):
        unit = m.group(2).replace("µ", "μ").replace("um", "μm")
        out["distance"].add(f"{float(m.group(1)):g} {unit}")
    for m in TEMP.finditer(text):
        out["temperature"].add(f"{float(m.group(1)):g} {m.group(2).replace('℃', '°C')}")
    for m in GRADE.finditer(text):
        tok = m.group(0)
        if not YEAR.match(tok):
            out["material"].add(tok)
    return out


PANEL = re.compile(r"\(([a-h])\)")


def panel_facts(caption: str) -> dict[str, dict[str, set[str]]]:
    """Facts per panel letter from '(a) … (b) …' captions."""
    parts = PANEL.split(caption or "")
    return {parts[i]: facts(parts[i + 1]) for i in range(1, len(parts) - 1, 2)}


def _citing(text: str) -> list[tuple[str, str]]:
    flat = re.sub(r"-\n(?=[a-z])", "", text).replace("\n", " ")
    out = []
    for s in SENT.split(flat):
        refs = {_source_key(m.group(1), m.group(2)) for m in REF.finditer(s)}
        if len(refs) == 1 and _prose(s):
            out.append((next(iter(refs)), s))
    return out


def _key(loc: Any) -> str:
    return ("Table " if loc.kind == "table" else "Fig. ") + str(loc.label).upper()


def _finding(doc_id: str, anchors: list[Anchor], observed: str, extra: dict[str, Any],
             severity: Severity = Severity.major) -> Finding:
    return Finding(
        finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id, category=Category.identity_conflict,
        status=Status.candidate, severity=severity, detector="identity.conflict.v1",
        anchors=anchors, observed=observed,
        expected="one figure/table describes one experimental identity everywhere",
        benign_explanations_tried=["sentences citing several sources ignored",
                                   "a sentence naming the caption's value too is not a conflict"],
        missing=["which description is right: check methods, SI and raw data"],
        intent_tags=[IntentTag.P] if extra.get("equal_data") else [], extra=extra)


def apply(doc_id: str, text: str, located: list[Any],
          crosslinks: list[tuple[str, str]] | None = None) -> list[Finding]:
    caps = {_key(loc): (loc, facts(loc.caption or "")) for loc in located
            if loc.kind in ("figure", "table")}
    out: list[Finding] = []
    for src, sent in _citing(text):
        if src not in caps:
            continue
        loc, cf = caps[src]
        sf = facts(sent)
        for typ in ("distance", "temperature", "material"):
            a, b = cf[typ], sf[typ]
            if a and b and not (a & b):
                out.append(_finding(
                    doc_id,
                    [Anchor(doc_id=doc_id, page=loc.page, locator=f"{src} caption",
                            verbatim=(loc.caption or "")[:300]),
                     Anchor(doc_id=doc_id, locator=f"text citing {src}", verbatim=sent[:300])],
                    f"{src}: caption gives {typ} {sorted(a)}, a sentence citing it gives "
                    f"{sorted(b)}", {"type": typ, "caption": sorted(a), "text": sorted(b)}))
    for l1, l2 in crosslinks or []:
        s1, p1 = (l1.split("#") + [""])[:2]
        s2, p2 = (l2.split("#") + [""])[:2]
        if s1 not in caps or s2 not in caps:
            continue
        f1 = panel_facts(caps[s1][0].caption).get(p1) or caps[s1][1]
        f2 = panel_facts(caps[s2][0].caption).get(p2) or caps[s2][1]
        s1, s2 = f"{s1}{f'({p1})' if p1 else ''}", f"{s2}{f'({p2})' if p2 else ''}"
        for typ in ("distance", "temperature", "material"):
            a, b = f1[typ], f2[typ]
            if a and b and not (a & b):
                out.append(_finding(
                    doc_id,
                    [Anchor(doc_id=doc_id, locator=f"{s1} caption", verbatim=""),
                     Anchor(doc_id=doc_id, locator=f"{s2} caption", verbatim="")],
                    f"{s1} and {s2} hold equal data but their captions give {typ} "
                    f"{sorted(a)} vs {sorted(b)}",
                    {"type": typ, "equal_data": True, s1: sorted(a), s2: sorted(b)},
                    severity=Severity.critical))
    return out
