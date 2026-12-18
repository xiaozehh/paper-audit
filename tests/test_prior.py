from paperaudit.provenance.prior import shared_data_refs


def test_shared_data_refs():
    t = ("We use the same fibre link as in [12]. The samples were prepared following the "
         "procedure of [3–5]. Deep learning has been widely used [7].")
    got = shared_data_refs(t)
    assert set(got) == {"12", "3", "4", "5"}
