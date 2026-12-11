"""The injection benchmark itself: small run, every injected error caught, no false positive."""

from __future__ import annotations

import pytest

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")

from paperaudit.eval.inject import TYPES, generate, run


def test_generator_is_seeded():
    a = [s.ops for s in generate(2, 2, seed=7, hard=True)]
    b = [s.ops for s in generate(2, 2, seed=7, hard=True)]
    assert a == b


@pytest.mark.parametrize("hard", [False, True])
def test_small_benchmark(tmp_path, hard):
    r = run(tmp_path, n_per_type=2, n_clean=4, seed=3, hard=hard)
    assert all(r.caught.get(k, 0) == 2 for k in TYPES), r.misses
    assert r.clean_with_findings == 0, r.false_positives
