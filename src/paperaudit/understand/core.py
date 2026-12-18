"""Understanding layer (design.md §4 M4b): the claim card and table semantics.

Both are LLM *proposals*. They never overwrite a deterministic label; they fill gaps (a value
with no metric, a table with no own-method marker) and are recorded as ``label_source="llm"``.
Every claim must quote the paper verbatim; row and column names must exist in the table.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from ..extract.captions import Located
from ..extract.layout import DocumentLayout
from ..extract.table_values import metric_of
from ..extract.tables import Table
from ..llm.tasks import Resolver, Task
from ..models import LedgerValue

MAX_CONTEXT = 12000


# ───────────────────────────── answer models ─────────────────────────────

class Claim(BaseModel):
    statement: str = Field(description="the claim in one sentence, in your words")
    quote: str = Field(description="verbatim sentence from the paper that makes the claim")
    supports: list[str] = Field(default_factory=list,
                                description="tables/figures cited for it, e.g. 'Table 3'")
    metric: str | None = Field(None, description="metric the claim is about, if any")
    better: Literal["higher", "lower"] | None = None
    core: bool = Field(True, description="is this one of the paper's main results?")


class ClaimCard(BaseModel):
    own_method_names: list[str] = Field(default_factory=list,
                                        description="names the authors use for their method")
    claims: list[Claim] = Field(default_factory=list)


class ColumnLabel(BaseModel):
    column: str = Field(description="exact column key as listed")
    metric: str | None = None
    better: Literal["higher", "lower"] | None = None


class TableLabels(BaseModel):
    own_rows: list[str] = Field(default_factory=list,
                                description="exact row keys that are the authors' method")
    own_columns: list[str] = Field(default_factory=list,
                                   description="exact column keys that are the authors' method")
    columns: list[ColumnLabel] = Field(default_factory=list)


# ───────────────────────────── task builders ─────────────────────────────

def document_text(layout: DocumentLayout) -> str:
    return "\n".join(ln.text for p in layout.pages for ln in p.lines)


def _section(text: str, start: str, max_chars: int) -> str:
    m = re.search(start, text, re.IGNORECASE | re.MULTILINE)
    return text[m.start():m.start() + max_chars] if m else ""


def claim_task(layout: DocumentLayout, located: list[Located]) -> tuple[Task, str]:
    text = document_text(layout)
    abstract = text[:4000]
    conclusion = _section(text, r"^\s*(\d+\.?\s*)?conclusions?\b", 3000)
    captions = "\n".join(f"{x.id}: {x.caption[:300]}" for x in located
                         if x.kind in ("table", "figure"))
    context = f"{abstract}\n...\n{conclusion}\n...\nCAPTIONS\n{captions}"[:MAX_CONTEXT]
    task = Task(
        kind="claim_card", answer_model=ClaimCard, context=context,
        instructions=("List the paper's main claims (at most 8). For each: a one-sentence "
                      "statement, the verbatim sentence that makes it (quote), the tables or "
                      "figures it relies on, the metric and whether higher or lower is better. "
                      "Also list the names the authors use for their own method."))
    return task, text


def table_task(table: Table) -> tuple[Task, str]:
    rows = [r.key for r in table.rows]
    body = "\n".join(" | ".join([r.key, *(c.raw for c in r.cells[1:])]) for r in table.rows[:30])
    context = (f"{table.caption}\nCOLUMNS: {table.columns}\nROWS: {rows}\n\n{body}")
    task = Task(
        kind="table_labels", answer_model=TableLabels, context=context,
        meta={"table": table.id},
        instructions=("For this table: which rows (or columns) are the authors' own method; for "
                      "each numeric column, the metric it reports and whether higher or lower "
                      "is better. Use the exact row and column keys listed."))
    return task, context


class QuantityValue(BaseModel):
    name: str = Field(description="one of the requested quantity names")
    value: float = Field(description="the value converted to the SI base unit named")
    quote: str = Field(description="verbatim text from the paper that states the value")


class Quantities(BaseModel):
    items: list[QuantityValue] = Field(default_factory=list)


def wanted_quantities(text: str) -> dict[str, str]:
    """Inputs of physics rules that the text patterns did not find: name → description."""
    from ..detectors.t0.physics import extract, load_rules

    rules, specs = load_rules()
    out: dict[str, str] = {}
    for rule in rules.values():
        for q in rule.get("inputs") or []:
            spec = specs.get(q) or {}
            if q not in out and not extract(text, spec):
                out[q] = str(spec.get("describe") or q.replace("_", " "))
    return out


def quantities_task(text: str, wanted: dict[str, str]) -> Task:
    names = "\n".join(f"- {k}: {v}" for k, v in wanted.items())
    return Task(
        kind="quantities", answer_model=Quantities, context=text[:MAX_CONTEXT],
        meta={"wanted": sorted(wanted)},
        instructions=("Find values the paper states for these quantities. Suffixes give the "
                      "SI unit to convert to (_s seconds, _hz hertz, _px pixels; none = "
                      "dimensionless). Give only values the paper states, each with the "
                      "verbatim text that states it; skip a quantity the paper does not "
                      f"state. Never compute or estimate.\n{names}"))


METHOD_KINDS = ("test_set_leakage", "circular_validation", "ground_truth_circularity",
                "normalisation_uses_unknown", "selection_on_outcome", "baseline_not_comparable",
                "overclaim", "other")


class MethodIssue(BaseModel):
    kind: str = Field(description="one of: " + ", ".join(METHOD_KINDS))
    quote: str = Field(description="verbatim text from the paper that shows the issue")
    explanation: str = Field(description="one or two sentences: why this is a problem; no "
                                         "verdict on intent")


class MethodReview(BaseModel):
    issues: list[MethodIssue] = Field(default_factory=list)


def method_task(text: str) -> Task:
    return Task(
        kind="method_review", answer_model=MethodReview, context=text[:MAX_CONTEXT],
        meta={}, instructions=(
            "Read the paper as a methods reviewer. List problems in how results were obtained "
            "or evaluated that detectors on numbers cannot see: test data used to choose "
            "thresholds, checkpoints or hyper-parameters; validation and test sets that are "
            "the same; ground truth produced by the method being evaluated; normalisation that "
            "uses the quantity to be predicted; baselines run under different conditions; "
            "claims the experiments do not support. Quote the exact text for each. Report "
            "only what the text shows; give no judgement about intent; an empty list is fine."))


# ───────────────────────────── applying answers ─────────────────────────────

@dataclass
class Understanding:
    claim_card: ClaimCard | None = None
    table_labels: dict[str, TableLabels] = field(default_factory=dict)
    pending: int = 0
    notes: list[str] = field(default_factory=list)
    quantities: Quantities | None = None
    methods: MethodReview | None = None


def understand(resolver: Resolver, layout: DocumentLayout, located: list[Located],
               tables: list[Table]) -> Understanding:
    u = Understanding()
    task, source = claim_task(layout, located)
    card = resolver.resolve(task, source)
    if card is None:
        u.pending += 1
    else:
        assert isinstance(card, ClaimCard)
        u.claim_card = card
    for t in tables:
        if t.status != "ok" or not t.rows:
            continue
        task, source = table_task(t)
        labels = resolver.resolve(task, source)
        if labels is None:
            u.pending += 1
            continue
        assert isinstance(labels, TableLabels)
        rows, cols = {r.key for r in t.rows}, set(t.columns)
        bad = [x for x in labels.own_rows if x not in rows] + \
              [x for x in labels.own_columns if x not in cols] + \
              [c.column for c in labels.columns if c.column not in cols]
        if bad:
            u.notes.append(f"{t.id}: LLM named rows/columns that do not exist, ignored: {bad}")
        labels.own_rows = [x for x in labels.own_rows if x in rows]
        labels.own_columns = [x for x in labels.own_columns if x in cols]
        labels.columns = [c for c in labels.columns if c.column in cols]
        u.table_labels[t.id] = labels
    text = document_text(layout)
    mr = resolver.resolve(method_task(text), text)
    if mr is None:
        u.pending += 1
    else:
        assert isinstance(mr, MethodReview)
        mr.issues = [i for i in mr.issues if i.kind in METHOD_KINDS]
        u.methods = mr
    wanted = wanted_quantities(text)
    if wanted:
        q = resolver.resolve(quantities_task(text, wanted), text)
        if q is None:
            u.pending += 1
        else:
            assert isinstance(q, Quantities)
            q.items = [it for it in q.items if it.name in wanted]
            u.quantities = q
    return u


def apply_labels(values: list[LedgerValue], tables: list[Table], u: Understanding) -> int:
    """Fill missing metric / own-method labels from LLM proposals. Returns values changed."""
    changed = 0
    by_id = {t.id: t for t in tables}
    for v in values:
        table_id = v.value_id.split(":")[1] if v.value_id.count(":") >= 2 else None
        labels = u.table_labels.get(table_id or "")
        t = by_id.get(table_id or "")
        if labels is None or t is None:
            continue
        m = re.search(r":r(\d+)c(\d+)$", v.value_id)
        if not m:
            continue
        r_i, c_i = int(m.group(1)), int(m.group(2))
        row = next((r for r in t.rows if r.index == r_i), None)
        col_key = t.columns[c_i] if c_i < len(t.columns) else ""
        touched = False
        if v.metric is None:
            for c in labels.columns:
                if c.column == col_key and c.metric:
                    known = metric_of(c.metric)          # only metrics we have rules for
                    if known:
                        v.metric = known
                        touched = True
        if v.is_own_method is None and (labels.own_rows or labels.own_columns) and row:
            v.is_own_method = row.key in labels.own_rows or col_key in labels.own_columns
            touched = True
        if touched:
            v.label_source = "llm"
            changed += 1
    return changed
