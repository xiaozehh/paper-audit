from __future__ import annotations

from types import SimpleNamespace as NS

from paperaudit.detectors.identity import apply, facts


def loc(kind: str, label: str, caption: str) -> NS:
    return NS(kind=kind, label=label, page=1, caption=caption)


def test_facts():
    f = facts("Results for SiCp/2009Al at 25 °C over 100 km of fibre, alloy 7075-T6 (2019)")
    assert f["distance"] == {"100 km"} and f["temperature"] == {"25 °C"}
    assert {"SiCp/2009Al", "7075-T6"} <= f["material"] and "2019" not in f["material"]


def test_caption_vs_citing_sentence_and_equal_data():
    located = [loc("figure", "3", "Fig. 3. Stability over 2000 km of fibre."),
               loc("figure", "7", "Fig. 7. Stability over 1000 km of fibre."),
               loc("table", "2", "Table 2. Properties of alloy 2195.")]
    text = ("The link stability over 1000 km is shown in Fig. 3 for all averaging times. "
            "Fig. 7 compares the 1000 km and 2000 km links in detail. "
            "We list the properties of alloy 7075 in Table 2 for reference only.")
    located[0].caption = "Fig. 3. Stability. (a) 100 km; (b) 2000 km of fibre."
    got = apply("D", text, located, crosslinks=[("Fig. 3#b", "Fig. 7")])
    kinds = sorted((f.extra["type"], bool(f.extra.get("equal_data"))) for f in got)
    assert kinds == [("distance", False), ("distance", True), ("material", False)]
