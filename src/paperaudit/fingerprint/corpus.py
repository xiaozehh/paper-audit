"""Cross-document fingerprints over a hand-picked set of papers (tasks FP-01/02/03/06) and the
recurrence view (R dimension).

Every paper of the set is audited on its own (tables, curves, T0 detectors), then compared:

* **table rows** — identical informative numeric rows in two papers;
* **rare numbers** — numbers printed with ≥ 4 significant digits that two papers share (three or
  more shared, outside the rows already matched);
* **curves** — calibrated vector curves with the same points (same rule as dup.curves_intra).

Each cross-paper match is a ``data_reuse`` finding with the P questions answered as far as the
data allow: ``disclosed`` — the later paper's reference list cites the other one (DOI or title);
``identity_consistent`` — the row labels agree. ``PQuestions.classify`` then gives
legit_reuse / reporting_issue / P-candidate when both are known.

Recurrence: a table of open findings per paper and detector; a detector with hits in two or
more papers of the set is marked R. Nothing here judges intent.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

from ..detectors.t0.dup_curves import (
    MATCH_FRACTION,
    MIN_POINTS,
    comparable,
    match_fraction,
    partial_match,
)
from ..detectors.t0.dup_rows import informative
from ..extract.pdf import PdfDocument
from ..models import Anchor, Category, Finding, IntentTag, PQuestions, Severity
from ..pipeline import RunResult, run_pdf
from ..provenance.references import DOI_RE, parse_references
from ..review import adjudicate


def _clean(raw: str) -> str:
    return raw.replace("−", "-").replace(" ", "")


def _label(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"\[[^\]]*\]", "", text.lower()))


def _sig(raw: str) -> int:
    return len(re.sub(r"\D", "", raw).lstrip("0"))


@dataclass
class Paper:
    name: str
    res: RunResult
    doi: str | None
    title: str
    refs_text: str
    rows: list[tuple[tuple[str, ...], str, str, int]] = field(default_factory=list)
    numbers: dict[str, list[tuple[str, int | None]]] = field(default_factory=dict)

    @property
    def doc_id(self) -> str:
        return self.res.doc_id

    def cites(self, other: Paper) -> bool:
        text = self.refs_text.lower()
        if other.doi and other.doi.lower() in text.replace(" ", ""):
            return True
        words = re.findall(r"[a-z]{5,}", other.title.lower())[:10]
        return len(words) >= 4 and sum(w in text for w in words) >= 0.8 * len(words)


def index_pdf(pdf: Path, out: Path, deep: bool = False) -> Paper:
    """Fingerprint one paper. ``deep`` also runs the single-paper detectors."""
    return paper_from_result(pdf, run_pdf(pdf, out / pdf.stem, evidence=False, detectors=deep))


def paper_from_result(pdf: Path, res: RunResult) -> Paper:
    """Fingerprint of an already audited paper (rows, rare numbers, curves, references)."""
    with PdfDocument(pdf) as d:
        first = d.text(1)
    doi = next((m.group(0).rstrip(".,;)") for m in DOI_RE.finditer(first)), None)
    title = next((ln.strip() for ln in first.splitlines() if len(ln.strip()) > 20), pdf.stem)
    refs = parse_references(res.layout)
    p = Paper(pdf.stem, res, doi, title, " ".join(e.text for e in refs.entries.values()))
    for t in res.tables:
        if t.status != "ok":
            continue
        for r in t.rows:
            raws = [_clean(c.raw) for c in r.cells[1:] if c.status == "ok" and c.value is not None]
            if informative(raws):
                p.rows.append((tuple(raws), t.id, r.key, t.pages[0]))
    for v in res.values:
        if v.extraction_status == "ok" and _sig(v.raw) >= 4:
            p.numbers.setdefault(_clean(v.raw), []).append((v.anchor.locator, v.anchor.page))
    return p


def _finding(a: Paper, b: Paper, observed: str, anchors: list[Anchor],
             same_label: bool | None, kind: str) -> Finding:
    disclosed = a.cites(b) or b.cites(a)
    pq = PQuestions(disclosed=disclosed, identity_consistent=same_label, role=None)
    cls = pq.classify()
    tags = [IntentTag.R] if cls in (None,) or cls.value.startswith("P") else []
    return Finding(
        finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=a.doc_id, category=Category.data_reuse,
        severity=Severity.major if cls and cls.value.startswith("P") else Severity.minor,
        detector=f"fingerprint.{kind}.v1", anchors=anchors, observed=observed,
        expected="different papers report different measurements unless the reuse is disclosed",
        p_questions=pq, intent_tags=tags,
        benign_explanations_tried=(["reuse disclosed by citation"] if disclosed else []),
        missing=["is it the same experiment (same sample, setting, date)?",
                 "is the earlier paper cited at this point?",
                 "do both papers copy the same baseline numbers from a third paper?"],
        extra={"papers": [a.name, b.name], "reuse_class": cls.value if cls else None},
    )


MIN_IMAGE_AREA = 4000.0      # pt² (about 63 × 63 pt): smaller images are icons and marks
HEADER_BAND = 130.0          # pt from the top of page 1: journal logo and banner


def _images(p: Paper) -> list[tuple[str, int | None, str | None, int | None]]:
    """Experimental-looking images of a paper from its ledger: (id, page, sha, phash).

    Dropped as page furniture: chart-like/logo/decorative roles, tiny images, images in the
    first-page header band, and images repeated on two or more pages of the same paper."""
    import json as _json
    import sqlite3

    led = p.res.out_dir / "ledger.sqlite"
    if not led.exists():
        return []
    with sqlite3.connect(led) as c:
        rows = c.execute("SELECT id, page, sha256_pixels, phash, role, bbox_json FROM images"
                         ).fetchall()
    pages_of: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        if r[2]:
            pages_of[r[2]].add(r[1] or 0)
    out = []
    for iid, page, sha, ph, role, bbox_json in rows:
        if (role or "") in ("chart_like", "logo", "decorative"):
            continue
        try:
            x0, y0, x1, y1 = (float(v) for v in _json.loads(bbox_json or "[]"))
        except (TypeError, ValueError):
            x0 = y0 = x1 = y1 = 0.0
        if (x1 - x0) * (y1 - y0) < MIN_IMAGE_AREA:
            continue
        if page == 1 and y1 <= HEADER_BAND:
            continue
        if sha and len(pages_of[sha]) >= 2:
            continue
        out.append((iid, page, sha, int(ph, 16) if ph else None))
    return out


def compare_images(a: Paper, b: Paper, max_bits: int = 6) -> list[Finding]:
    """FP-04: the same experimental image in two papers (pixel-identical or pHash ≤ 6 bits).
    Only within a chosen paper set — bulk image search across unrelated papers did not pay."""
    out = []
    for ia, pa, sa, ha in _images(a):
        for ib, pb, sb, hb in _images(b):
            exact = bool(sa and sa == sb)
            near = ha is not None and hb is not None and (ha ^ hb).bit_count() <= max_bits
            if exact or near:
                out.append(_finding(
                    a, b, f"{a.name} image {ia.split(':')[-1]} = {b.name} image "
                    f"{ib.split(':')[-1]} ({'identical pixels' if exact else 'perceptual hash'})",
                    [Anchor(doc_id=a.doc_id, page=pa, locator=f"image {ia}", verbatim=""),
                     Anchor(doc_id=b.doc_id, page=pb, locator=f"image {ib}", verbatim="")],
                    None, "image"))
                out[-1].extra.update({"sha_a": sa, "sha_b": sb})
    return out


def compare(papers: list[Paper]) -> list[Finding]:
    out: list[Finding] = []
    # an image found in three or more papers of a set is publisher artwork, not data
    seen_in: dict[str, set[str]] = defaultdict(set)
    for p in papers:
        for _, _, sha, _ in _images(p):
            if sha:
                seen_in[sha].add(p.name)
    common = {sha for sha, names in seen_in.items() if len(names) >= 3}
    for a, b in combinations(papers, 2):
        out += [f for f in compare_images(a, b)
                if not ({f.extra.get("sha_a"), f.extra.get("sha_b")} & common)]
        matched_raws: set[str] = set()
        rows_b = defaultdict(list)
        for vec, tid, key, page in b.rows:
            rows_b[vec].append((tid, key, page))
        for vec, tid, key, page in a.rows:
            for tid_b, key_b, page_b in rows_b.get(vec, []):
                matched_raws.update(vec)
                out.append(_finding(
                    a, b, f"{a.name} {tid} row {key!r} = {b.name} {tid_b} row {key_b!r}: "
                    f"{' '.join(vec)}",
                    [Anchor(doc_id=a.doc_id, page=page, locator=f"{tid}, row {key!r}",
                            verbatim=key),
                     Anchor(doc_id=b.doc_id, page=page_b, locator=f"{tid_b}, row {key_b!r}",
                            verbatim=key_b)],
                    _label(key) == _label(key_b), "table_rows"))
        shared = sorted(set(a.numbers) & set(b.numbers) - matched_raws)
        if len(shared) >= 3:
            out.append(_finding(
                a, b, f"{a.name} and {b.name} share {len(shared)} numbers printed with ≥4 "
                f"significant digits: {', '.join(shared[:12])}",
                [Anchor(doc_id=a.doc_id, locator=a.numbers[shared[0]][0][0],
                        page=a.numbers[shared[0]][0][1], verbatim=shared[0]),
                 Anchor(doc_id=b.doc_id, locator=b.numbers[shared[0]][0][0],
                        page=b.numbers[shared[0]][0][1], verbatim=shared[0])],
                None, "rare_numbers"))
        for ca in [c for fc in a.res.figures for c in fc.curves]:
            for cb in [c for fc in b.res.figures for c in fc.curves]:
                if not (ca.status == cb.status == "ok" and ca.points and cb.points
                        and ca.kind in ("line", "markers") and cb.kind in ("line", "markers")
                        and len(ca.points) >= MIN_POINTS and len(cb.points) >= MIN_POINTS):
                    continue
                if not comparable(ca, cb):
                    continue
                hit, n = match_fraction(ca, cb)
                how = "coincide"
                if not (hit >= MIN_POINTS and hit >= MATCH_FRACTION * n):
                    # separately drawn/digitised figures: equal up to a calibration offset, or
                    # a subset of the points taken from the other paper's curve
                    pm = partial_match(ca, cb)
                    if pm is None:
                        continue
                    hit, n = pm["matched"], pm["n"]
                    how = (f"coincide after a common offset of {pm['offset']:.3g} "
                           f"(at x = {', '.join(f'{x:.3g}' for x in pm['x'])})")
                if hit >= MIN_POINTS or (how != "coincide" and hit >= 4):
                    out.append(_finding(
                        a, b, f"{a.name} {ca.id} and {b.name} {cb.id}: {hit} of {n} points "
                        f"{how}",
                        [Anchor(doc_id=a.doc_id, page=ca.page, locator=ca.id, verbatim=""),
                         Anchor(doc_id=b.doc_id, page=cb.page, locator=cb.id, verbatim="")],
                        None, "curves"))
    return adjudicate(out)


def recurrence(papers: list[Paper]) -> tuple[dict[str, dict[str, int]], list[str]]:
    table: dict[str, dict[str, int]] = {}
    for p in papers:
        counts: dict[str, int] = defaultdict(int)
        for f in p.res.open_findings:
            counts[f.detector] += 1
        table[p.name] = dict(counts)
    detectors = sorted({d for c in table.values() for d in c})
    recurring = [d for d in detectors if sum(1 for c in table.values() if c.get(d)) >= 2]
    return table, recurring


def control_section(case: Path, papers: list[Paper], deep: list[Paper]) -> list[str]:
    """X5: open findings in the seed author's papers vs the senior author's control papers.
    Negative (clean) control results are reported as such."""
    cfile = case / "investigate" / "candidates.yaml"
    if not cfile.exists():
        return []
    import yaml

    data = yaml.safe_load(cfile.read_text("utf-8")) or {}
    controls = {str(c.get("doi")).lower() for c in data.get("candidates", [])
                if c.get("relation") == "pi_control" and c.get("selected")}
    if not controls:
        return []
    rows = []
    for p in deep:
        is_ctrl = bool(p.doi and p.doi.lower() in controls) or any(
            d.split("/")[-1] in p.name.lower() for d in controls)
        rows.append((p.name, "control (senior author, no seed first author)" if is_ctrl
                     else "seed lineage", len(p.res.open_findings)))
    L = ["", "## Individual vs group (X5)", "", "| paper | group | open findings |",
         "|---|---|---:|"]
    L += [f"| {n} | {g} | {k} |" for n, g, k in rows]
    L += ["", ("Control papers with no open findings are a negative result and stay in the "
               "report. Papers are matched to controls by their first-page DOI (or a DOI suffix "
               "in the file name).")]
    return L


def coverage(papers: list[Paper]) -> list[dict[str, Any]]:
    """What each paper contributed to the comparison (FP coverage, reported with every set run)."""
    out = []
    for p in papers:
        curves = [c for fc in p.res.figures for c in fc.curves
                  if getattr(c, "points", None) and getattr(c, "status", "ok") != "uncalibrated"]
        out.append({"paper": p.name, "rows": len(p.rows), "numbers": len(p.numbers),
                    "curves": len(curves), "images": len(_images(p))})
    return out


def run_set(pdfs: list[Path], out: Path, seed: Path | None = None,
            deep_all: bool = False) -> dict[str, Any]:
    """Compare a paper set; deep-audit only where a trigger fires.

    Every paper is fingerprinted (extraction only). Single-paper detectors then run on the seed
    and on papers with a cross-paper match — not on the whole set: the reviews found that
    deep-auditing a group's other papers without a trigger rarely pays (``deep_all`` overrides,
    and the report says so)."""
    out.mkdir(parents=True, exist_ok=True)
    papers = [index_pdf(p, out / "papers") for p in pdfs]
    findings = compare(papers)
    hit = {an.doc_id for f in findings for an in f.anchors}
    deep = [i for i, p in enumerate(papers)
            if deep_all or p.doc_id in hit or (seed is not None and pdfs[i] == seed)]
    for i in deep:
        papers[i] = index_pdf(pdfs[i], out / "papers", deep=True)
    skipped = [p.name for i, p in enumerate(papers) if i not in deep]
    table, recurring = recurrence([papers[i] for i in deep])
    (out / "findings.json").write_text(
        json.dumps([f.model_dump(mode="json") for f in findings], indent=1), "utf-8")
    detectors = sorted({d for c in table.values() for d in c})
    cov = coverage(papers)
    L = ["# Paper set: cross-document comparison", "",
         (f"{len(papers)} papers. Matches are candidates; reuse disclosed by citation and "
          "consistent labels is legitimate."), "", "## What was compared", "",
         (f"{len(papers) * (len(papers) - 1) // 2} paper pairs. A paper with nothing in a "
          "column could not be compared on that kind of evidence (no match there means "
          "*not tested*)."),
         "", "| paper | table rows | rare numbers | calibrated curves | images |",
         "|---|---|---|---|---|"]
    L += [f"| {c['paper']} | {c['rows']} | {c['numbers']} | {c['curves']} | {c['images']} |"
          for c in cov]
    L += ["", "## Cross-paper matches", ""]
    if not findings:
        L.append("None at the tested scope (table rows, rare numbers, calibrated curves).")
    for f in findings:
        L.append(f"- [{f.severity.value}] `{f.detector}` — {f.observed} — reuse class: "
                 f"{f.extra.get('reuse_class') or 'undetermined'}; disclosed: "
                 f"{f.p_questions.disclosed if f.p_questions else None}")
    L += control_section(out.parent.parent, papers, [papers[i] for i in deep])
    L += ["", "## Deep audits", "",
          ("All papers (deep_all)." if deep_all else
           f"Seed and papers with a cross-paper match: {len(deep)}. Fingerprint only, no "
           f"trigger: {', '.join(skipped) if skipped else 'none'}."),
          "", "## Recurrence (open findings per deep-audited paper and detector)", ""]
    if detectors:
        L.append("| paper | " + " | ".join(f"`{d.split('.v')[0]}`" for d in detectors) + " |")
        L.append("|---|" + "---:|" * len(detectors))
        for name, counts in table.items():
            L.append(f"| {name} | " + " | ".join(str(counts.get(d, 0)) for d in detectors)
                     + " |")
        L += ["", ("Detectors with hits in ≥2 papers (R): "
                   f"{', '.join(recurring) if recurring else 'none'}")]
    else:
        L.append("No open findings in any paper.")
    L += ["", "Per-paper reports: " + ", ".join(f"`papers/{p.name}/report/REPORT.md`"
                                               for p in papers), ""]
    (out / "CORPUS.md").write_text("\n".join(L), "utf-8")
    return {"papers": [p.name for p in papers], "coverage": cov,
            "deep": [papers[i].name for i in deep],
            "fingerprint_only": skipped, "matches": len(findings),
            "recurring": recurring, "report": str(out / "CORPUS.md")}
