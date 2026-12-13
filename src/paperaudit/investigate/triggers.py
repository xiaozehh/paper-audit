"""Expansion triggers (design.md §7, triggers.yaml).

Expansion to an author's or group's other papers needs a reason found in the evidence, not
suspicion of a person:

- **X1** — the seed paper has an A-level finding: an open finding of severity major or critical
  (a confirmed inconsistency, or a candidate the reviewer has not dismissed).
- **X4** — a cross-document match lands on a main result: a provenance or paper-set finding
  linked to a core claim of the seed.

Without a trigger, ``investigate candidates`` refuses unless the user gives a written reason,
which is logged on every expansion edge as a manual trigger.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CLOSED = {"explained_benign", "pass_at_tested_scope", "not_run", "downgraded"}
A_LEVEL = {"major", "critical"}
CROSS_DOC = ("provenance.", "corpus.", "fp.")


@dataclass
class Trigger:
    rule: str           # X1 | X4 | manual
    finding: str | None
    reason: str


def _load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text("utf-8"))
    return list(data["findings"] if isinstance(data, dict) else data)


def _open(f: dict[str, Any]) -> bool:
    review = (f.get("human_review") or {}).get("decision")
    return f.get("status") not in CLOSED and review != "false_positive"


def find_triggers(case: Path) -> list[Trigger]:
    work = case / "work"
    out: list[Trigger] = []
    seed_findings: list[dict[str, Any]] = []
    for p in sorted(work.glob("*/findings.json")):
        if p.parent.name != "set":
            seed_findings += _load(p)
    for f in seed_findings:
        if not _open(f):
            continue
        cross = len({a.get("doc_id") for a in f.get("anchors", [])}) > 1 or \
            str(f.get("detector", "")).startswith(CROSS_DOC)
        core = bool((f.get("extra") or {}).get("core"))
        if cross and core:
            out.append(Trigger("X4", f.get("id"), f"cross-document match on a core result: "
                                                 f"{str(f.get('observed', ''))[:120]}"))
        elif f.get("severity") in A_LEVEL:
            out.append(Trigger("X1", f.get("id"), f"{f.get('severity')} finding in the seed: "
                                                 f"{str(f.get('observed', ''))[:120]}"))
    for f in _load(work / "set" / "findings.json"):
        if _open(f) and (f.get("extra") or {}).get("core"):
            out.append(Trigger("X4", f.get("id"), "paper-set match on a core result"))
    return out


def require_triggers(case: Path, manual_reason: str | None) -> list[Trigger]:
    found = find_triggers(case)
    if found:
        return found
    if manual_reason:
        return [Trigger("manual", None, manual_reason)]
    raise ValueError(
        "no expansion trigger: the seed has no open major/critical finding (X1) and no "
        "cross-document match on a core result (X4). Run `paperaudit case run` and review "
        "first, or pass --reason to expand anyway (logged).")
