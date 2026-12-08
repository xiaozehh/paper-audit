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

import uuid
from decimal import Decimal
from functools import lru_cache
from importlib import resources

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
            scale_uncertain = ambiguous_scale and any(
                item != violations[0] for item in violations[1:]
            )
            if scale_uncertain:
                below = above = False
            if not (below or above) and not scale_uncertain:
                continue
            better = spec.get("better")            # "lower" | "higher" | None
            tags: list[IntentTag] = []
            direction = Direction()
            if scale_uncertain:
                bound = f"{spec.get('min', '−∞')}–{spec.get('max', '∞')}"
                findings.append(Finding(
                    finding_id=f"F-{uuid.uuid4().hex[:8]}",
                    doc_id=v.doc_id,
                    category=Category.numeric_inconsistency,
                    status=Status.candidate,
                    intent_tags=[],
                    severity=Severity.minor,
                    detector=self.id,
                    anchors=[v.anchor],
                    observed=f"{spec['name']} = {v.raw}",
                    expected=(f"{spec['name']} {bound} in {spec.get('unit', 'ratio')} "
                              f"units ({spec.get('note', '')})".strip()),
                    direction=Direction(),
                    benign_explanations_tried=[],
                    missing=["confirm whether the unitless value is a proportion or percentage",
                             "confirm column metric and sign convention",
                             "confirm cell extraction against page render"],
                ))
                continue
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
            findings.append(Finding(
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
            ))
        return DetectorRun(
            run_id=uuid.uuid4().hex[:12], document_id=ctx.doc_id, detector_id=self.id,
            tier=self.tier,
            result=Status.candidate if findings else Status.pass_at_tested_scope,
            n_tested=tested, n_candidates=len(findings),
            coverage_limit="values with a metric label known to metrics.yaml",
            findings=findings,
        )
