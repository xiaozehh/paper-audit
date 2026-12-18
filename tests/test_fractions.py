from paperaudit.detectors.fractions import apply


def test_share_above_one_is_impossible():
    bad = "The P/(P + Q) fraction increases from 0.3 in sample A to 1.3 in sample B."
    assert [f.extra["value"] for f in apply("D", bad)] == ["1.3"]
    ok = "The X/(X + Y) share rises from 30 % to 45 % with the additive."
    assert apply("D", ok) == []
    assert apply("D", "The P/Q ratio increases from 0.3 to 1.3 here.") == []
