"""Case directory layout (design.md §7)."""

from __future__ import annotations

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


def case_pdfs(case_dir: str | Path) -> list[Path]:
    """PDFs available to a case: fetched sources first, then files the user dropped in inbox/."""
    d = Path(case_dir)
    return sorted((d / "sources").glob("*.pdf")) + sorted((d / "inbox").glob("*.pdf"))


def run_case(case_dir: str | Path, provider: Any = None) -> dict[str, Any]:
    """Audit every PDF of a case with the case's LLM mode. Idempotent: rerun after answering
    agent tasks to complete the report. Returns the state written to ``state.json``."""
    import json

    from .llm import CachedProvider, get_provider
    from .llm.tasks import Resolver, TaskStore
    from .pipeline import run_pdf

    d = Path(case_dir)
    meta = yaml.safe_load((d / "case.yaml").read_text("utf-8"))
    mode = meta.get("mode", "agent-hosted")
    store = TaskStore(d)
    if mode == "api":
        provider = CachedProvider(provider or get_provider("annotator"), d / "logs" / "llm_cache")
    resolver = Resolver(mode=mode, store=store, provider=provider)
    docs = []
    for pdf in case_pdfs(d):
        res = run_pdf(pdf, d / "work" / pdf.stem, resolver=resolver)
        docs.append({"pdf": str(pdf), "doc_id": res.doc_id, "report": str(res.report),
                     "open_findings": len(res.open_findings),
                     "pending_tasks": res.understanding.pending})
    pending = store.pending()
    state = {
        "status": ("no_documents" if not docs else
                   "waiting_for_agent" if pending else "complete"),
        "mode": mode, "documents": docs, "pending_tasks": [t["id"] for t in pending],
        "llm_log": resolver.log,
    }
    (d / "state.json").write_text(json.dumps(state, indent=1, ensure_ascii=False), "utf-8")
    return state
