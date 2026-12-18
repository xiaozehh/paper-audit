"""consistency.text_vs_text (v1): the same result stated with two different values.

A metric statement is "<metric> [of|=|:] <number>" in running text (approximate statements
such as "≈2.7" are skipped: their precision is unknown). Two statements of the same metric are
paired only when

* they are far apart in the text (different passages; values compared inside one passage, such
  as a list of baselines, are never paired),
* their values differ beyond the printed precision of both, and
* a *companion* metric stated next to each has the identical printed value in both passages
  (e.g. the same SSIM) — evidence that both passages report the same experiment.

The pair is a candidate for a reader: a revised number that was not updated everywhere is the
usual benign cause.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from typing import Any

from ..extract.numparse import parse_number
from ..models import Anchor, Category, Finding, Severity, Status

DETECTOR = "consistency.text_vs_text.v1"
BASE = ["MAE", "RMSE", "MSE", "MAPE", "SSIM", "PSNR", "R2", "R²", "accuracy", "precision",
        "recall", "F1", "AUC", "mIoU", "IoU", "BLEU", "BD-rate", "fidelity", "efficiency",
        "error rate", "EER", "FID"]
NUM = r"[-−]?\d+(?:\.\d+)?"
GAP = 250        # characters between passages
WINDOW = 140     # companion metrics are looked for this far around a statement


def _pattern(names: list[str]) -> re.Pattern[str]:
    alt = "|".join(sorted((re.escape(n) for n in set(names)), key=len, reverse=True))
    return re.compile(rf"(?<![\w-])(?P<m>{alt})(?![\w-])\)?(?:\s*\([^()]{{1,40}}\))?\s*"
                      rf"(?:of|=|:|was|is|reaches|reached|achieves|achieved|values? of)?\s*"
                      rf"(?P<approx>[≈~∼]|about|approximately|around)?\s*\(?\s*"
                      rf"(?P<v>{NUM})(?!\d|\.\d)", re.IGNORECASE)


def _canon(metrics: dict[str, Any] | None) -> dict[str, str]:
    """Every name or alias (lower case) → one canonical metric name."""
    out = {n.lower().replace("²", "2"): n.lower().replace("²", "2") for n in BASE}
    for key, spec in (metrics or {}).items():
        name = str(spec.get("name", key) if isinstance(spec, dict) else key)
        aliases = (spec or {}).get("aliases", []) if isinstance(spec, dict) else []
        for n in [name, *aliases]:
            out[str(n).lower().replace("²", "2")] = name.lower()
    return out


def _names(metrics: dict[str, Any] | None) -> list[str]:
    return [n for n in _canon(metrics) if len(n) >= 2]


def statements(text: str, names: list[str],
               canon: dict[str, str] | None = None) -> list[dict[str, Any]]:
    out = []
    canon = canon or {}
    for m in _pattern(names).finditer(text):
        if m.group("approx"):
            continue
        raw = m.group("v").replace("−", "-")
        pn = parse_number(raw)
        if pn.value is None:
            continue
        name = m.group("m").lower().replace("²", "2")
        out.append({"metric": canon.get(name, name), "raw": raw, "pos": m.start(),
                    "iv": pn.interval() or (pn.value, pn.value), "verbatim": m.group(0)})
    return out


def _apart(a: tuple[Decimal, Decimal], b: tuple[Decimal, Decimal]) -> bool:
    return a[1] < b[0] or b[1] < a[0]


def apply(doc_id: str, text: str, metrics: dict[str, Any] | None = None) -> list[Finding]:
    st = statements(text, _names(metrics), _canon(metrics))
    findings: list[Finding] = []
    seen: set[tuple[str, str, str]] = set()
    for i, a in enumerate(st):
        comp_a = {(s["metric"], s["raw"]) for s in st
                  if s is not a and abs(s["pos"] - a["pos"]) <= WINDOW and s["metric"] != a["metric"]}
        if not comp_a:
            continue
        for b in st[i + 1:]:
            if b["metric"] != a["metric"] or b["pos"] - a["pos"] < GAP:
                continue
            if not _apart(a["iv"], b["iv"]):
                continue
            comp_b = {(s["metric"], s["raw"]) for s in st if s is not b
                      and abs(s["pos"] - b["pos"]) <= WINDOW and s["metric"] != b["metric"]}
            shared = sorted(comp_a & comp_b)
            # the same metric must not take two values inside either passage (a comparison list)
            near_a = {s["raw"] for s in st if s["metric"] == a["metric"]
                      and abs(s["pos"] - a["pos"]) <= WINDOW}
            near_b = {s["raw"] for s in st if s["metric"] == b["metric"]
                      and abs(s["pos"] - b["pos"]) <= WINDOW}
            if not shared or len(near_a) > 1 or len(near_b) > 1:
                continue
            key = (a["metric"], a["raw"], b["raw"])
            if key in seen:
                continue
            seen.add(key)
            comp = ", ".join(f"{m} {v}" for m, v in shared)
            findings.append(Finding(
                finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id,
                category=Category.numeric_inconsistency, status=Status.candidate,
                severity=Severity.minor, detector=DETECTOR,
                anchors=[Anchor(doc_id=doc_id, locator=f"text: {a['verbatim'].strip()}",
                                verbatim=text[a["pos"]:a["pos"] + 80].replace("\n", " ")),
                         Anchor(doc_id=doc_id, locator=f"text: {b['verbatim'].strip()}",
                                verbatim=text[b["pos"]:b["pos"] + 80].replace("\n", " "))],
                observed=(f"{a['verbatim'].strip()} in one passage and "
                          f"{b['verbatim'].strip()} in another, both next to {comp}"),
                expected="one experiment reported with one value throughout the paper",
                benign_explanations_tried=["values compared inside one passage are not paired",
                                           "approximate (≈) statements are skipped"],
                missing=["do both passages describe the same test set and model?",
                         "which value matches the results table?"],
                extra={"metric": a["metric"], "values": [a["raw"], b["raw"]],
                       "companions": shared}))
    return findings
