"""End-to-end single-paper pipeline (design.md §4: M2 → M4 → M5 → M10).

``run_pdf`` takes one PDF and writes, under ``out_dir``::

    ledger.sqlite            documents + values (deterministic extraction only)
    tables.json              reconstructed tables, cell by cell
    curves.json              vector plot boxes, axis calibration and curves
    findings.json            every finding, including explained/benign ones
    logs/audit_run.jsonl     one record per detector: result, n_tested, coverage limit
    evidence/F-xxxx_N.png    page crops with the anchored cells outlined
    report/REPORT.md         human-readable report

No language model is involved at this stage; every finding comes from deterministic code.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import __version__, auditlog
from .detectors import (
    DetectorContext,
    all_detectors,
    execute,
    fractions,
    identity,
    text_refs,
    text_tables,
)
from .extract.captions import locate
from .extract.curves import FigureCurves, extract_curves
from .extract.layout import analyze_document
from .extract.pdf import PdfDocument, bbox_to_pixels
from .extract.table_values import all_table_values
from .extract.tables import Table, extract_tables
from .ledger import insert_identities, insert_images, open_ledger
from .llm.tasks import Resolver
from .models import Anchor, Category, DetectorRun, Finding, LedgerValue, Severity, Status
from .review import adjudicate
from .review.triage import (
    RootCause,
    apply_decisions,
    assign_ids,
    direction_summary,
    refute,
    root_causes,
)
from .understand import Understanding, apply_labels, understand
from .understand.core import document_text

SEVERITY_ORDER = {Severity.critical: 0, Severity.major: 1, Severity.minor: 2, Severity.info: 3}
OPEN_STATUSES = {Status.candidate, Status.confirmed_inconsistency, Status.insufficient_evidence}


@dataclass
class RunResult:
    doc_id: str
    pdf: Path
    out_dir: Path
    n_pages: int
    tables: list[Table]
    values: list[LedgerValue]
    runs: list[DetectorRun]
    findings: list[Finding]
    layout_notes: list[str] = field(default_factory=list)
    figures: list[FigureCurves] = field(default_factory=list)
    understanding: Understanding = field(default_factory=Understanding)
    llm_labelled: int = 0
    sha256: str = ""
    layout: Any = None
    refuter_pending: int = 0
    refuter_ran: bool = False
    roots: list[RootCause] = field(default_factory=list)
    decisions: int = 0
    report: Path | None = None

    @property
    def open_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.status in OPEN_STATUSES]


def _json_default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, Path):
        return str(o)
    raise TypeError(type(o).__name__)


def _method_findings(doc_id: str, review: Any) -> list[Finding]:
    """REV-01 proposer: method problems an LLM found, each tied to a verified verbatim quote.
    They stay candidates for a human; the LLM gives no verdict, and severity is fixed here."""
    if review is None:
        return []
    out = []
    for i in review.issues:
        out.append(Finding(
            finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id,
            category=Category.methodology, status=Status.candidate, severity=Severity.minor,
            detector="review.proposer.v1",
            anchors=[Anchor(doc_id=doc_id, locator="text", verbatim=i.quote[:300])],
            observed=f"{i.kind.replace('_', ' ')}: {i.explanation[:300]}",
            expected="evaluation independent of the quantity being evaluated",
            benign_explanations_tried=[], missing=["read the methods section; confirm by hand"],
            extra={"kind": i.kind, "label_source": "llm", "require_human": True}))
    return out


def _place_text_anchors(findings: list[Any], layout: Any) -> None:
    """Give text-only anchors the page their quote is on, so a reviewer can check it on the
    render (anchors without a page are capped at info by the adjudicator)."""
    def norm(t: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", t.lower())

    pages = [norm(" ".join(ln.text for ln in p.lines)) for p in layout.pages]
    for f in findings:
        for a in f.anchors:
            if a.page is None and a.verbatim:
                key = norm(a.verbatim)[:60]
                hit = next((i for i, t in enumerate(pages, 1) if key and key in t), None)
                if hit is None:
                    key = norm(a.verbatim)[:25]
                    hit = next((i for i, t in enumerate(pages, 1) if key and key in t), None)
                a.page = hit


def _merge_quantities(out_dir: Path, items: list[Any]) -> None:
    """LLM-proposed quantities join quantities.yaml (person-supplied entries are kept); the
    physics engine accepts only entries whose quote occurs in the paper."""
    import yaml

    p = Path(out_dir) / "quantities.yaml"
    data = (yaml.safe_load(p.read_text("utf-8")) or {}) if p.exists() else {}
    for it in items:
        entry = {"value": float(it.value), "quote": it.quote, "by": "llm"}
        if entry not in data.setdefault(it.name, []):
            data[it.name].append(entry)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=True), "utf-8")


def _panel_ref(curve_id: str) -> str:
    """'Fig. 3, panel 5, …' or 'Fig. 3/r5/s1' → 'Fig. 3#f' (panels in reading order)."""
    m = re.match(r"(.+?), panel (\d+)", curve_id) or re.match(r"(.+?)/r(\d+)/", curve_id)
    if m and int(m.group(2)) < 8:
        return f"{m.group(1)}#{'abcdefgh'[int(m.group(2))]}"
    return re.split(r"[/:,]", curve_id)[0]


def run_pdf(pdf: str | Path, out_dir: str | Path, doc_id: str | None = None,
            dpi: int = 150, evidence: bool = True, curves: bool = True,
            resolver: Resolver | None = None, refuter: Resolver | None = None,
            detectors: bool = True) -> RunResult:
    """Audit one PDF. With a ``resolver`` the LLM layer proposes claims and table labels first
    (in agent-hosted mode unanswered tasks are written and the run continues without them).
    ``detectors=False`` only extracts (tables, values, curves): the cheap fingerprinting pass of
    a paper set, where deep audits are triggered by cross-paper hits."""
    pdf, out = Path(pdf), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with PdfDocument(pdf) as doc:
        doc_id = doc_id or f"D-{doc.sha256[:12]}"
        layout = analyze_document(doc)
        located = locate(doc, layout)
        tables = extract_tables(layout, located, doc)
        vision_notes: list[str] = []
        if resolver is not None:
            from .understand.vision import vision_check

            vision_notes = vision_check(resolver, doc, tables, Path(out_dir) / "vision")
        values = all_table_values(doc_id, tables)
        figures = extract_curves(doc, located) if curves else []
        curve_list = [c for fc in figures for c in fc.curves]
        u = understand(resolver, layout, located, tables) if resolver else Understanding()
        n_llm = apply_labels(values, tables, u)

        available = {"tables"} if any(t.status == "ok" for t in tables) else set()
        if values:
            available.add("values")
        if any(v.metric for v in values):
            available.add("metric_labels")
        if any(c.status == "ok" for c in curve_list):
            available.add("curves")
        text = document_text(layout)
        if text.strip():
            available.add("text")
        if u.quantities and u.quantities.items:
            _merge_quantities(Path(out_dir), u.quantities.items)
        images: list[Any] = []
        id_facts: list[tuple[str, dict[str, list[str]], str]] = []
        image_notes: list[str] = []
        # images are needed for cross-paper fingerprints too (FP-04), so also when detectors=False
        if True:
            from .extract.images import extract_images

            try:
                images = extract_images(pdf, located)
            except Exception as exc:  # noqa: BLE001 - images are optional evidence
                image_notes.append(f"image extraction failed: {exc!r}")
            if images:
                available.add("images")
        ctx = DetectorContext(doc_id=doc_id, values=values, tables=tables, curves=curve_list,
                              available=available, text=text,
                              config={"work_dir": str(out_dir), "pdf": str(pdf)},
                              images=images)
        runs = ([execute(factory(), ctx) for factory in all_detectors().values()]
                if detectors else [])
        findings = [f for r in runs for f in r.findings]
        text = document_text(layout)
        if detectors:
            findings += text_tables.apply(doc_id, text, values, findings, u.claim_card)
            findings += text_refs.apply(doc_id, text, values, curve_list, tables)
            from .detectors import text_text
            from .detectors.t0.metric_domain import load_metrics

            findings += text_text.apply(doc_id, text, load_metrics())
            links = []
            for f in findings:
                if f.detector.startswith("dup.curves") and len(f.anchors) == 2:
                    a, b = (_panel_ref(an.locator) for an in f.anchors)
                    if a.split("#")[0] != b.split("#")[0]:
                        links.append((a, b))
            findings += identity.apply(doc_id, text, located, links)
            from .synth.extras import hidden_instructions

            findings += hidden_instructions(doc_id, text)
            findings += fractions.apply(doc_id, text)
            findings += _method_findings(doc_id, u.methods)
            _place_text_anchors(findings, layout)
            # LED-02: images and caption identities join the ledger
            id_facts += [(identity._key(loc),
                         {k: sorted(v) for k, v in identity.facts(loc.caption or "").items()},
                         loc.caption or "")
                        for loc in located if loc.kind in ("figure", "table")]
        assign_ids(findings)
        refuter_pending = 0
        if refuter is not None:
            family = (resolver.provider.name if resolver and resolver.provider
                      else "agent" if resolver else None)
            refuter_pending = refute(findings, refuter, text, family)
        findings = adjudicate(findings)
        _link_claims(findings, u)
        findings.sort(key=lambda f: (f.status not in OPEN_STATUSES,
                                     SEVERITY_ORDER.get(f.severity, 9)))

        layout_notes = [f"p.{i}: {n}" for i, p in enumerate(layout.pages, 1) for n in p.notes]
        layout_notes += image_notes + vision_notes
        result = RunResult(doc_id=doc_id, pdf=pdf, out_dir=out, n_pages=len(layout.pages),
                           tables=tables, values=values, runs=runs, findings=findings,
                           layout_notes=layout_notes, figures=figures, understanding=u,
                           llm_labelled=n_llm, sha256=doc.sha256, layout=layout,
                           refuter_pending=refuter_pending,
                           refuter_ran=refuter is not None)

        _write_ledger(out / "ledger.sqlite", doc_id, doc.sha256, pdf, tables, values,
                      curve_list, images=images, identities=id_facts)
        (out / "tables.json").write_text(
            json.dumps([asdict(t) for t in tables], default=_json_default, indent=1), "utf-8")
        (out / "curves.json").write_text(
            json.dumps([asdict(f) for f in figures], default=_json_default), "utf-8")
        log = out / "logs" / "audit_run.jsonl"
        if log.exists():
            log.unlink()
        for r in runs:
            auditlog.append(out, r)
        if evidence:
            _write_evidence(doc, out, findings, dpi)
        save_findings(result)
    return result


def save_findings(result: RunResult) -> None:
    """(Re)write findings.json and REPORT.md, e.g. after provenance findings were added.
    Human decisions are re-applied and root causes recomputed first."""
    assign_ids(result.findings)
    result.decisions = apply_decisions(result.out_dir, result.findings)
    result.roots = root_causes(result.findings)
    result.findings.sort(key=lambda f: (f.status not in OPEN_STATUSES,
                                        SEVERITY_ORDER.get(f.severity, 9)))
    (result.out_dir / "findings.json").write_text(
        json.dumps([f.model_dump(mode="json") for f in result.findings], indent=1), "utf-8")
    result.report = write_report(result, result.sha256)
    from .synth.export import report_json
    from .synth.extras import known_dois, unknown_dois

    # ACQ-07: a DOI in the report must occur in the paper or in fetched metadata
    text = document_text(result.layout) if result.layout is not None else ""
    known = known_dois(text, result.out_dir / "logs", result.out_dir.parent.parent / "logs")
    bad = unknown_dois(result.report.read_text("utf-8"), known)
    if bad:
        with result.report.open("a", encoding="utf-8") as fh:
            fh.write("\n## Unverified DOIs\n\nThese DOIs appear in this report but not in the "
                     "paper or any fetched metadata; treat them as unverified:\n\n"
                     + "".join(f"- {d}\n" for d in bad))
    report_json(result)


def _link_claims(findings: list[Finding], u: Understanding) -> None:
    """Mark findings located in a table/figure that a stated claim relies on."""
    if u.claim_card is None:
        return
    for f in findings:
        for c in u.claim_card.claims:
            if any(a.locator.startswith(s + ",") or a.locator.startswith(s + " ")
                   or a.locator == s for a in f.anchors for s in c.supports):
                f.extra.setdefault("supports_claims", []).append(c.statement)
                if c.core:
                    f.extra["core"] = True


# ───────────────────────────── ledger ─────────────────────────────

def _write_ledger(path: Path, doc_id: str, sha: str, pdf: Path, tables: list[Table],
                  values: list[LedgerValue], curves: list[Any] | None = None,
                  images: list[Any] | None = None,
                  identities: list[tuple[str, dict[str, list[str]], str]] | None = None) -> None:
    if path.exists():
        path.unlink()
    conn = open_ledger(path)
    try:
        now = datetime.now(UTC).isoformat()
        conn.execute("INSERT INTO documents (id, role, sha256, source_url, access_status, title, "
                     "added_at) VALUES (?, 'main', ?, ?, 'inbox', ?, ?)",
                     (doc_id, sha, str(pdf), pdf.stem, now))
        rows = []
        for v in values:
            table_id, row_key, col_key = _split_locator(v.anchor.locator)
            rows.append((v.value_id, doc_id, v.anchor.page, json.dumps(v.anchor.bbox), v.raw,
                         None if v.parsed is None else str(v.parsed), v.decimals, v.unit,
                         table_id, row_key, col_key, v.method, v.dataset, v.metric,
                         None if v.is_own_method is None else int(v.is_own_method),
                         v.data_nature.value, "pdf_table_v1", v.extraction_status))
        conn.executemany(
            'INSERT INTO "values" (id, doc_id, page, bbox_json, raw, parsed, decimals, unit, '
            "table_id, row_key, col_key, method, dataset, metric, is_own_method, data_nature, "
            "extraction_method, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.executemany(
            "INSERT INTO curves (id, doc_id, figure, panel, label, x_scale, y_scale, points_json, "
            "source, px_resolution_json, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [(f"{doc_id}:{c.id}", doc_id, c.figure, str(c.panel), c.kind, c.x_scale, c.y_scale,
              json.dumps(c.points if c.points is not None else c.pts_pdf),
              str((c.style or {}).get("source", "vector")),
              json.dumps({"x": c.x_res, "y": c.y_res}), c.status) for c in curves or []])
        insert_images(conn, doc_id, images or [])
        insert_identities(conn, doc_id, identities or [])
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()


def _split_locator(locator: str) -> tuple[str | None, str | None, str | None]:
    # "Table 3, row 'Ours', col 'PSNR'"
    import re
    m = re.match(r"^(.*?), row (['\"])(.*)\2, col (['\"])(.*)\4$", locator)
    if not m:
        return None, None, None
    return m.group(1), m.group(3), m.group(5)


# ───────────────────────────── evidence ─────────────────────────────

def _write_evidence(doc: PdfDocument, out: Path, findings: list[Finding], dpi: int) -> None:
    try:
        from PIL import Image, ImageDraw
    except ImportError:          # pragma: no cover - pillow comes with the pdf stack in practice
        return
    renders = out / "renders"
    ev = out / "evidence"
    ev.mkdir(exist_ok=True)
    cache: dict[int, Any] = {}
    for f in findings:
        paths = []
        by_page: dict[int, list[Any]] = {}
        for a in f.anchors:
            if a.page is not None and a.bbox is not None:
                by_page.setdefault(a.page, []).append(a.bbox)
        for i, (page, boxes) in enumerate(sorted(by_page.items())):
            if page not in cache:
                cache[page] = Image.open(doc.render(page, dpi, renders)).convert("RGB")
            img = cache[page].copy()
            draw = ImageDraw.Draw(img)
            for b in boxes:
                x0, y0, x1, y1 = bbox_to_pixels(b, dpi)
                draw.rectangle((x0 - 2, y0 - 2, x1 + 2, y1 + 2), outline=(220, 0, 0), width=3)
            # full width (row label visible) and enough height to reach a typical header
            w, h = doc.page_size(page)
            ux0, ux1 = 30.0, w - 30.0
            uy0 = min(b[1] for b in boxes) - 130
            uy1 = max(b[3] for b in boxes) + 40
            crop = bbox_to_pixels((max(0, ux0), max(0, uy0), min(w, ux1), min(h, uy1)), dpi)
            name = f"{f.finding_id}_{i}.png"
            img.crop(crop).save(ev / name)
            paths.append(f"evidence/{name}")
        if paths:
            f.extra["evidence"] = paths


# ───────────────────────────── report ─────────────────────────────

def _fmt_finding(f: Finding, heading: str = "###") -> list[str]:
    where = "; ".join(f"{a.locator} (p.{a.page})" for a in f.anchors) or "—"
    tags = ", ".join(t.value for t in f.intent_tags) or "none"
    if f.direction.favors_authors is None:
        direction = "unknown"
    else:
        direction = ("favours the authors" if f.direction.favors_authors
                     else "against the authors")
        direction += f" — {f.direction.reason}"
    lines = [
        f"{heading} [{f.severity.value}] {f.finding_id} · {f.category.value} · `{f.detector}`",
        "",
        f"- **Where:** {where}",
        f"- **Observed:** {f.observed}",
        f"- **Expected:** {f.expected or '—'}",
        f"- **Status:** {f.status.value}; **intent tags:** {tags}; **direction:** {direction}",
    ]
    if f.benign_explanations_tried:
        lines.append(f"- **Benign explanations tried:** {'; '.join(f.benign_explanations_tried)}")
    if f.missing:
        lines.append(f"- **Still needed:** {'; '.join(f.missing)}")
    if f.extra.get("supports_claims"):
        core = " (core result)" if f.extra.get("core") else ""
        lines.append(f"- **Bears on claim{core}:** {'; '.join(f.extra['supports_claims'])}")
    if f.refuter.model:
        verdict = "contested" if f.refuter.contested else "no benign explanation found"
        lines.append(f"- **Refuter ({f.refuter.model}):** {verdict}"
                     f"{' — ' + f.refuter.notes if f.refuter.notes else ''}")
    if f.human_review.decision:
        lines.append(f"- **Human decision:** {f.human_review.decision}"
                     f"{' — ' + f.human_review.note if f.human_review.note else ''}")
    if f.extra.get("require_human") or f.extra.get("flags"):
        lines.append(f"- **Review:** human review required; rules "
                     f"{', '.join(f.extra.get('rules', {}).get('applied', []))}")
    for p in f.extra.get("evidence", []):
        lines.append(f"\n![{f.finding_id}](../{p})")
    lines.append("")
    return lines


def write_report(res: RunResult, sha: str) -> Path:
    path = res.out_dir / "report" / "REPORT.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    ok_tables = [t for t in res.tables if t.status == "ok"]
    uncertain = sum(v.extraction_status != "ok" for v in res.values)
    with_metric = sum(v.metric is not None for v in res.values)
    open_f = res.open_findings
    closed_f = [f for f in res.findings if f.status not in OPEN_STATUSES]
    sev = Counter(f.severity.value for f in open_f)
    tags = Counter(t.value for f in open_f for t in f.intent_tags)

    L: list[str] = [
        f"# paper-audit report — {res.pdf.name}",
        "",
        f"- document: `{res.doc_id}` · sha256 `{sha[:16]}…` · {res.n_pages} pages",
        f"- paper-audit {__version__} · {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        ("> Findings are **candidates produced by deterministic checks**, not verdicts. Each one "
         "lists what was checked, what benign explanations were tried and what is still needed. "
         "An extraction error is always a possible cause: compare with the evidence crop."),
        "",
        "## Summary",
        "",
        (f"- open findings: **{len(open_f)}** "
         f"({', '.join(f'{k} {v}' for k, v in sorted(sev.items())) or 'none'})"),
        f"- explained / informational: {len(closed_f)}",
        ("- direction tags on open findings: "
         f"{', '.join(f'{k} ×{v}' for k, v in sorted(tags.items())) or 'none'}"),
        (f"- tables: {len(ok_tables)} reconstructed of {len(res.tables)} located; "
         f"values: {len(res.values)} ({uncertain} extraction-uncertain, {with_metric} with a "
         "known metric)"),
        (f"- figures: {len(res.figures)} located, "
         f"{sum(bool(f.boxes) for f in res.figures)} with vector axes; "
         f"curves: {sum(len(f.curves) for f in res.figures)} "
         f"({sum(c.status == 'ok' for f in res.figures for c in f.curves)} calibrated)"),
        "",
        "## Coverage",
        "",
        "| detector | result | tested | candidates | scope / reason |",
        "|---|---|---:|---:|---|",
    ]
    for r in res.runs:
        L.append(f"| `{r.detector_id}` | {r.result.value} | {r.n_tested} | {r.n_candidates} | "
                 f"{r.coverage_limit} |")
    prov = [f for f in res.findings if f.category.value == "provenance"]
    L += ["", f"- provenance (one hop): {len(prov)} cited baseline rows compared with their "
          "source" if prov else "- provenance: not run (use `paperaudit case run` with the "
          "cited papers available)", "",
          ("Not run in a single-paper run: publication status, cross-document "
           "fingerprints (use case run / set run), panel-level image crops."), ""]

    u = res.understanding
    if u.claim_card is not None or u.pending:
        L += ["## Claims (LLM proposal, quotes verified)", ""]
        if u.claim_card is not None:
            if u.claim_card.own_method_names:
                L.append(f"- own method: {', '.join(u.claim_card.own_method_names)}")
            for c in u.claim_card.claims:
                sup = f" — relies on {', '.join(c.supports)}" if c.supports else ""
                L.append(f"- {'**core** ' if c.core else ''}{c.statement}{sup}")
                L.append(f"  > {c.quote}")
        if u.pending:
            L.append(f"- {u.pending} LLM task(s) waiting for an answer "
                     "(`paperaudit tasks list`); this report was built without them")
        if res.llm_labelled:
            L.append(f"- {res.llm_labelled} values got a metric/own-method label from the LLM "
                     "(findings that depend on them require human review)")
        L += [f"- {n}" for n in u.notes]
        L.append("")

    L += ["## Open findings", ""]
    if not open_f:
        L += ["None at the tested scope.", ""]
    for f in open_f:
        L += _fmt_finding(f)

    ds = direction_summary(res.roots)
    L += ["## Direction by root cause", "",
          (f"{len(res.roots)} root cause(s) behind the open findings: **{ds['favours']} favour "
           f"the authors**, {ds['against']} go against them, {ds['mixed']} mixed, "
           f"{ds['unknown']} direction unknown; {ds['benign_evidence']} with text evidence of a "
           "misprint."), ""]
    for rc in res.roots:
        ids = ", ".join(f.finding_id for f in rc.findings)
        extra = " · text agrees with recomputation" if rc.benign_evidence else ""
        L.append(f"- **{rc.key}** — {rc.direction}{extra} ({ids})")
    refuted = sum(f.refuter.contested for f in res.findings)
    L += ["", (f"Refuter: {'not run' if not res.refuter_ran else f'{refuted} contested'}"
               f"{f'; {res.refuter_pending} refuter task(s) pending' if res.refuter_pending else ''}"
               f". Human decisions applied: {res.decisions}."), "",
          "## Intent", "",
          ("Not decided by this tool. Read the direction counts with the provenance (P), "
           "recurrence across papers (R, `paperaudit set run`) and whether benign explanations "
           "are exhausted (E)."), ""]

    if closed_f:
        L += ["## Explained or informational", ""]
        for f in closed_f:
            where = "; ".join(a.locator for a in f.anchors)
            why = f.benign_explanations_tried[-1] if f.benign_explanations_tried else ""
            L.append(f"- [{f.severity.value}] {f.finding_id} `{f.detector}` — {where}: "
                     f"{f.observed}. {why}")
        L.append("")

    L += ["## Extraction notes", ""]
    for t in res.tables:
        flag = "" if t.status == "ok" else f" — **{t.status}**"
        L.append(f"- {t.id} (p.{', '.join(map(str, t.pages))}): {len(t.rows)} rows × "
                 f"{t.n_cols} cols{flag}")
        L += [f"  - {n}" for n in t.notes]
    for fig in res.figures:
        if not fig.boxes:
            continue
        axes = "; ".join(f"panel {k}: x {b.x_axis.scale or 'uncalibrated'}, "
                         f"y {b.y_axis.scale or 'uncalibrated'}" for k, b in enumerate(fig.boxes))
        L.append(f"- {fig.figure} (p.{fig.page}): {len(fig.curves)} curves — {axes}")
        fig_notes = {n for b in fig.boxes for n in [*b.x_axis.notes, *b.y_axis.notes]}
        L += [f"  - {n}" for n in sorted(fig_notes)]
        L += [f"  - {n}" for n in fig.notes]
    L += [f"- {n}" for n in res.layout_notes]
    L.append("")
    path.write_text("\n".join(L), "utf-8")
    return path
