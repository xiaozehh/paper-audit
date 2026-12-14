from paperaudit.detectors.fractions import apply


def test_share_above_one_is_impossible():
    bad = "The HFB/(HFB + LFB) ratio increases from 0.3 in electrolyte A to 1.4 in electrolyte B."
    assert [f.extra["value"] for f in apply("D", bad)] == ["1.4"]
    ok = "The X/(X + Y) share rises from 30 % to 45 % with the additive."
    assert apply("D", ok) == []
    assert apply("D", "The HFB/LFB ratio increases from 0.3 to 1.4 here.") == []
