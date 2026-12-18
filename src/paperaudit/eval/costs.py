"""Detector cost and yield (EVA-05): from audit logs and reviewer decisions, per detector —
runs, how often it could not run, time, candidates, and what reviewers decided about them.
Used to move detectors between T0/T1/T2."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def collect(run_dirs: list[Path]) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = defaultdict(lambda: defaultdict(float))
    for d in run_dirs:
        log = d / "logs" / "audit_run.jsonl"
        if log.exists():
            for line in log.read_text("utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                det = r.get("detector") or r.get("detector_id")
                if not det:
                    continue
                s = stats[det]
                s["runs"] += 1
                s["not_run"] += r.get("result") == "not_run"
                s["seconds"] += float(r.get("duration_ms") or 0) / 1000
                s["tested"] += int(r.get("n_tested") or 0)
                s["candidates"] += int(r.get("n_candidates") or 0)
        fj = d / "findings.json"
        if fj.exists():
            data = json.loads(fj.read_text("utf-8"))
            for f in data["findings"] if isinstance(data, dict) else data:
                dec = (f.get("human_review") or {}).get("decision")
                if dec:
                    det = str(f.get("detector", "")).split(":")[0]
                    stats[det][f"review_{dec}"] += 1
    return {k: dict(v) for k, v in stats.items()}


def table(stats: dict[str, dict[str, Any]]) -> str:
    L = [("| detector | runs | not run | s/run | candidates | confirmed | false pos. | "
          "confirmed rate |"), "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for det, s in sorted(stats.items()):
        runs = s.get("runs", 0) or 0
        conf = s.get("review_confirmed", 0)
        fp = s.get("review_false_positive", 0)
        rate = f"{conf / (conf + fp):.0%}" if conf + fp else "—"
        L.append(f"| {det} | {runs:.0f} | {s.get('not_run', 0):.0f} | "
                 f"{(s.get('seconds', 0) / runs) if runs else 0:.2f} | "
                 f"{s.get('candidates', 0):.0f} | {conf:.0f} | {fp:.0f} | {rate} |")
    return "\n".join(L)
