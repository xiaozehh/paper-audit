"""Baseline provenance tagging (DET-10), optimisation-benchmark rules (DOM-04) and metric
ontology checks (UND-04). All deterministic, all on tables plus text."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from ...models import Anchor, Category, DetectorRun, Severity, Tier
from ..base import DetectorContext, register
from ..tablekit import make_run, new_finding

CITE = re.compile(r"\[\s*\d+(?:\s*[,–-]\s*\d+)*\s*\]|\(\s*[A-Z][a-z]+(?: et al\.)?,?\s*\d{4}\s*\)")
RERUN = re.compile(r"\b(re-?implement|re-?train|re-?ran|re-?run|reproduc|our implementation|"
                   r"official (code|implementation)|we (ran|train(ed)?|evaluat(e|ed)) (all|the|"
                   r"each|these) (baselines?|methods|compared))", re.IGNORECASE)
COPIED = re.compile(r"\b(reported in|taken from|copied from|results (are )?from (the )?"
                    r"(original|their)|as reported)\b", re.IGNORECASE)
NUM = re.compile(r"^[-+−]?\d")


def _row_anchor(doc_id: str, t: Any, row: Any) -> Anchor:
    return Anchor(doc_id=doc_id, page=getattr(t, "page", None),
                  locator=f"{t.id}, row {row.key!r}", verbatim=row.key)


@register
class BaselineTagging:
    """Every compared method's numbers need a source: re-run (stated), cited, or unstated."""

    id = "provenance.baseline_tagging.v1"
    tier = Tier.T0
    requires = frozenset({"tables", "text"})
    description = "Source of each baseline row: cited / re-run (stated) / unstated"

    def applicable(self, ctx: DetectorContext) -> bool:
        return bool(ctx.tables) and bool(ctx.text)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        own = {str(v.anchor.locator).split("row ")[-1].split(",")[0].strip("'\"")
               for v in ctx.values if getattr(v, "is_own_method", None)}
        rerun_stated = bool(RERUN.search(ctx.text))
        copied_stated = bool(COPIED.search(ctx.text))
        tested, findings = 0, []
        for t in ctx.tables:
            if t.status != "ok" or len(t.rows) < 3:
                continue
            methods = [r for r in t.rows if r.key and not NUM.match(r.key)
                       and any(c.value is not None for c in r.cells[1:])]
            if len(methods) < 3:
                continue
            unstated = []
            for r in methods:
                if r.key in own:
                    continue
                tested += 1
                cited = bool(CITE.search(r.key) or CITE.search(t.caption or ""))
                in_text = bool(re.search(re.escape(r.key.split("[")[0].strip()[:30]) +
                                         r"[^.]{0,80}\[\d", ctx.text)) if r.key.strip() else False
                if not (cited or in_text or rerun_stated or copied_stated):
                    unstated.append(r)
            if unstated and len(unstated) >= 2:
                findings.append(new_finding(
                    ctx.doc_id, self.id, category=Category.provenance, severity=Severity.minor,
                    anchors=[_row_anchor(ctx.doc_id, t, r) for r in unstated[:4]],
                    observed=(f"{t.id}: {len(unstated)} compared methods have no citation, and "
                              "the text says neither that baselines were re-run nor that "
                              "numbers were taken from the original papers"),
                    expected="each baseline number is cited or stated as re-run",
                    benign_explanations_tried=["citation in the row label or caption",
                                               "a sentence citing the method",
                                               "a general statement on re-running/copying"],
                    missing=["where do these baseline numbers come from?"],
                    extra={"rows": [r.key for r in unstated]}))
        return make_run(self, ctx.doc_id, tested, findings,
                        "method rows of comparison tables")


# ── DOM-04: optimisation benchmarks ──

ZERO_MIN = re.compile(r"\b(sphere|rastrigin|ackley|griewank|rosenbrock|schwefel ?2\.2[12]|"
                      r"step|quartic|zakharov|sum ?squares|dixon[- ]price|levy|alpine)\b",
                      re.IGNORECASE)
WTL = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*/\s*(\d+)\s*$")
STAT_COL = re.compile(r"\b(best|mean|avg|average|worst|median)\b", re.IGNORECASE)


@register
class OptimisationBenchmarks:
    """Functions with a known minimum of 0 cannot have negative best/mean; win/tie/loss counts
    must add up to the number of functions compared."""

    id = "domain.optimisation.v1"
    tier = Tier.T0
    requires = frozenset({"tables"})
    description = "Benchmark-function optimum bounds and W/T/L count sums"

    def applicable(self, ctx: DetectorContext) -> bool:
        return bool(ctx.tables)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        tested, findings = 0, []
        for t in ctx.tables:
            if t.status != "ok":
                continue
            fn_rows = [r for r in t.rows if ZERO_MIN.search(r.key or "")]
            for r in fn_rows:
                stat = STAT_COL.search(r.key or "")
                for col, c in zip(t.columns[1:], r.cells[1:], strict=False):
                    if c.value is None or not (stat or STAT_COL.search(col)):
                        continue
                    tested += 1
                    if c.value < 0 and abs(c.value) > Decimal("1e-12"):
                        findings.append(new_finding(
                            ctx.doc_id, self.id, category=Category.numeric_inconsistency,
                            severity=Severity.major,
                            anchors=[Anchor(doc_id=ctx.doc_id, page=getattr(t, "page", None),
                                            locator=f"{t.id}, row {r.key!r}, col {col!r}",
                                            verbatim=c.raw)],
                            observed=f"{r.key} / {col} = {c.raw}, below the function's "
                                     "global minimum of 0",
                            expected="values of a function with minimum 0 are ≥ 0",
                            benign_explanations_tried=["shifted/biased variant would be named"],
                            missing=["is a shifted variant (e.g. CEC with bias) used?"],
                            extra={}))
            n_fn = sum(1 for r in t.rows if re.match(r"^\s*F\s*\d+\b", r.key or "")) or \
                len(fn_rows)
            for r in t.rows:
                for col, c in zip(t.columns[1:], r.cells[1:], strict=False):
                    m = WTL.match(c.raw or "")
                    if not m or not n_fn:
                        continue
                    tested += 1
                    total = sum(int(x) for x in m.groups())
                    if total != n_fn:
                        findings.append(new_finding(
                            ctx.doc_id, self.id, category=Category.numeric_inconsistency,
                            severity=Severity.minor,
                            anchors=[Anchor(doc_id=ctx.doc_id, page=getattr(t, "page", None),
                                            locator=f"{t.id}, row {r.key!r}, col {col!r}",
                                            verbatim=c.raw)],
                            observed=f"win/tie/loss {c.raw} sums to {total}, but the table "
                                     f"compares {n_fn} functions",
                            expected="W + T + L = number of functions",
                            benign_explanations_tried=[],
                            missing=["are some functions excluded from the test?"],
                            extra={}))
        return make_run(self, ctx.doc_id, tested, findings,
                        "named zero-minimum functions; W/T/L count cells")


# ── UND-04: metric ontology ──

CONFUSABLE = [
    (re.compile(r"\bm?IoU\b|intersection over union", re.IGNORECASE),
     re.compile(r"(class|pixel|mean) (wise )?accuracy|\bmAcc\b|\bPA\b", re.IGNORECASE),
     "IoU vs (class/pixel) accuracy"),
    (re.compile(r"\bPSNR\b"), re.compile(r"\bPSNR[- ]?(B|HVS|Y)\b|\bWPSNR\b"),
     "PSNR vs PSNR variants"),
    (re.compile(r"\bADEV\b|Allan deviation", re.IGNORECASE),
     re.compile(r"\bMDEV\b|modified Allan|\bTDEV\b|time deviation", re.IGNORECASE),
     "ADEV vs MDEV/TDEV"),
    (re.compile(r"\bmAP\b"), re.compile(r"\bAP50\b|\bAP@0?\.5\b|mAP@0?\.5(?!:)"),
     "mAP (0.5:0.95) vs AP50"),
]


@register
class MetricOntology:
    """A metric named in a table header while the text citing that table defines or names a
    confusable metric: a comparison may mix two different quantities."""

    id = "metric.ontology.v1"
    tier = Tier.T0
    requires = frozenset({"tables", "text"})
    description = "Same-name-different-metric mixes between table headers and citing text"

    def applicable(self, ctx: DetectorContext) -> bool:
        return bool(ctx.tables) and bool(ctx.text)

    def run(self, ctx: DetectorContext) -> DetectorRun:
        flat = ctx.text.replace("\n", " ")
        tested, findings = 0, []
        for t in ctx.tables:
            label = re.escape(str(t.id))
            sents = [s for s in re.split(r"(?<=[.!?])\s+", flat) if re.search(label, s)]
            context = " ".join([t.caption or "", *sents])
            header = " ".join(map(str, t.columns))
            for a, b, name in CONFUSABLE:
                if not a.search(header):
                    continue
                tested += 1
                if b.search(context) and not b.search(header):
                    findings.append(new_finding(
                        ctx.doc_id, self.id, category=Category.methodology,
                        severity=Severity.minor,
                        anchors=[Anchor(doc_id=ctx.doc_id, page=getattr(t, "page", None),
                                        locator=f"{t.id} header", verbatim=header[:200])],
                        observed=(f"{t.id} reports {name.split(' vs ')[0]} but its "
                                  f"caption/citing text names a confusable metric ({name})"),
                        expected="one metric per column, defined consistently",
                        benign_explanations_tried=[],
                        missing=["which metric does each baseline number use? check the "
                                 + "cited sources"],
                        extra={"pair": name}))
        return make_run(self, ctx.doc_id, tested, findings, "tables with a confusable metric")
