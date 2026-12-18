"""Independent evaluation (EVA-04).

Papers that played no part in designing rules are audited blind and measured on what the tool
can honestly claim:

* extraction accuracy (from a gold table set, :mod:`.extract_bench`);
* the share of candidates a human reviewer confirmed (``review_decision.jsonl``);
* the false-positive rate on known-negative papers (≥ minor findings per paper);
* time and LLM cost per paper (:mod:`.costs`).

There is no "fraud detection rate": the tool does not detect fraud, and the labels needed to
measure it do not exist.

Blinding: ``blind()`` copies PDFs under opaque ids and writes the key to a separate file, which
the reviewer should not open until decisions are recorded.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import yaml

SEVERE = {"minor", "major", "critical"}


def blind(manifest: str | Path, out_dir: str | Path, salt: str) -> Path:
    """Manifest: list of {pdf, group: negative|unknown|positive}. Returns the key path."""
    out = Path(out_dir)
    (out / "papers").mkdir(parents=True, exist_ok=True)
    key = {}
    for item in yaml.safe_load(Path(manifest).read_text("utf-8")):
        src = Path(item["pdf"])
        bid = "P" + hashlib.sha256((salt + src.read_bytes().hex()[:4096]).encode()).hexdigest()[:8]
        shutil.copyfile(src, out / "papers" / f"{bid}.pdf")
        key[bid] = {"pdf": str(src), "group": item.get("group", "unknown")}
    kpath = out / "KEY_do_not_open_before_review.json"
    kpath.write_text(json.dumps(key, indent=1), "utf-8")
    return kpath


def _decisions(run: Path) -> dict[str, str]:
    p = run / "review_decision.jsonl"
    out: dict[str, str] = {}
    if p.exists():
        for line in p.read_text("utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                out[d["finding"]] = d["decision"]
    return out


def evaluate(runs_dir: str | Path, key_path: str | Path) -> dict[str, Any]:
    """``runs_dir/<blind id>/`` holds each paper's run directory."""
    key = json.loads(Path(key_path).read_text("utf-8"))
    per: list[dict[str, Any]] = []
    for bid, info in sorted(key.items()):
        run = Path(runs_dir) / bid
        fpath = run / "findings.json"
        if not fpath.exists():
            per.append({"id": bid, "group": info["group"], "ran": False})
            continue
        findings = json.loads(fpath.read_text("utf-8"))
        severe = [f for f in findings if f.get("severity") in SEVERE]
        dec = _decisions(run)
        decided = [dec[f["finding_id"]] for f in severe if f["finding_id"] in dec]
        ms = 0
        log = run / "logs" / "audit_run.jsonl"
        if log.exists():
            ms = sum(json.loads(x).get("duration_ms", 0) for x in log.read_text("utf-8")
                     .splitlines() if x.strip())
        per.append({"id": bid, "group": info["group"], "ran": True, "severe": len(severe),
                    "reviewed": len(decided),
                    "confirmed": sum(d == "confirmed" for d in decided),
                    "detector_seconds": round(ms / 1000, 1)})
    ran = [p for p in per if p["ran"]]
    neg = [p for p in ran if p["group"] == "negative"]
    n_reviewed = sum(p["reviewed"] for p in ran)
    return {
        "papers": len(per), "ran": len(ran),
        "known_negative_papers": len(neg),
        "known_negative_fp_per_paper": (sum(p["severe"] for p in neg) / len(neg)) if neg else None,
        "known_negative_papers_with_any_fp": sum(p["severe"] > 0 for p in neg),
        "candidates_reviewed": n_reviewed,
        "candidate_confirm_rate": (sum(p["confirmed"] for p in ran) / n_reviewed)
        if n_reviewed else None,
        "mean_detector_seconds": (sum(p["detector_seconds"] for p in ran) / len(ran))
        if ran else None,
        "per_paper": per,
        "note": "no fraud-detection rate is reported; see paperaudit.eval.independent",
    }
