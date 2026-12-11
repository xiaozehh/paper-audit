import pytest

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")

from fixtures_pdf import make_pdf, prose_lines, two_column_page

from paperaudit.extract.captions import locate, mentions
from paperaudit.extract.layout import analyze_document
from paperaudit.extract.pdf import PdfDocument


def run(tmp_path, pages):
    path = make_pdf(tmp_path / "doc.pdf", pages)
    with PdfDocument(path) as doc:
        layout = analyze_document(doc)
        return locate(doc, layout), mentions(layout)


def by_id(found):
    return {x.id: x for x in found}


FIGURE_PAGE = [
    *prose_lines(80, 4),
    ("rect", 100, 160, 300, 150),
    ("line", 110, 300, 390, 180),
    ("text", 106, 172, "(a)"),
    ("text", 256, 172, "(b)"),
    ("text", 230, 330, "Time (s)"),
    ("text", 56, 350, "Fig. 3. Synthetic response of the test system under two conditions,"),
    ("text", 56, 362, "shown for both channels."),
    *prose_lines(400, 2),
    ("text", 56, 428, "as shown in Fig. 3(b), the response of the synthetic system is flat"),
    ("text", 56, 442, "Fig. 4 shows the comparison of the two synthetic systems in detail here"),
    *prose_lines(456, 2),
]

TABLE_PAGE = [
    *prose_lines(60, 2),
    ("text", 56, 100, "Table 2. Results of the synthetic benchmark."),
    ("line", 56, 108, 400, 108),
    ("text", 56, 122, "Method"), ("text", 200, 122, "PSNR"), ("text", 300, 122, "SSIM"),
    ("line", 56, 128, 400, 128),
    ("text", 56, 142, "A"), ("text", 200, 142, "31.20"), ("text", 300, 142, "0.912"),
    ("text", 56, 156, "B"), ("text", 200, 156, "32.45"), ("text", 300, 156, "0.925"),
    ("text", 56, 170, "Ours"), ("text", 200, 170, "33.10"), ("text", 300, 170, "0.931"),
    ("line", 56, 178, 400, 178),
    *prose_lines(220, 3),
    ("textb", 56, 300, "Table 3"), ("text", 100, 300, "Synthetic values without punctuation"),
    ("text", 56, 316, "x"), ("text", 200, 316, "1.5"),
    ("text", 56, 330, "y"), ("text", 200, 330, "2.5"),
    *prose_lines(370, 2),
    ("text", 150, 420, "E = m c^2"), ("text", 500, 420, "(12)"),
]


def test_figure_caption_region_and_panels(tmp_path):
    found, _ = run(tmp_path, [FIGURE_PAGE])
    fig = by_id(found)["Fig. 3"]
    assert fig.kind == "figure" and fig.page == 1 and fig.confidence == "high"
    assert fig.caption.endswith("shown for both channels.")       # continuation line joined
    assert fig.region_basis == "graphics"
    x0, top, x1, bottom = fig.region
    assert x0 <= 101 and x1 >= 399 and top <= 161 and 309 <= bottom < 350
    assert [p[0] for p in fig.panels] == ["a", "b"]


def test_sentence_starting_with_label_is_not_a_caption(tmp_path):
    found, _ = run(tmp_path, [FIGURE_PAGE])
    assert "Fig. 4" not in by_id(found)


def test_mentions_indexed_with_panel(tmp_path):
    _, ms = run(tmp_path, [FIGURE_PAGE])
    refs = {(m.kind, m.label, m.panel) for m in ms}
    assert ("figure", "3", "b") in refs
    assert ("figure", "4", None) in refs
    assert all(not m.text.startswith("Fig. 3. Synthetic") for m in ms)   # caption itself excluded


def test_table_caption_region_below(tmp_path):
    found, _ = run(tmp_path, [TABLE_PAGE])
    tab = by_id(found)["Table 2"]
    assert tab.kind == "table" and tab.region_basis == "rules"
    _x0, top, x1, bottom = tab.region
    assert top < 112 and 176 <= bottom < 210 and x1 >= 330


def test_bold_label_without_punctuation_is_caption(tmp_path):
    found, _ = run(tmp_path, [TABLE_PAGE])
    tab = by_id(found)["Table 3"]
    assert tab.region_basis == "text"
    assert 300 < tab.region[1] and tab.region[3] < 370


def test_equation_number(tmp_path):
    found, _ = run(tmp_path, [TABLE_PAGE])
    eq = by_id(found)["Eq. 12"]
    assert eq.kind == "equation" and "E = m c^2" in eq.caption


def test_supplementary_and_roman_labels(tmp_path):
    page = [*prose_lines(60, 2),
            ("text", 56, 100, "Table S1: Supplementary synthetic data."),
            ("text", 56, 116, "p"), ("text", 200, 116, "0.5"),
            *prose_lines(160, 2),
            ("text", 56, 220, "TABLE II"),
            ("text", 56, 236, "q"), ("text", 200, 236, "0.7"),
            *prose_lines(280, 2)]
    found, _ = run(tmp_path, [page])
    ids = by_id(found)
    assert ids["Table S1"].supplementary
    assert "Table II" in ids


def test_caption_in_left_column_stays_in_left_column(tmp_path):
    page = [*two_column_page(8, top=80)]
    page += [("rect", 70, 210, 150, 90),
             ("text", 56, 320, "Fig. 1. Left column synthetic figure."),
             ("rect", 330, 210, 150, 90)]
    page += two_column_page(8, top=360)
    found, _ = run(tmp_path, [page])
    fig = by_id(found)["Fig. 1"]
    assert fig.column == 0
    assert fig.region[2] < 300            # does not swallow the right-column rectangle


def test_no_captions_in_plain_prose(tmp_path):
    found, ms = run(tmp_path, [prose_lines(80, 20)])
    assert found == [] and ms == []


SI_PAGE = [
    *prose_lines(60, 2),
    ("text", 56, 100, "Table S4 Thermal properties of sample K2"),
    ("text", 56, 116, "T"), ("text", 200, 116, "k"),
    ("text", 56, 130, "25"), ("text", 200, 130, "120.5"),
    ("text", 56, 144, "100"), ("text", 200, 144, "131.7"),
    *prose_lines(220, 2),
]


def test_plain_supplementary_caption_without_punctuation(tmp_path):
    found, _ = run(tmp_path, [SI_PAGE])
    assert "Table S4" in by_id(found)
