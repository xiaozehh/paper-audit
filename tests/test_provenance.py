"""One-hop provenance on synthetic papers: references, citations, inbox matching, outcomes."""

from __future__ import annotations

import pytest

from paperaudit.provenance.references import markers

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")

from fixtures_pdf import make_pdf, prose_lines

from paperaudit.case import init_case, run_case


def row(y, *cells):
    return [("text", x, y, t) for x, t in cells]


def test_markers():
    assert markers("Alpha [3]") == ["3"]
    assert markers("see [2, 5] and [7–9]") == ["2", "5", "7", "8", "9"]
    assert markers("x[a]") == []


MAIN = [
    *prose_lines(60, 2),
    ("text", 56, 100, "Table 1. Error of the synthetic methods on three sets."),
    ("line", 56, 108, 420, 108),
    *row(122, (56, "Method"), (200, "Set A"), (280, "Set B"), (360, "Set C")),
    ("line", 56, 128, 420, 128),
    *row(142, (56, "Alpha [1]"), (200, "12.31"), (280, "15.47"), (360, "18.02")),
    *row(156, (56, "Beta [2]"), (200, "11.08"), (280, "14.66"), (360, "17.35")),
    *row(170, (56, "Ours"), (200, "9.12"), (280, "12.20"), (360, "15.01")),
    ("line", 56, 178, 420, 178),
    *prose_lines(200, 6),
    ("text", 56, 300, "References"),
    ("text", 56, 316, ("[1] A. Synth, Coding synthetic signals, J. Synth. Res. 2020. "
                       "doi:10.5555/synth.0001")),
    ("text", 56, 330, ("[2] B. Synth, Faster synthetic coding, J. Synth. Res. 2021. "
                       "doi:10.5555/synth.0002")),
    ("text", 56, 344, "[3] C. Synth, An unrelated synthetic study, J. Synth. Res. 2019."),
]


def cited(doi: str, rows: list[tuple[str, str, str, str]]) -> list:
    ops = [("text", 56, 60, f"Synthetic source paper. doi:{doi}"), *prose_lines(80, 3),
           ("text", 56, 140, "Table 2. Results of the synthetic methods."),
           ("line", 56, 148, 420, 148),
           *row(162, (56, "Method"), (200, "Set A"), (280, "Set B"), (360, "Set C")),
           ("line", 56, 168, 420, 168)]
    for i, (k, a, b, c) in enumerate(rows):
        ops += row(182 + 14 * i, (56, k), (200, a), (280, b), (360, c))
    ops += [("line", 56, 182 + 14 * len(rows), 420, 182 + 14 * len(rows)),
            *prose_lines(240 + 14 * len(rows), 4)]
    return ops


def test_case_provenance_one_hop(tmp_path):
    case = init_case(tmp_path, "c", None, "agent-hosted")
    make_pdf(case / "inbox" / "a_main.pdf", [MAIN])
    # [1] reports Alpha's numbers in Alpha's row: copied, disclosed
    make_pdf(case / "inbox" / "b_one.pdf", [cited("10.5555/synth.0001", [
        ("Alpha", "12.31", "15.47", "18.02"), ("Gamma", "13.90", "16.10", "19.44")])])
    # [2] reports the numbers given for Beta under a different method: misassigned
    make_pdf(case / "inbox" / "c_two.pdf", [cited("10.5555/synth.0002", [
        ("Beta", "11.95", "15.02", "17.80"), ("Delta", "11.08", "14.66", "17.35")])])
    (case / "case.yaml").write_text((case / "case.yaml").read_text() + "main: a_main.pdf\n")

    state = run_case(case)
    prov = state["provenance"]
    assert prov["reference_style"] == "numbered"
    assert prov["references_wanted"] == ["1", "2"] and prov["available"] == ["1", "2"]
    report = (case / "work" / "a_main" / "report" / "REPORT.md").read_text("utf-8")
    assert "provenance (one hop): 2 cited baseline rows" in report
    import json
    findings = json.loads((case / "work" / "a_main" / "findings.json").read_text("utf-8"))
    outcomes = {f["anchors"][0]["verbatim"]: f["extra"]["outcome"] for f in findings
                if f["category"] == "provenance"}
    assert outcomes == {"Alpha [1]": "copied", "Beta [2]": "misassigned_rows"}
    mis = next(f for f in findings if f["extra"].get("outcome") == "misassigned_rows")
    assert mis["status"] == "candidate" and mis["severity"] == "major"
    assert "Delta" in mis["observed"]


def test_needs_lists_missing_cited_papers(tmp_path):
    case = init_case(tmp_path, "c", None, "agent-hosted")
    make_pdf(case / "inbox" / "main.pdf", [MAIN])
    state = run_case(case)
    assert state["provenance"]["missing"] == ["1", "2"]
    needs = (case / "needs.md").read_text("utf-8")
    assert "10.5555/synth.0001" in needs and "Table 1 row 'Alpha [1]'" in needs
