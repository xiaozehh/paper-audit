"""Author expansion with human gates, against a fake transport (synthetic metadata)."""

from __future__ import annotations

import json
import urllib.parse

import pytest
import yaml

from paperaudit.acquire.http import HttpClient
from paperaudit.case import init_case
from paperaudit.investigate.expand import fetch_selected, seed_work, write_authors, write_candidates

AFF = [{"name": "Synthetic Institute of Optics, Testville"}]


def cr(doi, title, year, authors):
    return {"DOI": doi, "title": [title], "issued": {"date-parts": [[year]]},
            "author": authors}


A = {"given": "Ana", "family": "Synth", "ORCID": "https://orcid.org/0000-0002-1825-0097",
     "affiliation": AFF}
B = {"given": "Bo", "family": "Proto", "affiliation": AFF}
C = {"given": "Cy", "family": "Lead", "affiliation": AFF}
OTHER = {"given": "Bo", "family": "Proto", "affiliation": [{"name": "Elsewhere University"}]}

SEED = cr("10.5555/seed", "Layered light field coding with sparse views", 2025, [A, B, C])
WORKS = {
    "orcid": [cr("10.5555/a1", "Sparse view light field coding for displays", 2024, [A, C]),
              cr("10.5555/a2", "Soil moisture sensing", 2023, [A])],
    "Cy Lead": [cr("10.5555/c1", "Light field display calibration", 2022, [C, B]),
                cr("10.5555/c2", "Gravel transport in rivers", 2019,
                   [{"given": "Cy", "family": "Lead", "affiliation": [{"name": "Far Lab"}]}])],
}


class FakeTransport:
    def get(self, url, headers):
        u = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(u.query)
        if u.path.endswith("10.5555%2Fseed") or u.path.endswith("10.5555/seed"):
            return 200, json.dumps({"message": SEED}).encode(), {}
        if "filter" in q and q["filter"][0].startswith("orcid:"):
            return 200, json.dumps({"message": {"items": WORKS["orcid"]}}).encode(), {}
        if "query.author" in q:
            items = WORKS.get(q["query.author"][0], [])
            return 200, json.dumps({"message": {"items": items}}).encode(), {}
        return 404, b"", {}


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    return init_case(tmp_path, "c", "10.5555/seed", "agent-hosted")


def http(case):
    return HttpClient(case / "logs" / "http", mode="online", transport=FakeTransport())


def seed_finding(case, severity="major", status="candidate", core=False, docs=("D-1",)):
    d = case / "work" / "seed"
    d.mkdir(parents=True, exist_ok=True)
    (d / "findings.json").write_text(json.dumps({"findings": [{
        "id": "F-001", "detector": "recompute.derived.v1", "severity": severity,
        "status": status, "observed": "synthetic", "extra": {"core": core},
        "anchors": [{"doc_id": x} for x in docs]}]}))


def test_expansion_needs_a_trigger(case):
    from paperaudit.investigate.triggers import find_triggers

    seed = seed_work("10.5555/seed", http(case))
    data = yaml.safe_load(write_authors(case, seed).read_text())
    data["authors"][0]["confirmed"] = True
    (case / "investigate" / "authors.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="no expansion trigger"):
        write_candidates(case, seed, http(case))
    seed_finding(case, severity="minor")                       # minor: still no trigger
    with pytest.raises(ValueError, match="no expansion trigger"):
        write_candidates(case, seed, http(case))
    assert write_candidates(case, seed, http(case), reason="editor asked")   # manual, logged
    seed_finding(case, severity="minor", core=True, docs=("D-1", "D-2"))
    assert [t.rule for t in find_triggers(case)] == ["X4"]
    seed_finding(case, severity="major", status="explained_benign")
    assert find_triggers(case) == []


def test_expansion_needs_confirmation_then_ranks(case):
    seed_finding(case)
    seed = seed_work("10.5555/seed", http(case))
    path = write_authors(case, seed)
    data = yaml.safe_load(path.read_text())
    assert [a["position"] for a in data["authors"]] == ["first", "middle", "last (often PI)"]
    assert not any(a["confirmed"] for a in data["authors"])
    with pytest.raises(ValueError, match="no confirmed authors"):
        write_candidates(case, seed, http(case))

    data["authors"][0]["confirmed"] = True          # first author, has ORCID
    data["authors"][2]["confirmed"] = True          # PI, name only
    path.write_text(yaml.safe_dump(data))
    cands = {c.doi: c for c in write_candidates(case, seed, http(case))}
    assert cands["10.5555/a1"].tier == "high" and cands["10.5555/a1"].found_by == "orcid"
    assert cands["10.5555/a1"].score >= cands["10.5555/a2"].score      # tie-break only
    assert all(c.relation in ("cited_by_seed", "cites_seed", "same_lineage", "pi_control",
                              "other_direction")
               for c in cands.values())
    assert cands["10.5555/c1"].tier == "high"        # shared co-author and affiliation
    assert cands["10.5555/c2"].tier == "unlikely"    # same name, nothing else in common
    assert "found by name only" in cands["10.5555/c2"].reasons


def test_fetch_logs_edges_and_respects_budget(case):
    seed_finding(case)
    seed = seed_work("10.5555/seed", http(case))
    data = yaml.safe_load(write_authors(case, seed).read_text())
    data["authors"][0]["confirmed"] = True
    (case / "investigate" / "authors.yaml").write_text(yaml.safe_dump(data))
    write_candidates(case, seed, http(case), budget=1)
    cy = case / "investigate" / "candidates.yaml"
    cands = yaml.safe_load(cy.read_text())
    for c in cands["candidates"]:
        c["selected"] = True
    cy.write_text(yaml.safe_dump(cands))
    with pytest.raises(ValueError, match="budget"):
        fetch_selected(case, None, None)
    cands["candidates"][1]["selected"] = False
    cy.write_text(yaml.safe_dump(cands))
    out = fetch_selected(case, None, None)            # offline: goes to needs.md
    assert out["missing"] == ["10.5555/a1"]
    edge = json.loads((case / "investigate" / "expansion_edge.jsonl").read_text())
    assert edge["trigger"] == "X1" and edge["approved_by_human"] is True
    assert "10.5555/a1" in (case / "investigate" / "needs.md").read_text()


def test_publication_status_from_crossref_updates():
    from paperaudit.acquire.metadata import parse_crossref
    from paperaudit.acquire.status import status_findings

    w = parse_crossref({"DOI": "10.5555/x", "title": ["T"], "updated-by": [
        {"DOI": "10.5555/x.retraction", "type": "retraction", "label": "Retraction",
         "updated": {"date-parts": [[2025, 3, 1]]}, "source": "retraction-watch"}]})
    assert w.is_retracted
    f = status_findings("D", w)
    assert f[0].severity.value == "critical" and "retraction" in f[0].observed


def test_pi_control_relation():
    from paperaudit.acquire.metadata import Author, Work
    from paperaudit.investigate.expand import relation

    seed = Work(doi="10.5555/s", year=2024, authors=[Author(given="A", family="Student"),
                                                     Author(given="B", family="Mid"),
                                                     Author(given="C", family="Senior")])
    ctrl = Work(doi="10.5555/c", year=2015, authors=[Author(given="D", family="Other"),
                                                     Author(given="C", family="Senior")])
    assert relation(ctrl, seed, {}) == "pi_control"
