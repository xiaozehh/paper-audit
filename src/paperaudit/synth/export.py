"""Machine-readable report and evidence package (SYN-03 report.json, SYN-04).

report.json mirrors REPORT.md: coverage per detector (including not_run and why), root causes
with their direction, open and explained findings, and an ``intent`` section that is always
empty — intent is a human judgement.

The evidence package is a zip of a run directory's audit outputs with a sha256 manifest and a
notice that it is for personal verification, not an accusation.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from ..review.triage import direction_summary

NOTICE = ("This package records automated checks and a reviewer's decisions on one or more "
          "papers. Candidates are not findings of misconduct; every item lists the benign "
          "explanations tried and what is still missing. Intent is not assessed.\n")
INCLUDE = ("findings.json", "report/REPORT.md", "report/report.json", "quantities.yaml",
           "review_decision.jsonl", "ledger.sqlite", "tables.json", "curves.json")


def report_json(res: Any) -> Path:
    def fd(f: Any) -> dict[str, Any]:
        return json.loads(f.model_dump_json())

    data = {
        "doc_id": res.doc_id, "pdf": str(res.pdf), "sha256": res.sha256,
        "coverage": [{"detector": r.detector_id, "result": str(r.result.value),
                      "n_tested": r.n_tested, "n_candidates": r.n_candidates,
                      "coverage_limit": r.coverage_limit} for r in res.runs],
        "direction": direction_summary(res.roots),
        "root_causes": [{"key": rc.key, "direction": rc.direction,
                         "findings": [f.finding_id for f in rc.findings]} for rc in res.roots],
        "open_findings": [fd(f) for f in res.open_findings],
        "explained": [fd(f) for f in res.findings if f not in res.open_findings],
        "intent": None,
    }
    path = res.out_dir / "report" / "report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), "utf-8")
    return path


def export_package(run_dirs: list[Path], dest: Path) -> Path:
    files: list[tuple[Path, str]] = []
    for d in run_dirs:
        for name in INCLUDE:
            p = d / name
            if p.exists():
                files.append((p, f"{d.name}/{name}"))
        for p in sorted((d / "evidence").glob("*.png")) if (d / "evidence").is_dir() else []:
            files.append((p, f"{d.name}/evidence/{p.name}"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    manifest = []
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for p, arc in files:
            data = p.read_bytes()
            manifest.append(f"{hashlib.sha256(data).hexdigest()}  {arc}")
            z.writestr(arc, data)
        z.writestr("MANIFEST.sha256", "\n".join(manifest) + "\n")
        z.writestr("NOTICE.txt", NOTICE)
    return dest


def verify_package(path: Path) -> list[str]:
    """Names whose content no longer matches the manifest (empty = intact)."""
    bad = []
    with zipfile.ZipFile(path) as z:
        for line in z.read("MANIFEST.sha256").decode().splitlines():
            digest, arc = line.split("  ", 1)
            if hashlib.sha256(z.read(arc)).hexdigest() != digest:
                bad.append(arc)
    return bad
