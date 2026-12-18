"""Public correction/retraction test set (EVA-02).

The set is *built from fetched records*, never typed in: Crossref is queried for notices of a
given update type (correction, retraction, …) whose target work carries an open licence. Each
entry keeps the notice DOI, the corrected work's DOI, the licence URL and the notice title as
Crossref returns them. A person then reads the notice and fills in ``reason`` and ``items``
(what exactly was corrected: a table cell, a figure panel, a duplicated image), and only
entries with a stated, specific reason count as positives.

Scoring is deliberately modest: for each entry with ``items``, did the audit raise a finding on
the corrected element? Entries are used only for evaluation; PDFs stay outside the repository.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from ..acquire.http import HttpClient
from ..acquire.metadata import CrossrefClient

WORKS = "https://api.crossref.org/works"
OPEN = ("creativecommons.org",)


class Entry(BaseModel):
    work_doi: str
    notice_doi: str
    update_type: str
    notice_title: str = ""
    notice_date: str | None = None
    license: str | None = None
    reason: str = ""  # filled in by a person from the notice text
    items: list[str] = Field(default_factory=list)  # e.g. "Table 2 row 3", "Fig. 4b"
    pdf: str | None = None  # local path, never committed
    source: str = "crossref"


def _open_license(work: Any) -> str | None:
    for lic in work or []:
        url = lic.get("URL", "")
        if any(o in url for o in OPEN):
            return str(url)
    return None


def build(http: HttpClient, update_type: str = "correction", rows: int = 50,
          query: str | None = None) -> list[Entry]:
    """Fetch notices of ``update_type`` and keep those whose target work is openly licensed."""
    params = {"filter": f"update-type:{update_type}", "rows": str(rows)}
    if query:
        params["query"] = query
    data = http.get_json(WORKS, {**params, **({"mailto": http.mailto} if http.mailto else {})})
    if not data:
        return []
    cr = CrossrefClient(http)
    out: list[Entry] = []
    for notice in data["message"].get("items", []):
        for upd in notice.get("update-to", []):
            if upd.get("type") != update_type or not upd.get("DOI"):
                continue
            raw = http.get_json("https://api.crossref.org/works/" + upd["DOI"], cr.params())
            lic = _open_license((raw or {}).get("message", {}).get("license"))
            if lic is None:
                continue
            title = notice.get("title") or [""]
            date = (upd.get("updated") or {}).get("date-parts", [[None]])[0]
            out.append(Entry(work_doi=upd["DOI"].lower(), notice_doi=notice["DOI"].lower(),
                             update_type=update_type, notice_title=title[0], license=lic,
                             notice_date="-".join(str(x) for x in date if x) or None))
    return out


def save(entries: list[Entry], path: str | Path) -> None:
    Path(path).write_text(yaml.safe_dump([e.model_dump() for e in entries], sort_keys=False,
                                         allow_unicode=True), "utf-8")


def load(path: str | Path) -> list[Entry]:
    return [Entry(**d) for d in yaml.safe_load(Path(path).read_text("utf-8")) or []]


def score(entries: list[Entry], run_dirs: dict[str, Path]) -> dict[str, Any]:
    """Per entry with stated items: did any finding's anchor mention the corrected element?"""
    rows = []
    for e in entries:
        if not e.items or e.work_doi not in run_dirs:
            continue
        fpath = run_dirs[e.work_doi] / "findings.json"
        findings = json.loads(fpath.read_text("utf-8")) if fpath.exists() else []
        locs = " | ".join(a.get("locator", "") for f in findings
                          for a in f.get("anchors", [])).lower()
        hit = [i for i in e.items if _norm(i) and _norm(i) in _norm(locs)]
        rows.append({"work": e.work_doi, "type": e.update_type, "items": e.items, "hit": hit})
    n_items = sum(len(r["items"]) for r in rows)
    n_hit = sum(len(r["hit"]) for r in rows)
    return {"entries": len(rows), "items": n_items, "items_flagged": n_hit,
            "item_recall": (n_hit / n_items) if n_items else None, "rows": rows}


def _norm(s: str) -> str:
    return " ".join(s.lower().replace("fig.", "figure").replace("tab.", "table").split())
