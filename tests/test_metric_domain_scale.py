"""A unitless percentage metric may be written 0–100 or 0–1; only values impossible under both
readings are findings."""
from __future__ import annotations

from decimal import Decimal

from paperaudit.detectors.base import DetectorContext
from paperaudit.detectors.t0.metric_domain import MetricDomain
from paperaudit.models import Anchor, LedgerValue


def _ctx(raws: list[str]) -> DetectorContext:
    vals = [LedgerValue(value_id=f"d:T1:r{i}c1", doc_id="d", raw=r, parsed=Decimal(r), metric="accuracy",
                  anchor=Anchor(doc_id="d", page=1, locator=f"Table 1 row {i}", verbatim=r))
            for i, r in enumerate(raws)]
    return DetectorContext(doc_id="d", values=vals, available={"values", "metric_labels"})


def test_percent_and_fraction_readings_are_both_fine() -> None:
    run = MetricDomain().run(_ctx(["76.51", "0.83", "99.9"]))
    assert run.findings == [] and run.n_tested == 3


def test_impossible_under_both_readings() -> None:
    run = MetricDomain().run(_ctx(["76.51", "104.2", "-3.1", "88.0", "90.1", "70.2"]))
    assert sorted(f.observed.split("= ")[-1] for f in run.findings) == ["-3.1", "104.2"]
