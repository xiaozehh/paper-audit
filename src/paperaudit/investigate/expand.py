"""Author / group expansion with human gates (tasks INV-01 … INV-05).

Three steps, each ending in a file the user edits:

1. ``authors``    — the seed paper's authors → ``investigate/authors.yaml``; the user sets
                    ``confirmed: true`` for the people to follow (nothing expands without it).
2. ``candidates`` — only when a trigger fired (triggers.py: X1 A-level finding in the seed,
                    X4 cross-document hit on a main result). Their other works, each with a
                    same-person tier and a *relation* to the seed: cited by the seed, citing
                    it, same experiment lineage, or another direction (not recommended: the
                    reviews found other research directions of a group rarely pay) →
                    ``investigate/candidates.yaml`` / ``.md``; the user sets ``selected: true``.
3. ``fetch``      — selected works: open copies go to ``corpus/``, the rest to ``needs.md``;
                    every expansion is logged in ``expansion_edge.jsonl`` with its trigger
                    (triggers.yaml) and the human approval. Then ``paperaudit set run``.

Works are found by ORCID (Crossref, no key), else by OpenAlex author id (needs
OPENALEX_API_KEY), else by name on Crossref, which is marked low confidence. A same-person tier
is never final: it only orders the list the user confirms.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..acquire.http import HttpClient
from ..acquire.metadata import (
    CROSSREF,
    OPENALEX,
    Author,
    CrossrefClient,
    MissingCredential,
    OpenAlexClient,
    Work,
    merge,
    normalize_doi,
    parse_crossref,
    parse_openalex,
)
from ..models import ExpansionEdge

STOP = {"based", "using", "study", "method", "methods", "analysis", "approach", "novel", "with",
        "from", "high", "performance", "system", "systems", "efficient", "toward", "towards"}
DEFAULT_BUDGET = 15


def _key(a: Author) -> str:
    fam = (a.family or a.name.split()[-1] if a.name else "").lower()
    first = (a.given or a.name)[:1].lower() if (a.given or a.name) else ""
    return f"{re.sub(r'[^a-z]', '', fam)}_{first}"


def _words(title: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (title or "").lower()) if w not in STOP}


RELATION_RANK = {"cited_by_seed": 3, "cites_seed": 2, "same_lineage": 1, "pi_control": 1,
                 "other_direction": 0}


def pi_control(work: Work, seed: Work) -> bool:
    """X5 control: a paper of the seed's last (senior) author without the seed's first author —
    used to tell an individual's problem from a group practice. Clean results are reported."""
    if len(seed.authors) < 2 or not work.authors:
        return False
    first, last = _key(seed.authors[0]), _key(seed.authors[-1])
    keys = {_key(a) for a in work.authors}
    return last in keys and first not in keys


def _dois(refs: Any) -> set[str]:
    return {normalize_doi(r.doi) for r in refs or [] if getattr(r, "doi", None)}


def relation(work: Work, seed: Work, person: dict[str, Any]) -> str:
    """How a candidate connects to the seed's evidence (data, baselines, experiment)."""
    doi = normalize_doi(work.doi)
    if doi in _dois(seed.references):
        return "cited_by_seed"
    if normalize_doi(seed.doi) in _dois(work.references):
        return "cites_seed"
    same_first = bool(work.authors and seed.authors
                      and _key(work.authors[0]) == _key(seed.authors[0]))
    near = bool(work.year and seed.year and abs(work.year - seed.year) <= 3)
    if same_first and near:
        return "same_lineage"
    if pi_control(work, seed):
        return "pi_control"
    return "other_direction"


@dataclass
class Candidate:
    doi: str
    title: str | None
    year: int | None
    author: str
    found_by: str                       # orcid | openalex | name
    tier: str                           # high | check | unlikely
    score: float
    relation: str = "other_direction"
    reasons: list[str] = field(default_factory=list)
    position: str = ""                  # the followed author's position on the seed paper
    selected: bool = False


# ───────────────────────────── step 1 ─────────────────────────────

def seed_work(doi: str, http: HttpClient) -> Work:
    cr = CrossrefClient(http).work(doi)
    try:
        oa = OpenAlexClient(http).work(doi)
    except MissingCredential:
        oa = None
    w = merge(cr, oa)
    if w is None:
        raise LookupError(f"no metadata for {doi}")
    return w


def write_authors(case: Path, seed: Work) -> Path:
    out = case / "investigate" / "authors.yaml"
    out.parent.mkdir(exist_ok=True)
    n = len(seed.authors)
    rows = []
    for i, a in enumerate(seed.authors):
        role = "first" if i == 0 else "last (often PI)" if i == n - 1 else "middle"
        rows.append({"name": a.name, "orcid": a.orcid, "openalex_id": a.openalex_id,
                     "position": role, "affiliations": a.affiliations or a.institutions,
                     "confirmed": False})
    out.write_text(yaml.safe_dump({"seed": seed.doi, "title": seed.title, "authors": rows},
                                  allow_unicode=True, sort_keys=False), "utf-8")
    return out


# ───────────────────────────── step 2 ─────────────────────────────

def _works_by_orcid(orcid: str, http: HttpClient, rows: int) -> list[Work]:
    data = http.get_json(CROSSREF.rstrip("/"), {"filter": f"orcid:{orcid}", "rows": str(rows),
                                                **({"mailto": http.mailto} if http.mailto
                                                   else {})})
    return [parse_crossref(it) for it in (data or {}).get("message", {}).get("items", [])
            if it.get("DOI")]


def _works_by_openalex(author_id: str, http: HttpClient, rows: int) -> list[Work]:
    client = OpenAlexClient(http)
    aid = author_id.rsplit("/", 1)[-1]
    data = http.get_json(OPENALEX.rstrip("/"), {"filter": f"author.id:{aid}",
                                                "per-page": str(rows), **client.params()})
    return [parse_openalex(w) for w in (data or {}).get("results", []) if w.get("doi")]


def _works_by_name(name: str, http: HttpClient, rows: int) -> list[Work]:
    data = http.get_json(CROSSREF.rstrip("/"), {"query.author": name, "rows": str(rows),
                                                **({"mailto": http.mailto} if http.mailto
                                                   else {})})
    return [parse_crossref(it) for it in (data or {}).get("message", {}).get("items", [])
            if it.get("DOI")]


def find_works(a: dict[str, Any], http: HttpClient, rows: int = 50) -> tuple[list[Work], str]:
    if a.get("orcid"):
        return _works_by_orcid(a["orcid"], http, rows), "orcid"
    if a.get("openalex_id"):
        try:
            return _works_by_openalex(a["openalex_id"], http, rows), "openalex"
        except MissingCredential:
            pass
    return _works_by_name(a["name"], http, rows), "name"


def assess(work: Work, person: dict[str, Any], seed: Work, found_by: str) -> Candidate:
    seed_people = {_key(x) for x in seed.authors} - {_key(Author(display_name=person["name"]))}
    shared = sorted({x.name for x in work.authors if _key(x) in seed_people})
    aff_seed = " ".join(person.get("affiliations") or []).lower()
    affs = [s for x in work.authors for s in (x.affiliations or x.institutions)]
    inst = any(len(w) > 5 and w in aff_seed for s in affs for w in re.findall(r"[a-z]+",
                                                                              s.lower()))
    overlap = _words(work.title) & _words(seed.title)
    jacc = len(overlap) / max(1, len(_words(work.title) | _words(seed.title)))
    reasons = []
    if found_by == "orcid":
        reasons.append("same ORCID")
    if shared:
        reasons.append(f"{len(shared)} co-author(s) from the seed: {', '.join(shared[:4])}")
    if inst:
        reasons.append("shared affiliation")
    rel = relation(work, seed, person)
    reasons.insert(0, {"cited_by_seed": "cited by the seed (possible baseline / data source)",
                       "cites_seed": "cites the seed (possible reuse of its data)",
                       "same_lineage": "same first author within 3 years (same experiment?)",
                       "pi_control": "X5 control: senior author without the seed's first "
                                     "author (individual vs group)",
                       "other_direction": "no citation link: other direction, not "
                                          "recommended without a specific reason"}[rel])
    if overlap:
        reasons.append(f"title words in common (tie-break only): {', '.join(sorted(overlap)[:6])}")
    if found_by == "name":
        reasons.append("found by name only")
    tier = ("high" if found_by == "orcid" or (shared and inst) else
            "check" if shared or inst or found_by == "openalex" else "unlikely")
    # relation to the seed's evidence decides; title overlap only breaks ties
    score = round(10 * RELATION_RANK[rel] + jacc, 2)
    return Candidate(doi=normalize_doi(work.doi), title=work.title, year=work.year,
                     author=person["name"], found_by=found_by, tier=tier, score=score,
                     reasons=reasons, position=str(person.get("position", "")), relation=rel)


def write_candidates(case: Path, seed: Work, http: HttpClient,
                     budget: int = DEFAULT_BUDGET, reason: str | None = None) -> list[Candidate]:
    from .triggers import require_triggers

    triggers = require_triggers(case, reason)
    inv = case / "investigate"
    people = [a for a in yaml.safe_load((inv / "authors.yaml").read_text("utf-8"))["authors"]
              if a.get("confirmed")]
    if not people:
        raise ValueError("no confirmed authors: set confirmed: true in investigate/authors.yaml")
    seen: dict[str, Candidate] = {}
    for person in people:
        works, how = find_works(person, http)
        for w in works:
            doi = normalize_doi(w.doi)
            if doi == normalize_doi(seed.doi):
                continue
            c = assess(w, person, seed, how)
            if doi not in seen or c.score > seen[doi].score:
                seen[doi] = c
    order = {"high": 0, "check": 1, "unlikely": 2}
    cands = sorted(seen.values(), key=lambda c: (-RELATION_RANK[c.relation], order[c.tier],
                                                 -c.score))
    trig = [t.__dict__ for t in triggers]
    (inv / "candidates.yaml").write_text(yaml.safe_dump(
        {"budget": budget, "triggers": trig,
         "note": "set selected: true for the works to add (at most budget)",
         "candidates": [c.__dict__ for c in cands]}, allow_unicode=True, sort_keys=False),
        "utf-8")
    L = [f"# Candidate works ({len(cands)})", "",
         "Triggers: " + "; ".join(f"{t.rule} ({t.reason})" for t in triggers), "",
         ("Ranked by relation to the seed's evidence; tier is a same-person estimate. "
          "Select in candidates.yaml."), "",
         "| relation | tier | year | title | author | reasons | DOI |",
         "|---|---|---|---|---|---|---|"]
    for c in cands:
        L.append(f"| {c.relation} | {c.tier} | {c.year or ''} | {(c.title or '')[:70]} | "
                 f"{c.author} | {'; '.join(c.reasons)} | {c.doi} |")
    (inv / "candidates.md").write_text("\n".join(L) + "\n", "utf-8")
    return cands


# ───────────────────────────── step 3 ─────────────────────────────

def fetch_selected(case: Path, http: HttpClient | None, email: str | None) -> dict[str, Any]:
    from ..acquire.oa import Fetch, fetch_reference
    from ..provenance.references import RefEntry

    inv = case / "investigate"
    data = yaml.safe_load((inv / "candidates.yaml").read_text("utf-8"))
    chosen = [c for c in data["candidates"] if c.get("selected")]
    budget = int(data.get("budget", DEFAULT_BUDGET))
    if len(chosen) > budget:
        raise ValueError(f"{len(chosen)} selected, budget is {budget}: raise it explicitly")
    seed = yaml.safe_load((inv / "authors.yaml").read_text("utf-8"))["seed"]
    trig = data.get("triggers") or []
    fetched: list[str] = []
    missing: list[str] = []
    edges = inv / "expansion_edge.jsonl"
    with edges.open("a", encoding="utf-8") as log:
        for i, c in enumerate(chosen, 1):
            ref = RefEntry(number=f"x{i}", text=c.get("title") or c["doi"], doi=c["doi"])
            f: Fetch = fetch_reference(ref, http, email, case / "corpus")
            (fetched if f.path else missing).append(c["doi"])
            # the trigger is what the evidence showed (X1/X4/manual), not the author position
            rule = "+".join(sorted({t["rule"] for t in trig})) or "manual"
            if c.get("relation") == "pi_control":
                rule = f"{rule}+X5"
            why = "; ".join(t["reason"] for t in trig)[:300]
            edge = ExpansionEdge(from_doc=seed, to_doc=c["doi"], trigger=rule,
                                 reason=(f"{why} | {c['author']} [{c.get('relation')}]: "
                                         f"{'; '.join(c.get('reasons', []))}"),
                                 approved_by_human=True, status="fetched" if f.path else
                                 "needs_file", outcome=f.reason)
            log.write(json.dumps(edge.model_dump(), ensure_ascii=False) + "\n")
    if missing:
        lines = ["# Files needed for the expansion", "",
                 "Put these PDFs in `corpus/` and run `paperaudit set run`.", ""]
        lines += [f"- {d}" for d in missing]
        (inv / "needs.md").write_text("\n".join(lines) + "\n", "utf-8")
    from ..synth.extras import stop_reasons

    return {"fetched": fetched, "missing": missing, "stop": stop_reasons(edges)}

