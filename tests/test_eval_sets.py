"""Synthetic records only (example.org-style DOIs under the 10.5555 test prefix)."""
from __future__ import annotations

import json
from pathlib import Path

from paperaudit.acquire.http import HttpClient
from paperaudit.acquire.pubpeer import load, needs_section, record, search_url
from paperaudit.eval import independent, public_set

NOTICE = {"message": {"items": [
    {"DOI": "10.5555/notice.1", "title": ["Correction to: synthetic work"],
     "update-to": [{"DOI": "10.5555/work.1", "type": "correction",
                    "updated": {"date-parts": [[2025, 3, 1]]}}]},
    {"DOI": "10.5555/notice.2", "title": ["Correction"],
     "update-to": [{"DOI": "10.5555/work.2", "type": "correction"}]}]}}


class Fake:
    def get(self, url: str, headers: dict[str, str]) -> tuple[int, bytes, dict[str, str]]:
        if "work.1" in url:
            body = {"message": {"license": [{"URL": "https://creativecommons.org/licenses/by/4.0/"}]}}
        elif "work.2" in url:
            body = {"message": {"license": [{"URL": "https://publisher.example/tdm"}]}}
        else:
            body = NOTICE
        return 200, json.dumps(body).encode(), {}


def test_public_set_build_and_score(tmp_path: Path) -> None:
    http = HttpClient(tmp_path / "cache", mode="online", transport=Fake())
    entries = public_set.build(http, "correction", rows=5)
    assert [e.work_doi for e in entries] == ["10.5555/work.1"]  # closed licence dropped
    assert entries[0].notice_date == "2025-3-1"
    entries[0].items = ["Table 2", "Fig. 3b"]
    run = tmp_path / "run"
    run.mkdir()
    (run / "findings.json").write_text(json.dumps(
        [{"anchors": [{"locator": "table 2 row 4 col Yield"}]}]))
    s = public_set.score(entries, {"10.5555/work.1": run})
    assert s["items"] == 2 and s["items_flagged"] == 1
    public_set.save(entries, tmp_path / "set.yaml")
    assert public_set.load(tmp_path / "set.yaml")[0].items == ["Table 2", "Fig. 3b"]


def test_pubpeer_manual(tmp_path: Path) -> None:
    assert search_url("10.5555/x y") == "https://pubpeer.com/search?q=10.5555%2Fx%20y"
    assert "10.5555/a" in needs_section(["10.5555/a", "10.5555/a"])
    assert needs_section([]) == ""
    record(tmp_path, "10.5555/a", 0)
    record(tmp_path, "10.5555/a", 3, "https://pubpeer.com/publications/X")
    assert load(tmp_path)["10.5555/a"]["comments"] == 3


def test_independent(tmp_path: Path) -> None:
    pdfs = []
    for i in range(2):
        p = tmp_path / f"p{i}.pdf"
        p.write_bytes(b"%PDF-1.4 synthetic " + bytes([i]))
        pdfs.append(p)
    man = tmp_path / "m.yaml"
    man.write_text(f"- {{pdf: {pdfs[0]}, group: negative}}\n- {{pdf: {pdfs[1]}, group: unknown}}\n")
    key = independent.blind(man, tmp_path / "blind", salt="s")
    ids = json.loads(key.read_text())
    runs = tmp_path / "runs"
    for bid, info in ids.items():
        r = runs / bid
        r.mkdir(parents=True)
        sev = "major" if info["group"] == "negative" else "minor"
        r.joinpath("findings.json").write_text(json.dumps(
            [{"finding_id": "A", "severity": sev}, {"finding_id": "B", "severity": "info"}]))
        if info["group"] == "unknown":
            r.joinpath("review_decision.jsonl").write_text(
                json.dumps({"finding": "A", "decision": "confirmed"}) + "\n")
    res = independent.evaluate(runs, key)
    assert res["known_negative_fp_per_paper"] == 1.0
    assert res["candidate_confirm_rate"] == 1.0 and res["ran"] == 2
    assert "fraud" not in json.dumps({k: v for k, v in res.items() if k != "note"})
