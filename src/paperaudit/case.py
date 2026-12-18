"""Case directory layout (design.md §7)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from .ledger import open_ledger

SUBDIRS = ["sources", "inbox", "annotations", "findings", "logs", "logs/llm_cache", "report"]

NEEDS_TEMPLATE = """# Files needed for this case

The tool could not obtain the files below automatically. Place them in `inbox/`
(any file name; they are matched by content). Only supply files you are entitled to use.

| Priority | What | Why |
|---|---|---|
"""


def init_case(root: str | Path, case_id: str, seed: str | None, mode: str,
              suspicion: str = "") -> Path:
    if mode not in {"api", "agent-hosted"}:
        raise ValueError("mode must be 'api' or 'agent-hosted'")
    case_dir = Path(root) / case_id
    if case_dir.exists():
        raise FileExistsError(f"case already exists: {case_dir}")
    for sub in SUBDIRS:
        (case_dir / sub).mkdir(parents=True, exist_ok=True)
    meta = {
        "case_id": case_id,
        "seed": seed,
        "mode": mode,
        "user_suspicion": suspicion,
        "created_at": datetime.now(UTC).isoformat(),
        "budget": {"max_papers": 30, "max_llm_usd": None},
    }
    (case_dir / "case.yaml").write_text(yaml.safe_dump(meta, allow_unicode=True, sort_keys=False),
                                        encoding="utf-8")
    (case_dir / "needs.md").write_text(NEEDS_TEMPLATE, encoding="utf-8")
    open_ledger(case_dir / "ledger.sqlite").close()
    return case_dir


SI_NAME = re.compile(r"(^|[^a-z])(si|esi|supp|suppl|supplement(ary)?|mmc\d*)([^a-z]|$)",
                     re.IGNORECASE)


def case_pdfs(case_dir: str | Path) -> list[Path]:
    """PDFs available to a case: fetched sources first, then files the user dropped in inbox/."""
    d = Path(case_dir)
    return sorted((d / "sources").glob("*.pdf")) + sorted((d / "inbox").glob("*.pdf"))


def main_pdf(pdfs: list[Path], meta: dict[str, Any]) -> Path:
    """Without ``main:``, the first PDF that is not supplementary material (by name or ``si:``);
    sorting alone would put ``x-SI.pdf`` before ``x.pdf``."""
    si_names = set(meta.get("si") or [])
    return next((p for p in pdfs if p.name not in si_names and not SI_NAME.search(p.stem)),
                pdfs[0])


def run_case(case_dir: str | Path, provider: Any = None) -> dict[str, Any]:
    """Audit a case: the main paper in its LLM mode, then one-hop provenance of cited baselines.

    The main paper is ``main:`` in case.yaml (a file name in sources/ or inbox/) or the first PDF.
    Other PDFs are matched to the main paper's references; missing cited papers are fetched
    when an open copy exists (PAPERAUDIT_MAILTO set and online) or listed in needs.md.
    Idempotent: rerun after answering agent tasks or adding files.
    """
    import json
    import os

    from .acquire.http import HttpClient
    from .acquire.oa import Fetch, fetch_reference, match_inbox, write_needs
    from .extract.captions import locate
    from .extract.layout import analyze_document
    from .extract.pdf import PdfDocument
    from .extract.tables import extract_tables
    from .llm import CachedProvider, get_provider
    from .llm.tasks import Resolver, TaskStore
    from .pipeline import run_pdf, save_findings
    from .provenance.match import provenance_findings
    from .provenance.references import baseline_citations, parse_references
    from .review import adjudicate

    d = Path(case_dir)
    meta = yaml.safe_load((d / "case.yaml").read_text("utf-8"))
    mode = meta.get("mode", "agent-hosted")
    store = TaskStore(d)
    if mode == "api":
        provider = CachedProvider(provider or get_provider("annotator"), d / "logs" / "llm_cache")
    resolver = Resolver(mode=mode, store=store, provider=provider)
    pdfs = case_pdfs(d)
    if not pdfs:
        state: dict[str, Any] = {"status": "no_documents", "mode": mode, "documents": []}
        (d / "state.json").write_text(json.dumps(state, indent=1), "utf-8")
        return state
    main = next((p for p in pdfs if p.name == meta.get("main")), None) or main_pdf(pdfs, meta)
    refuter = None
    if mode == "agent-hosted":
        refuter = Resolver(mode=mode, store=store)
    else:
        from .llm import ProviderError
        try:
            refuter = Resolver(mode="api", store=store, provider=CachedProvider(
                get_provider("refuter"), d / "logs" / "llm_cache"))
        except ProviderError:
            refuter = None
    res = run_pdf(main, d / "work" / main.stem, resolver=resolver, refuter=refuter)

    # ── supplementary files: audited too, and compared with the main paper ──
    si_names = set(meta.get("si") or [])
    si = [p for p in pdfs if p != main and (p.name in si_names or SI_NAME.search(p.stem))]
    si_state = []
    if si:
        from .fingerprint.corpus import compare, paper_from_result

        main_fp = paper_from_result(main, res)
        cross: list[Any] = []
        for p in si:
            r = run_pdf(p, d / "work" / p.stem, doc_id=f"{res.doc_id}-SI-{p.stem[:20]}")
            si_state.append({"pdf": str(p), "doc_id": r.doc_id, "report": str(r.report),
                             "open_findings": len(r.open_findings)})
            cross += compare([main_fp, paper_from_result(p, r)])
        if cross:
            for f in cross:
                f.extra["main_vs_si"] = True
            res.findings.extend(cross)
            save_findings(res)

    # ── provenance, one hop ──
    refs = parse_references(res.layout)
    cites = baseline_citations(res.tables)
    from .provenance.prior import shared_data_refs
    from .understand.core import document_text

    shared = {n: why for n, why in shared_data_refs(document_text(res.layout)).items()
              if n in refs.entries}
    wanted_nums = sorted({n for c in cites for n in c.refs if n in refs.entries} | set(shared),
                         key=int)
    wanted = {n: refs.entries[n] for n in wanted_nums}
    others = [p for p in pdfs if p != main and p not in si]
    have = match_inbox(wanted, others)
    http = HttpClient(d / "logs" / "http") if os.environ.get("PAPERAUDIT_MAILTO") else None
    fetches: list[tuple[Any, str, Fetch]] = []

    # ── ACQ-05: is the main PDF the paper the case names? ──
    from .acquire.versions import check_identity

    ident = check_identity(main, meta.get("doi"), meta.get("title"))
    if not ident.ok:
        res.layout_notes.append(f"identity check failed: {ident.reason}")

    # ── publication status of the main paper (retraction, correction, concern) ──
    status_note = "not run: set doi: in case.yaml and PAPERAUDIT_MAILTO"
    seed_v = str(meta.get("seed") or "")
    doi = meta.get("doi") or (seed_v if re.match(r"^(https?://doi\.org/)?10\.\d{4,}/", seed_v)
                              else None)
    if doi and http is not None:
        from .acquire.metadata import CrossrefClient
        from .acquire.status import status_findings

        w = CrossrefClient(http).work(str(doi))
        if w is None:
            status_note = f"Crossref has no record for {doi}"
        else:
            sf = status_findings(res.doc_id, w)
            status_note = f"{len(w.updates)} notice(s) on Crossref"
            if sf:
                res.findings.extend(sf)
                save_findings(res)
    for n, e in wanted.items():
        why = ", ".join(sorted({f"{c.table} row {c.row!r}" for c in cites if n in c.refs}))
        if n in shared:
            why = (why + "; " if why else "") + f"shared data/setup: “{shared[n][:120]}”"
        if n in have:
            fetches.append((e, why, Fetch(n, e.doi, "inbox", have[n])))
            continue
        f = fetch_reference(e, http, os.environ.get("PAPERAUDIT_MAILTO"), d / "sources")
        if f.path:
            have[n] = f.path
        fetches.append((e, why, f))
    cited_tables = {}
    for n, pdf in have.items():
        with PdfDocument(pdf) as doc:
            layout = analyze_document(doc)
            cited_tables[n] = extract_tables(layout, locate(doc, layout), doc)
    pf = adjudicate(provenance_findings(res.doc_id, res.tables, cites, cited_tables))
    if pf:
        res.findings.extend(pf)
        save_findings(res)
    write_needs(d / "needs.md", fetches)
    from .acquire.pubpeer import needs_section
    pp_dois = [str(doi)] if doi else []
    pp_dois += [e.doi for e, _, _ in fetches if getattr(e, "doi", None)]
    with (d / "needs.md").open("a", encoding="utf-8") as fh:
        fh.write(needs_section(pp_dois))

    retired = store.retire_unrequested()
    pending = store.pending()
    state = {
        "retired_tasks": retired,
        "status": "waiting_for_agent" if pending else "complete",
        "mode": mode,
        "documents": [{"pdf": str(main), "doc_id": res.doc_id, "report": str(res.report),
                       "open_findings": len(res.open_findings),
                       "pending_tasks": res.understanding.pending}],
        "supplementary": si_state,
        "publication_status": status_note,
        "identity_check": {"ok": ident.ok, "reason": ident.reason},
        "pending_tasks": [t["id"] for t in pending],
        "provenance": {"reference_style": refs.style, "cited_baselines": len(cites),
                       "shared_data_refs": sorted(shared, key=int),
                       "references_wanted": wanted_nums,
                       "available": sorted(have, key=int),
                       "missing": [f.ref for _, _, f in fetches if f.ref not in have],
                       "findings": len(pf)},
        "llm_log": resolver.log,
    }
    (d / "state.json").write_text(json.dumps(state, indent=1, ensure_ascii=False), "utf-8")
    return state
