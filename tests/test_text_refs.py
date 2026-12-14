from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace as NS

from paperaudit.detectors.text_refs import apply


def val(loc: str, v: str) -> NS:
    return NS(anchor=NS(locator=loc), parsed=Decimal(v))


def test_text_number_checked_in_cited_table_and_figure():
    values = [val("Table 2, row 'Ours', col 'RMSE'", "0.312"),
              val("Table 2, row 'Base', col 'RMSE'", "0.457")]
    curves = [NS(status="ok", figure="Fig. 4", points=[(1.0, 88.1), (2.0, 91.7)])]
    text = ("Our method reaches an RMSE of 0.31 as shown in Table 2. "
            "The base model gives 0.52 in Table 2. "
            "The accuracy rises to 92 % at the second step (Fig. 4b). "
            "It peaks at 97.5 % (Fig. 4). Unrelated sentence with 12.5 and no source.")
    got = {f.extra["number"] for f in apply("D", text, values, curves)}
    assert got == {"0.52", "97.5"}


def test_unextracted_source_is_skipped():
    assert apply("D", "The error is 0.52 (Table 3).", [val("Table 2, row", "0.1")], []) == []
