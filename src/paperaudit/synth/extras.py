"""Report add-ons: DOI validation (ACQ-07), raw-data request draft (SYN-05), ledger CSV export
(LED-03) and hidden-instruction detection in paper text (LLM-05)."""

from __future__ import annotations

import csv
import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from ..models import Anchor, Category, Finding, Severity, Status

DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>|\]]+", re.IGNORECASE)


# ── ACQ-07: every DOI in a report must come from a fetched document or metadata cache ──

def known_dois(*sources: str | Path) -> set[str]:
    """DOIs that occur in fetched material: paper text (str), cached responses (directories)."""
    out: set[str] = set()
    for s in sources:
        if isinstance(s, Path):
            texts = ([q.read_text("utf-8", "ignore") for q in s.rglob("*") if q.is_file()
                      and q.suffix in (".json", ".txt", ".md", ".yaml", ".jsonl")]
                     if s.is_dir() else [])
        else:
            texts = [s]
        for t in texts:
            out |= {d.rstrip(".,;)").lower() for d in DOI.findall(t)}
    return out


def unknown_dois(report_text: str, known: set[str]) -> list[str]:
    return sorted({d.rstrip(".,;)").lower() for d in DOI.findall(report_text)} - known)


# ── SYN-05: a polite, checkable request for raw data (draft only, never sent) ──

ACCUSATORY = re.compile(r"\b(fraud|fabricat|falsif|misconduct|manipulat|cheat|fake)\w*",
                        re.IGNORECASE)


def data_request(findings: list[dict[str, Any]], title: str | None = None) -> str:
    items = [f for f in findings if f.get("status") in
             ("candidate", "confirmed_inconsistency", "insufficient_evidence")]
    lines = [f"Subject: Question about the data in \"{title or 'your paper'}\"", "",
             "Dear authors,", "",
             ("While reading your paper I tried to reproduce some of the reported numbers and "
              "could not reconcile a few of them. I may well have misread something, so I would "
              "be grateful for your help with the points below."), ""]
    for i, f in enumerate(items, 1):
        where = "; ".join(a.get("locator", "") for a in f.get("anchors", []))[:200]
        ask = "; ".join(f.get("missing", [])[:2])
        obs = ACCUSATORY.sub("[…]", str(f.get("observed", "")))
        lines += [f"{i}. {where}: {obs}", f"   Could you share {ask or 'the underlying data'}?", ""]
    lines += [("If the raw data files (and the analysis scripts) behind these results are "
               "available, they would let me check this directly."), "", "Kind regards,", ""]
    return "\n".join(lines)


# ── LED-03: ledger tables as CSV ──

def export_ledger_csv(ledger: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    with sqlite3.connect(ledger) as conn:
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            cur = conn.execute(f'SELECT * FROM "{name}"')
            path = out_dir / f"{name}.csv"
            with path.open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow([d[0] for d in cur.description])
                w.writerows(cur)
            written.append(path)
    return written


# ── LLM-05: instructions aimed at reviewers or AI tools hidden in the paper ──

HIDDEN = re.compile(
    r"(ignore (all |any )?(previous|prior|above) instructions|as an? (ai|language model)|"
    r"(llm|ai|language model|chatgpt|reviewer)s?,? (please )?(should|must|give|rate|recommend|"
    r"only output|output only)|give (a )?positive review|recommend accept(ance)?|"
    r"do not (mention|highlight) (any )?(weakness|negative))", re.IGNORECASE)


def hidden_instructions(doc_id: str, text: str) -> list[Finding]:
    out = []
    for m in HIDDEN.finditer(text):
        s = max(0, m.start() - 120)
        out.append(Finding(
            finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id, category=Category.other,
            status=Status.candidate, severity=Severity.major,
            detector="text.hidden_instructions.v1",
            anchors=[Anchor(doc_id=doc_id, locator="text", verbatim=text[s:m.end() + 120])],
            observed=f"text addressed to reviewers/AI tools: “{m.group(0)}”",
            expected="a paper does not instruct its reviewers or AI tools",
            benign_explanations_tried=[], missing=[("is the text visible on the page (font "
                                                    "colour/size)? check the render")],
            extra={"match": m.group(0)}))
    return out


def stop_reasons(edges_path: Path, clean_streak: int = 5) -> list[str]:
    """INV-05 stop rules from expansion_edge.jsonl outcomes."""
    if not edges_path.exists():
        return []
    edges = [json.loads(x) for x in edges_path.read_text("utf-8").splitlines() if x.strip()]
    outcomes = [str(e.get("outcome", "")) for e in edges]
    reasons = []
    tail = outcomes[-clean_streak:]
    if len(tail) == clean_streak and all(o.startswith("clean") for o in tail):
        reasons.append(f"last {clean_streak} expanded papers were clean")
    if edges and all(o in ("needs_file", "not_found") for o in outcomes[-3:]):
        reasons.append("the last papers could not be obtained: only raw data / files can "
                       "answer the open questions")
    return reasons
