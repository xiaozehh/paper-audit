"""Shared helpers for table detectors: precision intervals, finding construction, direction."""

from __future__ import annotations

import re
import uuid
from decimal import Decimal
from typing import Any

from ..extract.numparse import parse_number
from ..models import (
    Anchor,
    Category,
    DetectorRun,
    Direction,
    Finding,
    IntentTag,
    Severity,
    Status,
    Tier,
)

Interval = tuple[Decimal, Decimal]


def cell_interval(cell: Any) -> Interval | None:
    """Display-precision interval of a numeric table cell, or None if not usable."""
    if cell is None or cell.value is None or cell.status != "ok":
        return None
    pn = parse_number(cell.raw)
    iv = pn.interval() if pn.value is not None else None
    if iv is not None and pn.value == cell.value:
        return iv
    if cell.decimals is None:
        return None
    half = Decimal(5) * Decimal(10) ** (-cell.decimals - 1)
    return (cell.value - half, cell.value + half)


def shown(cell: Any) -> str:
    """Cell text as read after joining split signs / letter-spaced decimals."""
    from ..extract.tables import _join_sign
    return _join_sign(cell.raw)


def ulp(iv: Interval) -> Decimal:
    """Unit in the last displayed place."""
    return iv[1] - iv[0]


def gap(a: Interval, b: Interval) -> Decimal:
    """Distance between two intervals (0 if they overlap)."""
    if a[1] < b[0]:
        return b[0] - a[1]
    if b[1] < a[0]:
        return a[0] - b[1]
    return Decimal(0)


def cell_anchor(doc_id: str, table: Any, row: Any, cell: Any) -> Anchor:
    col = table.columns[cell.col] if cell.col < len(table.columns) else f"col{cell.col}"
    return Anchor(doc_id=doc_id, page=row.page, bbox=cell.bbox,
                  locator=f"{table.id}, row {row.key!r}, col {col!r}", verbatim=cell.raw)


def direction_for(reported_better: bool | None, own: bool | None,
                  what: str) -> tuple[Direction, list[IntentTag]]:
    """Map 'the reported value looks better than it should' + ownership to D / D-.

    ``reported_better`` is None when the metric's better direction is unknown.
    """
    if reported_better is None or own is None:
        return Direction(), []
    favours = reported_better if own else not reported_better
    reason = (f"{'own' if own else 'baseline'} {what} is "
              f"{'better' if reported_better else 'worse'} than recomputed")
    return Direction(favors_authors=favours, reason=reason), [IntentTag.D if favours
                                                              else IntentTag.D_neg]


def new_finding(doc_id: str, detector: str, **kw: Any) -> Finding:
    kw.setdefault("status", Status.candidate)
    kw.setdefault("severity", Severity.minor)
    kw.setdefault("category", Category.numeric_inconsistency)
    return Finding(finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id, detector=detector,
                   **kw)


def make_run(det: Any, doc_id: str, tested: int, findings: list[Finding],
             coverage: str) -> DetectorRun:
    tier: Tier = det.tier
    open_ = [f for f in findings if f.status == Status.candidate]
    return DetectorRun(
        run_id=uuid.uuid4().hex[:12], document_id=doc_id, detector_id=det.id, tier=tier,
        result=(Status.candidate if open_
                else Status.pass_at_tested_scope if tested else Status.not_run),
        n_tested=tested, n_candidates=len(open_),
        coverage_limit=coverage if tested else f"nothing testable; {coverage}",
        findings=findings,
    )


def last_segment(col_key: str) -> tuple[str, str]:
    """Split a joined column key 'Group / Sub' into (prefix, last segment)."""
    if " / " in col_key:
        prefix, last = col_key.rsplit(" / ", 1)
        return prefix, last
    return "", col_key


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()
