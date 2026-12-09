"""End-to-end: synthetic PDF → tables → detectors → ledger, findings, evidence, REPORT.md."""

from __future__ import annotations

import json
import sqlite3

import pytest

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")

from click.testing import CliRunner
from fixtures_pdf import make_pdf, prose_lines

from paperaudit.cli import main
from paperaudit.extract.captions import locate
from paperaudit.extract.layout import analyze_document
from paperaudit.extract.pdf import PdfDocument
from paperaudit.extract.tables import extract_tables
from paperaudit.pipeline import run_pdf


def row(y, *cells):
    return [("text", x, y, t) for x, t in cells]


# Two metric groups over three methods each; the group labels sit on a second header line
# below the method names and are left-aligned (the layout that used to glue columns).
GROUPED = [
    *prose_lines(60, 2),
    ("text", 56, 100, "Table 3. Rate and quality of three methods on synthetic sequences."),
    ("line", 56, 108, 540, 108),
    *row(120, (230, "Alpha"), (290, "Beta"), (350, "Ours"), (410, "Alpha"), (470, "Beta"),
         (520, "Ours")),
    ("line", 210, 126, 540, 126),
    *row(136, (56, "Sequence"), (226, "BD-rate (%)"), (420, "BD-PSNR (dB)")),
    ("line", 56, 142, 540, 142),
    *row(156, (56, "seq-one"), (230, "-21.10"), (296, "/"), (350, "-40.50"), (410, "0.81"),
         (476, "/"), (520, "1.32")),
    *row(170, (56, "seq-two"), (230, "-23.40"), (296, "/"), (350, "-44.70"), (410, "0.93"),
         (476, "/"), (520, "1.40")),
    *row(184, (56, "seq-three"), (236, "/"), (290, "-30.20"), (350, "-104.90"), (416, "/"),
         (470, "1.10"), (520, "2.05")),
    *row(198, (56, "Average"), (230, "-22.25"), (290, "-30.20"), (350, "-70.00"), (410, "0.87"),
         (470, "1.10"), (520, "1.59")),
    ("line", 56, 206, 540, 206),
    *prose_lines(240, 25),
]


def test_grouped_header_columns(tmp_path):
    path = make_pdf(tmp_path / "g.pdf", [GROUPED])
    with PdfDocument(path) as doc:
        layout = analyze_document(doc)
        t = {t.id: t for t in extract_tables(layout, locate(doc, layout), doc)}["Table 3"]
    assert t.n_cols == 7
    assert t.columns[1:] == ["Alpha / BD-rate (%)", "Beta / BD-rate (%)", "Ours / BD-rate (%)",
                             "Alpha / BD-PSNR (dB)", "Beta / BD-PSNR (dB)",
                             "Ours / BD-PSNR (dB)"]
    assert t.cell("seq-one", "Beta / BD-rate (%)").status == "empty"
    assert str(t.cell("seq-three", "Ours / BD-rate (%)").value) == "-104.90"


def test_run_pdf_end_to_end(tmp_path):
    path = make_pdf(tmp_path / "g.pdf", [GROUPED])
    res = run_pdf(path, tmp_path / "out")
    by_det: dict[str, list] = {}
    for f in res.open_findings:
        by_det.setdefault(f.detector, []).append(f)

    # BD-rate below −100 % for the own method → D
    dom = by_det["range.metric_domain.v1"]
    assert len(dom) == 1 and "seq-three" in dom[0].anchors[0].locator
    assert [t.value for t in dom[0].intent_tags] == ["D"]

    # Ours BD-rate average is −70.00 but the members give −63.37: reported better → D.
    # Every other average matches its members (empty '/' cells are skipped).
    der = by_det["recompute.derived.v1"]
    assert [f.anchors[0].locator for f in der] == [
        "Table 3, row 'Average', col 'Ours / BD-rate (%)'"]
    assert der[0].direction.favors_authors is True

    out = tmp_path / "out"
    report = (out / "report" / "REPORT.md").read_text("utf-8")
    assert "range.metric_domain.v1" in report and "## Open findings" in report
    assert json.loads((out / "findings.json").read_text("utf-8"))
    logs = (out / "logs" / "audit_run.jsonl").read_text("utf-8").splitlines()
    assert len(logs) == len(res.runs)
    assert any((out / "evidence").glob("*.png"))
    with sqlite3.connect(out / "ledger.sqlite") as conn:
        n = conn.execute('SELECT COUNT(*) FROM "values" WHERE metric = ?', ("BD-rate",))
        assert n.fetchone()[0] == 9      # 12 cells minus three empty "/"


def test_cli_run(tmp_path):
    path = make_pdf(tmp_path / "g.pdf", [GROUPED])
    r = CliRunner().invoke(main, ["run", str(path), "--out", str(tmp_path / "o"), "--json",
                                  "--no-evidence"])
    assert r.exit_code == 0, r.output
    summary = json.loads(r.output)
    assert summary["open_findings"] >= 2
    assert summary["runs"]["stats.constraints.v1"]["result"] == "not_run"
