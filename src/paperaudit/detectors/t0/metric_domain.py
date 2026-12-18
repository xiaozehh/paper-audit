"""range.metric_domain — values outside the mathematically possible domain of a metric.

Example: BD-rate is a relative bitrate change and cannot be below −100 %.

A value is flagged only if its whole display-precision interval lies outside the domain,
so rounding can never trigger a hit. Direction (D / D-) is assigned only when the value
belongs to the authors' own method (``is_own_method``) and the metric's better direction
is known; otherwise direction stays unknown.

Common benign explanations: the column is a different metric than its header suggests;
a sign convention differs; the value is a typo. These go to ``benign_explanations_tried``
for the reviewer to address.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from typing import Any

import yaml

from ...extract.numparse import parse_number
from ...models import (
    Category,
    DetectorRun,
    Direction,
    Finding,
    IntentTag,
    Severity,
    Status,
    Tier,
)
from ..base import DetectorContext, register


@lru_cache(maxsize=1)
def load_metrics() -> dict[str, dict]:
    text = resources.files("paperaudit.config").joinpath("metrics.yaml").read_text("utf-8")
    data = yaml.safe_load(text)["metrics"]
    index: dict[str, dict] = {}
    for name, spec in data.items():
        spec = dict(spec, name=name)
        for key in [name, *spec.get("aliases", [])]:
            index[key.lower()] = spec
    return index


def _column(value_id: str) -> str:
    """'doc:Table 3:r4c2' → 'doc:Table 3:c2' (values without a table position stay apart)."""
    return re.sub(r":r\d+c(\d+)$", r":c\1", value_id)


@register
class MetricDomain:
    id = "range.metric_domain.v1"
    tier = Tier.T0
    requires = frozenset({"values", "metric_labels"})
    description = "Values outside the possible domain of their metric"

    def applicable(self, ctx: DetectorContext) -> bool:
        return any(v.metric for v in ctx.values)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        metrics = load_metrics()
        tested, findings = 0, []
        hits_by_col: dict[str, list[Finding]] = {}
        size_by_col: dict[str, int] = {}
        amb_by_col: dict[str, list[tuple[Any, dict[str, Any]]]] = {}
        for v in ctx.values:
            if v.metric and v.extraction_status == "ok":
                size_by_col[_column(v.value_id)] = size_by_col.get(_column(v.value_id), 0) + 1
        for v in ctx.values:
            if not v.metric or v.parsed is None or v.extraction_status != "ok":
                continue
            spec = metrics.get(v.metric.lower())
            if spec is None:
                continue
            tested += 1
            pn = parse_number(v.raw)
            lo, hi = pn.interval() or (v.parsed, v.parsed)
            dmin = Decimal(str(spec["min"])) if spec.get("min") is not None else None
            dmax = Decimal(str(spec["max"])) if spec.get("max") is not None else None
            expected_unit = str(spec.get("unit", "")).strip().lower()
            observed_unit = (v.unit or "").strip().lower()
            factor = Decimal(1)
            ambiguous_scale = False
            if expected_unit in {"%", "percent", "percentage"}:
                if observed_unit in {"ratio", "fraction", "proportion"}:
                    factor = Decimal(100)
                elif (not observed_unit and dmin == 0 and dmax == 100):
                    # Papers commonly report percentages either as 0–100 or 0–1.
                    ambiguous_scale = True
            elif not expected_unit and observed_unit in {"%", "percent", "percentage"}:
                factor = Decimal("0.01")

            intervals = [(lo * factor, hi * factor)]
            if ambiguous_scale:
                intervals.append((lo * Decimal(100), hi * Decimal(100)))
            violations = [
                (dmin is not None and interval_hi < dmin,
                 dmax is not None and interval_lo > dmax)
                for interval_lo, interval_hi in intervals
            ]
            below = all(item[0] for item in violations)
            above = all(item[1] for item in violations)
            # A unitless value is impossible only if every reading (0–100 and 0–1) violates the
            # domain; one reading being fine (e.g. accuracy 76.5 as a percentage) is no finding.
            if ambiguous_scale and dmax is not None:
                amb_by_col.setdefault(_column(v.value_id), []).append((v, spec))
            if not (below or above):
                continue
            better = spec.get("better")            # "lower" | "higher" | None
            tags: list[IntentTag] = []
            direction = Direction()
            if v.is_own_method is not None and better:
                favourable = (below and better == "lower") or (above and better == "higher")
                good_for_authors = favourable if v.is_own_method else not favourable
                direction = Direction(
                    favors_authors=good_for_authors,
                    reason=f"{'own' if v.is_own_method else 'baseline'} value beyond the "
                           f"{'lower' if below else 'upper'} bound; {better} is better",
                )
                tags.append(IntentTag.D if good_for_authors else IntentTag.D_neg)

            bound = f"≥ {spec['min']}" if below else f"≤ {spec['max']}"
            finding = (Finding(
                finding_id=f"F-{uuid.uuid4().hex[:8]}",
                doc_id=v.doc_id,
                category=Category.numeric_inconsistency,
                status=Status.candidate,
                intent_tags=tags,
                severity=Severity.major,
                detector=self.id,
                anchors=[v.anchor],
                observed=f"{spec['name']} = {v.raw}",
                expected=f"{spec['name']} {bound} ({spec.get('note', '')})".strip(),
                direction=direction,
                benign_explanations_tried=[],
                missing=["confirm column metric and sign convention",
                         "confirm cell extraction against page render"],
                extra={"label_source": v.label_source},
            ))
            findings.append(finding)
            hits_by_col.setdefault(_column(v.value_id), []).append(finding)

        # Most of a column outside the domain means the label is wrong (another quantity or a
        # percent/fraction mix-up), not that the values are impossible.
        for col, hits in hits_by_col.items():
            n = size_by_col.get(col, 0)
            if n >= 3 and len(hits) > 0.5 * n:
                for f in hits:
                    f.status = Status.explained_benign
                    f.severity = Severity.info
                    f.intent_tags = []
                    f.benign_explanations_tried.append(
                        f"{len(hits)} of {n} values in this column are outside the domain: "
                        "the metric label is probably wrong for this column")
        # One column mixing 0–1 values with values above 1 for a unitless percentage metric:
        # some cells are probably fractions and others percentages (or a cell is misread).
        for col, items in amb_by_col.items():
            small = [v for v, _ in items if v.parsed is not None and 0 <= v.parsed <= 1]
            big = [v for v, _ in items if v.parsed is not None and 1 < v.parsed <= 100]
            if len(small) >= 2 and big and len(big) < len(small):
                spec = items[0][1]
                findings.append(Finding(
                    finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=ctx.doc_id,
                    category=Category.numeric_inconsistency, status=Status.candidate,
                    severity=Severity.minor, detector=self.id,
                    anchors=[v.anchor for v in big[:5]],
                    observed=(f"{spec['name']} column mixes {len(small)} values in 0–1 with "
                              + ", ".join(v.raw for v in big[:5])),
                    expected=f"one scale per column ({spec.get('note', '')})".strip(),
                    benign_explanations_tried=["each value is possible on one of the two scales"],
                    missing=["confirm whether the unitless value is a proportion or percentage",
                             "confirm cell extraction against page render"]))
        findings.sort(key=lambda f: f.status != Status.candidate)
        open_ = [f for f in findings if f.status == Status.candidate]
        return DetectorRun(
            run_id=uuid.uuid4().hex[:12], document_id=ctx.doc_id, detector_id=self.id,
            tier=self.tier,
            result=Status.candidate if open_ else Status.pass_at_tested_scope,
            n_tested=tested, n_candidates=len(open_),
            coverage_limit="values with a metric label known to metrics.yaml",
            findings=findings,
        )
