"""Match baseline numbers against the cited paper's own tables (task PRV-02, one hop).

For every table row (or column) in the audited paper that cites another paper, the row's
numbers are looked up in the cited paper's tables, character for character at the printed
precision. Outcomes:

* ``copied``            — all numbers appear in one row of a cited table, in order;
* ``misassigned_rows``  — they do, but that row belongs to a different method than the one
                          named in the audited paper (labels compared loosely);
* ``partial``           — some numbers found, not as one row (different setting, rounding);
* ``not_found``         — none found: run by the authors, or taken from elsewhere.

The P questions are answered where the data allow: ``disclosed`` (a citation is present) and
``identity_consistent`` (labels agree). Everything else stays for review.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from ..extract.tables import Table
from ..models import Anchor, Category, Finding, PQuestions, Severity, Status
from .references import BaselineCitation


def _clean(raw: str) -> str:
    return raw.replace("−", "-").replace(" ", "")


def _label(text: str) -> str:
    text = re.sub(r"\[[^\]]*\]", "", text)
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _vector(table: Table, key: str, where: str) -> list[tuple[str, str]]:
    """(column or row label, raw) of the numeric cells of a row or column."""
    if where == "column":
        c = table.columns.index(key)
        return [(r.key, _clean(r.cells[c].raw)) for r in table.rows
                if c < len(r.cells) and r.cells[c].status == "ok" and r.cells[c].value is not None]
    row = next(r for r in table.rows if r.key == key)
    return [(table.columns[c.col], _clean(c.raw)) for c in row.cells[1:]
            if c.status == "ok" and c.value is not None]


@dataclass
class Match:
    outcome: str
    source_table: str | None
    source_row: str | None
    found: int
    total: int


def match_row(values: list[str], method: str, cited: list[Table]) -> Match:
    informative = [v for v in values if len(re.sub(r"\D", "", v).lstrip("0")) >= 2]
    if not informative:
        return Match("untestable", None, None, 0, len(values))
    best: tuple[int, Table | None, str | None] = (0, None, None)
    all_cells: set[str] = set()
    for t in cited:
        for r in t.rows:
            raws = [_clean(c.raw) for c in r.cells[1:] if c.value is not None]
            all_cells.update(raws)
            hit = sum(v in raws for v in informative)
            if hit > best[0]:
                best = (hit, t, r.key)
    found_anywhere = sum(v in all_cells for v in informative)
    hit, src, row = best
    n = len(informative)
    if hit == n and src is not None and row is not None:
        same = _label(method) and (_label(method) in _label(row) or _label(row) in _label(method))
        return Match("copied" if same else "misassigned_rows", src.id, row, hit, n)
    if found_anywhere:
        return Match("partial", src.id if src else None, row, found_anywhere, n)
    return Match("not_found", None, None, 0, n)


def provenance_findings(doc_id: str, tables: list[Table], cites: list[BaselineCitation],
                        cited_tables: dict[str, list[Table]]) -> list[Finding]:
    """One finding per cited baseline row whose source paper's tables are available."""
    by_id = {t.id: t for t in tables}
    out = []
    for bc in cites:
        sources = [x for ref in bc.refs for x in cited_tables.get(ref, [])]
        if not sources:
            continue
        t = by_id[bc.table]
        vec = _vector(t, bc.row, bc.where)
        m = match_row([v for _, v in vec], bc.row, sources)
        if m.outcome in ("untestable",):
            continue
        sev = {"copied": Severity.info, "misassigned_rows": Severity.major,
               "partial": Severity.minor, "not_found": Severity.info}[m.outcome]
        status = Status.explained_benign if m.outcome == "copied" else Status.candidate
        pq = PQuestions(disclosed=True, identity_consistent=m.outcome == "copied"
                        if m.outcome in ("copied", "misassigned_rows") else None, role="control")
        refs = ", ".join(f"[{r}]" for r in bc.refs)
        out.append(Finding(
            finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id, category=Category.provenance,
            status=status, severity=sev, detector="provenance.baseline_match.v1",
            anchors=[Anchor(doc_id=doc_id, page=t.pages[0],
                            locator=f"{t.id}, {bc.where} {bc.row!r}", verbatim=bc.row)],
            observed=(f"{bc.row} cites {refs}; {m.found} of {m.total} numbers found in the cited "
                      f"paper" + (f" ({m.source_table}, row {m.source_row!r})"
                                  if m.source_row else "")),
            expected={"copied": "values match the cited row (reuse disclosed by citation)",
                      "misassigned_rows": "values should come from the row of the same method",
                      "partial": "all values found in the cited row, or the difference explained",
                      "not_found": "values reproduced from the cited paper, or stated as re-run"
                      }[m.outcome],
            p_questions=pq,
            benign_explanations_tried=(
                ["different settings in the source (dataset split, resolution, version)"]
                if m.outcome in ("partial", "not_found") else []),
            missing=["read the cited paper's setting for this method",
                     "does the text say the baselines were re-run?"],
            extra={"outcome": m.outcome, "refs": bc.refs},
        ))
    return out
