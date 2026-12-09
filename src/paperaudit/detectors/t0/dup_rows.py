"""dup.table_rows — identical numeric vectors in different rows or columns.

Two rows (within a table or across tables) whose numeric cells read identically, character for
character, are reported when the vector carries enough information to make coincidence unlikely:
at least three cells, at least three of them with three or more significant digits, and not all of
them trivial (0, 1, 100). The same is done for columns within one table (at least four cells).

Repeating a row is often legitimate — the full model appears in the main table and again in the
ablation table, or a baseline is copied from its paper. So:

* same (normalised) row label → status ``candidate``, severity info, "same configuration
  reported twice" listed as a benign explanation;
* different labels → severity major, intent tag P is left for the provenance step (P needs the
  disclosure / identity questions answered first).
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from ...models import Category, DetectorRun, Severity, Status, Tier
from ..base import DetectorContext, register
from ..tablekit import cell_anchor, make_run, new_finding, norm

TRIVIAL = {"0", "1", "100", "0.0", "1.0", "100.0", "0.00", "1.00", "100.00"}


def _sig_digits(raw: str) -> int:
    digits = re.sub(r"\D", "", raw).lstrip("0")
    return len(digits)


def informative(raws: list[str]) -> bool:
    if len(raws) < 3:
        return False
    if all(r in TRIVIAL for r in raws):
        return False
    return sum(_sig_digits(r) >= 3 for r in raws) >= 3


def _clean(raw: str) -> str:
    return raw.replace("−", "-").replace(" ", "")


def _label(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", norm(text)).strip()


@register
class DupTableRows:
    id = "dup.table_rows.v1"
    tier = Tier.T0
    requires = frozenset({"tables"})
    description = "Identical numeric row/column vectors within and across tables"

    def applicable(self, ctx: DetectorContext) -> bool:
        return any(t.status == "ok" for t in ctx.tables)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        tested, findings = 0, []
        seen: dict[tuple[str, ...], list[tuple[Any, Any]]] = defaultdict(list)
        for t in ctx.tables:
            if t.status != "ok":
                continue
            for r in t.rows:
                cells = [c for c in r.cells[1:] if c.status == "ok" and c.value is not None]
                raws = [_clean(c.raw) for c in cells]
                if not informative(raws):
                    continue
                tested += 1
                seen[tuple(raws)].append((t, r))
        for _vec, hits in seen.items():
            if len(hits) < 2:
                continue
            first_t, first_r = hits[0]
            for t, r in hits[1:]:
                same_label = _label(r.key) == _label(first_r.key)
                anchors = [cell_anchor(ctx.doc_id, tt, rr, rr.cells[0]) for tt, rr in
                           ((first_t, first_r), (t, r))]
                findings.append(new_finding(
                    ctx.doc_id, self.id,
                    category=Category.data_reuse,
                    status=Status.explained_benign if same_label else Status.candidate,
                    severity=Severity.info if same_label else Severity.minor,
                    anchors=anchors,
                    observed=(f"{first_t.id} row {first_r.key!r} and {t.id} row {r.key!r} have "
                              f"identical values: {' '.join(_vec)}"),
                    expected="different rows report different measurements",
                    benign_explanations_tried=(
                        ["same configuration reported in two places (label matches)"]
                        if same_label else
                        ["not excluded: one run shared by two experimental series under "
                         + "different labels"]),
                    missing=["is the repetition disclosed (e.g., 'from Table 2', 'reported in "
                             + "[n]')?",
                             "do the two rows describe the same sample/configuration?"],
                ))
        col_tested, col_findings = self._columns(ctx)
        return make_run(self, ctx.doc_id, tested + col_tested, findings + col_findings,
                        "rows with ≥3 informative numeric cells; columns with ≥4")

    def _columns(self, ctx: DetectorContext) -> tuple[int, list[Any]]:
        tested, findings = 0, []
        for t in ctx.tables:
            if t.status != "ok" or len(t.rows) < 4:
                continue
            vecs: dict[tuple[str, ...], list[int]] = defaultdict(list)
            for c in range(1, len(t.columns)):
                cells = [r.cells[c] for r in t.rows if c < len(r.cells)]
                if any(x.status != "ok" or x.value is None for x in cells):
                    continue
                raws = [_clean(x.raw) for x in cells]
                if len(raws) < 4 or not informative(raws):
                    continue
                tested += 1
                vecs[tuple(raws)].append(c)
            for vec, cols in vecs.items():
                if len(cols) < 2:
                    continue
                a, b = cols[0], cols[1]
                r0 = t.rows[0]
                findings.append(new_finding(
                    ctx.doc_id, self.id,
                    category=Category.data_reuse,
                    severity=Severity.major,
                    anchors=[cell_anchor(ctx.doc_id, t, r0, r0.cells[a]),
                             cell_anchor(ctx.doc_id, t, r0, r0.cells[b])],
                    observed=(f"{t.id} columns {t.columns[a]!r} and {t.columns[b]!r} are "
                              f"identical: {' '.join(vec)}"),
                    expected="different columns report different quantities",
                    missing=["do the two columns describe the same condition?"],
                ))
        return tested, findings
