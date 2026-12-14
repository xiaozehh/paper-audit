"""Detector plugin interface and registry (design.md §4 M5)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar, cast, runtime_checkable

from ..models import DetectorRun, LedgerValue, Status, Tier


@dataclass
class DetectorContext:
    """What a detector may see. Populated by the orchestrator from the ledger."""

    doc_id: str
    values: list[LedgerValue] = field(default_factory=list)
    # reconstructed tables (paperaudit.extract.tables.Table); typed loosely to keep the
    # detector API free of the PDF stack
    tables: list[Any] = field(default_factory=list)
    # vector curves (paperaudit.extract.curves.Curve)
    curves: list[Any] = field(default_factory=list)
    # the document's text in reading order (for stated n, conditions, …)
    text: str = ""
    images: list[Any] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)
    # capabilities present, e.g. {"values", "metric_labels"}
    available: set[str] = field(default_factory=set)


@runtime_checkable
class Detector(Protocol):
    id: str
    tier: Tier
    requires: frozenset[str]
    description: str

    def applicable(self, ctx: DetectorContext) -> bool: ...
    def run(self, ctx: DetectorContext) -> DetectorRun: ...


_REGISTRY: dict[str, type[Detector]] = {}
T = TypeVar("T")


def register(cls: T) -> T:
    det_id = getattr(cls, "id", None)
    if not det_id:
        raise ValueError(f"{cls!r} has no id")
    if det_id in _REGISTRY:
        raise ValueError(f"duplicate detector id {det_id}")
    _REGISTRY[det_id] = cast("type[Detector]", cls)
    return cls


def all_detectors() -> dict[str, type[Detector]]:
    from . import t0  # noqa: F401  (import side effect: registration)

    return dict(_REGISTRY)


def execute(det: Detector, ctx: DetectorContext) -> DetectorRun:
    """Run a detector with honest bookkeeping: missing prerequisites → not_run, never pass."""
    missing = det.requires - ctx.available
    if missing or not det.applicable(ctx):
        return DetectorRun(
            run_id=uuid.uuid4().hex[:12], document_id=ctx.doc_id, detector_id=det.id,
            tier=det.tier, result=Status.not_run,
            coverage_limit=(f"missing prerequisites: {sorted(missing)}" if missing
                            else "not applicable"),
        )
    t0 = time.perf_counter()
    run = det.run(ctx)
    run.duration_ms = (time.perf_counter() - t0) * 1000
    return run


Factory = Callable[[], Detector]
