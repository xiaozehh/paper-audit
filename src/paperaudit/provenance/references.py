"""Reference list and citation markers (task PRV-01).

Only numbered styles ("[12]" or "12." at the start of an entry) are handled for now; author-year
styles are reported as unsupported rather than guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..extract.layout import DocumentLayout
from ..extract.tables import Table

DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+", re.IGNORECASE)
HEADING_RE = re.compile(r"^\s*(\d+\.?\s*)?(references|bibliography|literature cited)\s*$",
                        re.IGNORECASE)
ENTRY_RE = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})\.)\s+(.*)")
MARKER_RE = re.compile(r"\[(\d{1,3}(?:\s*[,–\-]\s*\d{1,3})*)\]")


@dataclass
class RefEntry:
    number: str
    text: str
    doi: str | None = None
    year: str | None = None

    @property
    def first_words(self) -> str:
        return " ".join(self.text.split()[:12])


@dataclass
class ReferenceList:
    entries: dict[str, RefEntry] = field(default_factory=dict)
    style: str = "none"                  # numbered | unsupported | none
    notes: list[str] = field(default_factory=list)


def parse_references(layout: DocumentLayout) -> ReferenceList:
    lines = [ln.text for p in layout.pages for ln in p.lines]
    start = next((i for i, t in enumerate(lines) if HEADING_RE.match(t)), None)
    out = ReferenceList()
    if start is None:
        out.notes.append("no reference list heading found")
        return out
    current: RefEntry | None = None
    for t in lines[start + 1:]:
        m = ENTRY_RE.match(t)
        if m:
            num = m.group(1) or m.group(2)
            expected = str(len(out.entries) + 1)
            if num == expected or (current is None and num == "1"):
                current = RefEntry(number=num, text=m.group(3))
                out.entries[num] = current
                continue
        if current is not None:
            current.text += " " + t.strip()
    if len(out.entries) < 3:
        out.style = "unsupported"
        out.notes.append("reference list is not numbered (author-year styles are not parsed)")
        return out
    out.style = "numbered"
    for e in out.entries.values():
        d = DOI_RE.search(e.text.replace(" ", "") if "doi" in e.text.lower() else e.text)
        if d:
            e.doi = d.group(0).rstrip(".,;)")
        y = re.search(r"\b(19|20)\d{2}\b", e.text)
        e.year = y.group(0) if y else None
    return out


def markers(text: str) -> list[str]:
    """Reference numbers cited in ``text``: '[3]', '[3, 5]', '[3–5]'."""
    out: list[str] = []
    for m in MARKER_RE.finditer(text):
        for part in re.split(r"\s*,\s*", m.group(1)):
            rng = re.split(r"\s*[–\-]\s*", part)
            if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit() and \
                    int(rng[1]) - int(rng[0]) < 30:
                out.extend(str(i) for i in range(int(rng[0]), int(rng[1]) + 1))
            elif part.strip().isdigit():
                out.append(part.strip())
    return out


@dataclass
class BaselineCitation:
    table: str
    row: str                     # row key (or column key when methods are columns)
    refs: list[str]
    where: str                   # "row" | "column" | "caption"


def baseline_citations(tables: list[Table]) -> list[BaselineCitation]:
    """Table rows/columns that carry a citation marker: results attributed to another paper."""
    out = []
    for t in tables:
        if t.status != "ok":
            continue
        for r in t.rows:
            refs = markers(r.key)
            if refs:
                out.append(BaselineCitation(t.id, r.key, refs, "row"))
        for c in t.columns[1:]:
            refs = markers(c)
            if refs:
                out.append(BaselineCitation(t.id, c, refs, "column"))
    return out
