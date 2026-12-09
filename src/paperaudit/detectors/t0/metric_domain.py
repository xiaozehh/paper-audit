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
            below = dmin is not None and hi < dmin
            above = dmax is not None and lo > dmax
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
