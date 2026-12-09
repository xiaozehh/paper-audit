"""Open-access full text (task ACQ-02) and the needs list (task ACQ-06).

Only legal open copies are fetched (Unpaywall's best OA location). Anything else is written to
``needs.md`` for the user to place in ``inbox/``; files there are matched to references by DOI
or title words found on their first page. Paywalls are never bypassed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..extract.pdf import PdfDocument
from ..provenance.references import DOI_RE, RefEntry
from .http import HttpClient, HttpError, NotRecorded
from .metadata import normalize_doi


@dataclass
class Fetch:
    ref: str
    doi: str | None
    status: str                 # fetched | inbox | not_open_access | no_doi | failed
    path: Path | None = None
    source_url: str | None = None
    reason: str = ""


def oa_pdf_url(doi: str, http: HttpClient, email: str) -> str | None:
    data = http.get_json(f"https://api.unpaywall.org/v2/{normalize_doi(doi)}", {"email": email})
    if not data:
        return None
    loc = data.get("best_oa_location") or {}
    url = loc.get("url_for_pdf")
    return str(url) if url else None


def fetch_reference(ref: RefEntry, http: HttpClient | None, email: str | None,
                    dest: Path) -> Fetch:
    if not ref.doi:
        return Fetch(ref.number, None, "no_doi", reason="no DOI in the reference text")
    if http is None or not email:
        return Fetch(ref.number, ref.doi, "failed", reason="offline or no contact email set "
                     "(PAPERAUDIT_MAILTO)")
    try:
        url = oa_pdf_url(ref.doi, http, email)
        if not url:
            return Fetch(ref.number, ref.doi, "not_open_access", reason="no open copy listed")
        r = http.get(url)
        if not r.body.startswith(b"%PDF"):
            return Fetch(ref.number, ref.doi, "failed", source_url=url,
                         reason="open copy is not a PDF")
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / f"ref{ref.number}.pdf"
        path.write_bytes(r.body)
        return Fetch(ref.number, ref.doi, "fetched", path, url)
    except (HttpError, NotRecorded) as e:
        return Fetch(ref.number, ref.doi, "failed", reason=str(e))


def first_page_text(pdf: Path) -> str:
    try:
        with PdfDocument(pdf) as d:
            return d.text(1)
    except Exception:  # noqa: BLE001 - unreadable file: no match
        return ""


def match_inbox(refs: dict[str, RefEntry], inbox: list[Path]) -> dict[str, Path]:
    """Reference number → PDF in the inbox, by DOI on the first page, else by title words."""
    out: dict[str, Path] = {}
    for pdf in inbox:
        text = first_page_text(pdf)
        flat = re.sub(r"\s+", " ", text).lower()
        dois = {normalize_doi(m.group(0).rstrip(".,;)")) for m in DOI_RE.finditer(text)}
        for num, e in refs.items():
            if num in out:
                continue
            if e.doi and normalize_doi(e.doi) in dois:
                out[num] = pdf
                break
            words = [w for w in re.findall(r"[a-z]{5,}", e.text.lower())][:12]
            if len(words) >= 6 and sum(w in flat for w in words) >= 0.8 * len(words):
                out[num] = pdf
                break
    return out


def write_needs(path: Path, wanted: list[tuple[RefEntry, str, Fetch]]) -> None:
    lines = ["# Files needed for this case", "",
             ("The papers below are cited for baseline numbers but no open copy could be "
              "obtained. Put the PDFs in `inbox/` (any file name) and run the case again."), "",
             "| ref | why | DOI | status | reference |", "|---|---|---|---|---|"]
    for ref, why, f in wanted:
        if f.status in ("fetched", "inbox"):
            continue
        lines.append(f"| [{ref.number}] | {why} | {ref.doi or '—'} | {f.status}: {f.reason} | "
                     f"{ref.first_words}… |")
    path.write_text("\n".join(lines) + "\n", "utf-8")
