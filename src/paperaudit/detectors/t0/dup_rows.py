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
    # three 3-digit numbers, or two numbers with ≥4 significant digits, are unlikely to
    # coincide by chance
    return (sum(_sig_digits(r) >= 3 for r in raws) >= 3
            or sum(_sig_digits(r) >= 4 for r in raws) >= 2)


COND = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-\s*)?(d\b|dim\w*|D\b|dB|km|K\b|°C|h\b|nm|"
                  r"mm|MHz|GHz|runs?|iterations?|threshold\w*|levels?)", re.IGNORECASE)


LABEL_PREFIX = re.compile(r"^\s*(?:Supplementary\s+)?(?:Table|TABLE|Tab\.?)\s*S?[\dIVXLC]+[A-Za-z]?"
                          r"\s*[.:|—–-]?", re.IGNORECASE)
SUBJECT = re.compile(r"\b[A-Za-z]*\d{3,}[A-Za-z0-9/-]*\b|\b[A-Za-z]+\d+[A-Za-z0-9/-]*\b")


def conditions(caption: str) -> frozenset[str]:
    """Conditions stated in a caption: numeric conditions ('30-dimensional', '100 km',
    '8 thresholds') and identifiers of the sample, material or dataset ('alloy 7075',
    'SiC/Al', 'B2')."""
    body = LABEL_PREFIX.sub("", caption or "")
    found = {f"{float(m.group(1)):g} {m.group(2).lower()[:3]}" for m in COND.finditer(body)}
    found |= {m.group(0).lower() for m in SUBJECT.finditer(body)}
    return frozenset(found)


def base_header(col: str) -> str:
    """'T (°C) [3]' → 't (°c)': repeated axis columns of side-by-side sub-tables."""
    return re.sub(r"\s*\[\d+\]$", "", norm(col)).strip()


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
                # the same label is legitimate reuse only under the same stated conditions
                # (a row repeated in two tables for 30 and 100 dimensions is not)
                same_label = _label(r.key) == _label(first_r.key) and (
                    t is first_t or conditions(t.caption) == conditions(first_t.caption))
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
        blk_tested, blk_findings = self._column_blocks(ctx)
        x_tested, x_findings = self._cross_columns(ctx)
        return make_run(self, ctx.doc_id, tested + col_tested + blk_tested + x_tested,
                        findings + col_findings + blk_findings + x_findings,
                        "rows with ≥3 informative numeric cells; columns with ≥4; runs of ≥3 "
                        "consecutive identical cells in two columns; same-header columns of "
                        "tables whose captions name different samples/conditions")

    def _cross_columns(self, ctx: DetectorContext) -> tuple[int, list[Any]]:
        """A measured column (not an axis column) identical in two tables whose captions name
        different samples or conditions — e.g. two materials sharing every property value."""
        tested, findings = 0, []
        tables = [t for t in ctx.tables if t.status == "ok" and len(t.rows) >= 4]
        for i, t1 in enumerate(tables):
            for t2 in tables[i + 1:]:
                c1, c2 = conditions(t1.caption), conditions(t2.caption)
                if not c1 or not c2 or c1 == c2:
                    continue
                axes = {base_header(t1.columns[0]), base_header(t2.columns[0])}
                for a, h in enumerate(t1.columns):
                    if a == 0 or base_header(h) in axes:
                        continue
                    for b, h2 in enumerate(t2.columns):
                        if b == 0 or base_header(h2) != base_header(h):
                            continue
                        tested += 1
                        pairs = [(r1.cells[a], r2.cells[b]) for r1, r2 in zip(t1.rows, t2.rows,
                                                                            strict=False)
                                 if a < len(r1.cells) and b < len(r2.cells)
                                 and r1.cells[a].value is not None
                                 and r2.cells[b].value is not None]
                        same = [x for x, y in pairs if _clean(x.raw) == _clean(y.raw)]
                        if len(same) < 4 or len(same) < 0.8 * len(pairs) or \
                                not informative([_clean(x.raw) for x in same]):
                            continue
                        r1, r2 = t1.rows[0], t2.rows[0]
                        findings.append(new_finding(
                            ctx.doc_id, self.id, category=Category.data_reuse,
                            severity=Severity.major,
                            anchors=[cell_anchor(ctx.doc_id, t1, r1, r1.cells[a]),
                                     cell_anchor(ctx.doc_id, t2, r2, r2.cells[b])],
                            observed=(f"column {h!r}: {len(same)} of {len(pairs)} values are "
                                      f"identical in {t1.id} and {t2.id}, whose captions name "
                                      "different samples/conditions"),
                            expected="different samples or conditions give different values",
                            benign_explanations_tried=[
                                ("not excluded: the same literature/handbook values used for "
                                 "both, if disclosed")],
                            missing=[("source of each table's values (measured, handbook, "
                                      "cited)?")],
                            extra={"captions": [t1.caption, t2.caption]},
                        ))
        return tested, findings

    def _column_blocks(self, ctx: DetectorContext) -> tuple[int, list[Any]]:
        """Two columns (e.g. two algorithms) identical over a run of consecutive rows — the
        pattern of results copied from one method into another. A run
        counts only if it has ≥3 rows and ≥3 cells with ≥3 significant digits."""
        tested, findings = 0, []
        for t in ctx.tables:
            if t.status != "ok" or len(t.rows) < 3:
                continue
            ncol = len(t.columns)
            for a in range(1, ncol):
                for b in range(a + 1, ncol):
                    if base_header(t.columns[a]) == base_header(t.columns[b]):
                        continue        # a shared sampling grid (T, time, x) is not a copy
                    tested += 1
                    run: list[int] = []
                    for i, r in enumerate([*t.rows, None]):
                        same = False
                        if r is not None and max(a, b) < len(r.cells):
                            ca, cb = r.cells[a], r.cells[b]
                            same = (ca.status == cb.status == "ok" and ca.value is not None
                                    and _clean(ca.raw) == _clean(cb.raw))
                        if same:
                            run.append(i)
                            continue
                        raws = [_clean(t.rows[k].cells[a].raw) for k in run]
                        if len(run) >= 3 and informative(raws) and \
                                len(run) < len(t.rows):      # whole columns: _columns()
                            r0, r1 = t.rows[run[0]], t.rows[run[-1]]
                            findings.append(new_finding(
                                ctx.doc_id, self.id, category=Category.data_reuse,
                                severity=Severity.major,
                                anchors=[cell_anchor(ctx.doc_id, t, r0, r0.cells[a]),
                                         cell_anchor(ctx.doc_id, t, r0, r0.cells[b])],
                                observed=(f"{t.id}: columns {t.columns[a]!r} and "
                                          f"{t.columns[b]!r} are identical in {len(run)} "
                                          f"consecutive rows ({r0.key!r} … {r1.key!r}) and "
                                          "differ elsewhere"),
                                expected="two methods' independent runs give different values",
                                missing=["per-run outputs and the table-building script",
                                         "were the two methods run from the same file?"],
                                extra={"columns": [t.columns[a], t.columns[b]]},
                            ))
                        run = []
        return tested, findings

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
