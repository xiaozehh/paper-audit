"""Version relations and identity checks (ACQ-05), and version differences (T1-05).

- ``check_identity``: the PDF given as a case's main paper must be that paper: the DOI printed
  on its first page (or, failing that, most title words) must match the case metadata.
- ``version_relations``: Crossref ``relation`` links (preprint ↔ published, corrections, SI).
- ``diff_versions``: numbers that occur in one version and not the other, with context, so a
  specific hypothesis ("were numbers changed after review?") can be tested.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..extract.pdf import PdfDocument
from ..provenance.references import DOI_RE
from .metadata import normalize_doi
from .oa import first_page_text

NUM = re.compile(r"(?<![\w.])[-−]?\d+(?:\.\d+)?(?:\s*[×x]\s*10[-−]?\d+)?(?![\w.]*\d)")


@dataclass
class IdentityCheck:
    ok: bool
    reason: str


def check_identity(pdf: Path, doi: str | None, title: str | None) -> IdentityCheck:
    text = first_page_text(pdf)
    if not text.strip():
        return IdentityCheck(False, "no text on the first page (scanned or unreadable)")
    dois = {normalize_doi(m.group(0).rstrip(".,;)")) for m in DOI_RE.finditer(text)}
    if doi and normalize_doi(doi) in dois:
        return IdentityCheck(True, "DOI printed on the first page matches")
    if title:
        words = [w for w in re.findall(r"[a-z]{4,}", title.lower())][:15]
        flat = re.sub(r"\s+", " ", text).lower()
        hit = sum(w in flat for w in words)
        if words and hit >= 0.8 * len(words):
            return IdentityCheck(True, f"{hit}/{len(words)} title words on the first page")
        if doi and dois:
            return IdentityCheck(False, f"first page shows DOI {min(dois)}, case says "
                                        f"{normalize_doi(doi)}; title words {hit}/{len(words)}")
        return IdentityCheck(False, f"only {hit}/{len(words)} title words on the first page")
    if doi and dois:
        return IdentityCheck(False, f"first page shows DOI {min(dois)}, case says "
                                    f"{normalize_doi(doi)}")
    return IdentityCheck(True, "no DOI or title to check against")


def version_relations(message: dict[str, Any]) -> list[dict[str, str]]:
    """Crossref ``relation`` → [{type, doi}] (is-preprint-of, has-preprint, is-version-of, …)."""
    out = []
    for rtype, items in (message.get("relation") or {}).items():
        for it in items or []:
            if it.get("id-type") == "doi":
                out.append({"type": rtype, "doi": normalize_doi(it["id"])})
    return out


def _numbers(pdf: Path) -> tuple[Counter[str], dict[str, str]]:
    counts: Counter[str] = Counter()
    ctx: dict[str, str] = {}
    with PdfDocument(pdf) as d:
        for p in range(1, d.n_pages + 1):
            t = d.text(p)
            for m in NUM.finditer(t):
                raw = m.group(0).replace("−", "-").replace(" ", "")
                if len(raw.replace("-", "").replace(".", "")) < 3:
                    continue                    # short numbers: page refs, equation numbers
                counts[raw] += 1
                ctx.setdefault(raw, re.sub(r"\s+", " ", t[max(0, m.start() - 60):m.end() + 40]))
    return counts, ctx


def diff_versions(a: Path, b: Path) -> dict[str, Any]:
    """Numbers (≥3 digits) present in one version but not the other."""
    ca, xa = _numbers(a)
    cb, xb = _numbers(b)
    only_a = sorted(set(ca) - set(cb))
    only_b = sorted(set(cb) - set(ca))
    return {"a": str(a), "b": str(b), "shared": len(set(ca) & set(cb)),
            "only_a": [{"raw": r, "context": xa[r]} for r in only_a],
            "only_b": [{"raw": r, "context": xb[r]} for r in only_b]}
