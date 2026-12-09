"""Turn reconstructed table cells into ledger values (design.md §4 M4).

Each numeric cell becomes a :class:`LedgerValue` with an anchor (page, bbox, locator) and, where
the table makes it unambiguous, a metric, a method and an own-method flag:

* **metric** — a ``metrics.yaml`` name or alias found in the column key (word-bounded, longest
  match wins); if the column key names none, the row key; if neither does and the caption names
  exactly one metric, that one. Two different metrics in the same label → no metric.
* **method** — the row key (methods are usually rows). When the own-method marker sits in a
  column header instead, the column key is used.
* **is_own_method** — True when the row key or column key matches an own-method marker
  ("Ours", "proposed", "this work", …); False when another row/column of the same table carries
  the marker; None when the table has no marker at all.

Everything here is deterministic. An LLM may later propose better labels, but they are written as
separate proposals, never over these.
"""

from __future__ import annotations

import re
from functools import lru_cache
from importlib import resources
from typing import Any

import yaml

from ..models import Anchor, LedgerValue
from .tables import Table

OWN_METHOD = re.compile(
    r"\b(ours?|proposed|this\s+(work|paper|study)|our\s+(method|approach|model|scheme)|"
    r"present\s+(work|method))\b",
    re.IGNORECASE,
)
SUMMARY_KEY = re.compile(r"^\s*(avg\.?|average|mean|overall|total|sum)\b", re.IGNORECASE)


@lru_cache(maxsize=1)
def metric_specs() -> dict[str, dict[str, Any]]:
    """Metric name → spec, from ``config/metrics.yaml``."""
    text = resources.files("paperaudit.config").joinpath("metrics.yaml").read_text("utf-8")
    return {name: dict(spec, name=name) for name, spec in yaml.safe_load(text)["metrics"].items()}


@lru_cache(maxsize=1)
def _alias_patterns() -> list[tuple[re.Pattern[str], str, int]]:
    out = []
    for name, spec in metric_specs().items():
        for alias in {name, *spec.get("aliases", [])}:
            body = re.escape(alias).replace(r"\ ", r"[\s\-]?").replace(r"\-", r"[\s\-]?")
            out.append((re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", re.IGNORECASE),
                        name, len(alias)))
    return out


def metric_of(label: str) -> str | None:
    """The single metric named in ``label``, or None if none or several are named."""
    hits: list[tuple[int, int, str]] = []
    for pat, name, _ in _alias_patterns():
        hits.extend((m.start(), m.end(), name) for m in pat.finditer(label))
    # drop matches contained in a longer match (PSNR inside BD-PSNR)
    kept = [h for h in hits
            if not any(o != h and o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0])
                       for o in hits)]
    names = {n for _, _, n in kept}
    return names.pop() if len(names) == 1 else None


_UNIT = re.compile(r"\(([^()]*)\)")


def _unit_compatible(col_key: str, metric: str) -> bool:
    """A column whose header states a unit (in parentheses) that is not the metric's unit is not
    that metric, whatever the caption says ("Throughput (img/s)" in an accuracy table)."""
    units = [u.strip() for u in _UNIT.findall(col_key) if u.strip()]
    if not units:
        return True
    want = str(metric_specs()[metric].get("unit") or "").strip()
    return bool(want) and any(want == u or want in u.split() for u in units)


def is_own(label: str) -> bool:
    return bool(OWN_METHOD.search(label))


def table_values(doc_id: str, table: Table) -> list[LedgerValue]:
    """Ledger values for every numeric cell of ``table`` (uncertain cells included, flagged)."""
    if table.status != "ok" or not table.rows:
        return []
    caption_metric = metric_of(table.caption)
    if caption_metric is not None:
        # the caption's metric is only a fallback when nothing in the table states another unit
        labels = [*table.columns, *(c.raw for r in table.rows for c in r.cells
                                    if c.status == "text")]
        if not all(_unit_compatible(lab, caption_metric) for lab in labels):
            caption_metric = None
    own_rows = [r.index for r in table.rows if is_own(r.key)]
    own_cols = [i for i, c in enumerate(table.columns) if i > 0 and is_own(c)]
    col_metric = [metric_of(c) for c in table.columns]

    out: list[LedgerValue] = []
    for r in table.rows:
        row_metric = metric_of(r.key)
        for cell in r.cells:
            if cell.col == 0 or cell.value is None or cell.status not in ("ok",
                                                                          "extraction_uncertain"):
                continue
            col_key = table.columns[cell.col] if cell.col < len(table.columns) else f"col{cell.col}"
            metric = col_metric[cell.col] if cell.col < len(col_metric) else None
            if metric is None and row_metric is None and caption_metric is not None \
                    and _unit_compatible(col_key, caption_metric):
                metric = caption_metric
            metric = metric or row_metric
            if own_rows:
                own: bool | None = r.index in own_rows
                method = r.key
            elif own_cols:
                own = cell.col in own_cols
                method = col_key
            else:
                own, method = None, r.key
            out.append(LedgerValue(
                value_id=f"{doc_id}:{table.id}:r{r.index}c{cell.col}",
                doc_id=doc_id,
                raw=cell.raw,
                parsed=cell.value,
                decimals=cell.decimals,
                unit=cell.unit,
                metric=metric,
                method=method,
                is_own_method=own,
                anchor=Anchor(doc_id=doc_id, page=r.page, bbox=cell.bbox,
                              locator=f"{table.id}, row {r.key!r}, col {col_key!r}",
                              verbatim=cell.raw),
                extraction_status="ok" if cell.status == "ok" else "extraction_uncertain",
            ))
    return out


def all_table_values(doc_id: str, tables: list[Table]) -> list[LedgerValue]:
    return [v for t in tables for v in table_values(doc_id, t)]
