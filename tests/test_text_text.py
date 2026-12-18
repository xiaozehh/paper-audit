"""Synthetic passages only."""
from __future__ import annotations

from paperaudit.detectors.text_text import apply

POS = ("Abstract. On the test set the network reaches an MAE of 2.315 K and an SSIM of 0.874, "
       "and generalises to other shapes. " + "Filler text about methods. " * 20 +
       "Conclusions. The test results show a MAE of 2.74 K and a SSIM of 0.874.")
NEG_BASELINES = ("Our model outperforms the standard network (MAE 3.102 K, SSIM 0.861) and the "
                 "baseline (MAE 3.477 K, SSIM 0.861). " + "Filler. " * 60 +
                 "In summary, the MAE of 2.315 K with an SSIM of 0.874 is the best.")
NEG_DIFFERENT_EXPERIMENT = ("On the test set the MAE is 2.315 with an SSIM of 0.874. " + "x " * 200
                            + "Across geometries the MAE is 4.05 with an SSIM of 0.83.")
NEG_ROUNDED = ("The MAE of 2.315 and SSIM of 0.874 on the test set. " + "y " * 200
               + "We obtained an MAE of 2.31 and an SSIM of 0.874.")


def test_same_experiment_two_values() -> None:
    f = apply("d", POS)
    assert len(f) == 1 and f[0].extra["values"] == ["2.315", "2.74"]
    assert f[0].extra["companions"] == [("ssim", "0.874")]


def test_negatives() -> None:
    assert apply("d", NEG_BASELINES) == []
    assert apply("d", NEG_DIFFERENT_EXPERIMENT) == []
    assert apply("d", NEG_ROUNDED) == []


def test_alias_and_abbreviation_are_one_metric() -> None:
    metrics = {"MAE": {"aliases": ["mean absolute error"]}, "SSIM": {"aliases": []}}
    text = ("On the test set the mean absolute error (MAE) of 2.315 and an SSIM of 0.874. "
            + "z " * 200 + "The test results show a MAE of 2.74 and a SSIM of 0.874.")
    assert len(apply("d", text, metrics)) == 1
