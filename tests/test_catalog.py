from __future__ import annotations

import importlib.util
from pathlib import Path


def test_detector_catalog_is_current():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("gen", root / "scripts" / "gen_detector_catalog.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert (root / "docs" / "detector_catalog.md").read_text("utf-8") == mod.render(), \
        "run python scripts/gen_detector_catalog.py"
