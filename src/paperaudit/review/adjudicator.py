"""Adjudicator (design.md §4 M9): deterministic rules over findings.

Each rule in ``config/rules.yaml`` names a function here (no ``eval``). A rule may cap or set
severity, add a flag or require human review; it never deletes a finding and never decides
intent. Applied rules are recorded in ``finding.extra['rules']`` with the rules version.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from importlib import resources
from typing import Any

import yaml

from ..models import Finding, IntentTag, Severity, Status

ORDER = [Severity.info, Severity.minor, Severity.major, Severity.critical]


def _no_anchor(f: Finding) -> bool:
    return not f.anchors or all(a.page is None for a in f.anchors)


def _extraction_uncertain(f: Finding) -> bool:
    return f.status == Status.extraction_uncertain or bool(f.extra.get("uses_uncertain_cells"))


def _critical_needs_benign_ruled_out(f: Finding) -> bool:
    return f.severity == Severity.critical and not f.benign_explanations_tried


def _refuter_contested(f: Finding) -> bool:
    return bool(f.refuter.contested)


def _manual_estimate(f: Finding) -> bool:
    return bool(f.extra.get("uses_manual_estimates"))


def _p_strong_requires_e(f: Finding) -> bool:
    return IntentTag.P in f.intent_tags and IntentTag.E not in f.intent_tags


def _llm_labels(f: Finding) -> bool:
    return bool(f.extra.get("label_source") == "llm")


CONDITIONS: dict[str, Callable[[Finding], bool]] = {
    "no_anchor": _no_anchor,
    "extraction_uncertain": _extraction_uncertain,
    "critical_needs_benign_ruled_out": _critical_needs_benign_ruled_out,
    "refuter_contested": _refuter_contested,
    "manual_estimate": _manual_estimate,
    "p_strong_requires_e": _p_strong_requires_e,
    "llm_labels": _llm_labels,
}


@lru_cache(maxsize=1)
def load_rules() -> tuple[str, list[dict[str, Any]]]:
    text = resources.files("paperaudit.config").joinpath("rules.yaml").read_text("utf-8")
    data = yaml.safe_load(text)
    return data["version"], data["rules"]


def adjudicate(findings: list[Finding]) -> list[Finding]:
    version, rules = load_rules()
    for f in findings:
        applied = []
        for rule in rules:
            cond = CONDITIONS.get(rule["id"])
            if cond is None or not cond(f):
                continue
            then = rule.get("then", {})
            if "max_severity" in then:
                cap = Severity(then["max_severity"])
                if ORDER.index(f.severity) > ORDER.index(cap):
                    f.severity = cap
            if "set_severity" in then:
                f.severity = Severity(then["set_severity"])
            if then.get("add_flag"):
                f.extra.setdefault("flags", []).append(then["add_flag"])
            if then.get("require_human"):
                f.extra["require_human"] = True
            applied.append(rule["id"])
        if applied:
            f.extra["rules"] = {"version": version, "applied": applied}
    return findings
