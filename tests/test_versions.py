from __future__ import annotations

import json

from paperaudit.acquire.metadata import parse_crossref
from paperaudit.eval.costs import collect, table


def test_relations_and_costs(tmp_path):
    w = parse_crossref({"DOI": "10.5555/x", "title": ["T"], "relation": {
        "has-preprint": [{"id-type": "doi", "id": "10.5555/pre"}]}})
    assert w.relations == [{"type": "has-preprint", "doi": "10.5555/pre"}]
    d = tmp_path / "run"
    (d / "logs").mkdir(parents=True)
    (d / "logs" / "audit_run.jsonl").write_text(json.dumps(
        {"detector_id": "x.v1", "result": "ran", "n_tested": 5, "n_candidates": 1,
         "duration_ms": 20}) + "\n")
    (d / "findings.json").write_text(json.dumps({"findings": [
        {"detector": "x.v1", "human_review": {"decision": "confirmed"}}]}))
    s = collect([d])
    assert s["x.v1"]["runs"] == 1 and s["x.v1"]["review_confirmed"] == 1
    assert "| x.v1 | 1 |" in table(s)


def test_identity_and_diff(tmp_path):
    import pytest

    mpl = pytest.importorskip("matplotlib")
    mpl.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    from paperaudit.acquire.versions import check_identity, diff_versions

    def write(path, body):
        with PdfPages(path) as pp:
            fig = plt.figure(figsize=(8.5, 11))
            fig.text(0.1, 0.9, "Stable transfer of optical frequency over fibre links")
            fig.text(0.1, 0.85, "https://doi.org/10.5555/abc.123")
            fig.text(0.1, 0.8, body)
            pp.savefig(fig)
            plt.close(fig)

    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    write(a, "The instability reaches 3.21 at 100 s and 4.56 at 1000 s.")
    write(b, "The instability reaches 3.21 at 100 s and 4.65 at 1000 s.")
    assert check_identity(a, "10.5555/abc.123", None).ok
    assert not check_identity(a, "10.5555/other.9", None).ok
    d = diff_versions(a, b)
    assert [x["raw"] for x in d["only_a"]] == ["4.56"] and [x["raw"] for x in d["only_b"]] == ["4.65"]
