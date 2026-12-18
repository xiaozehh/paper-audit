from __future__ import annotations

import json
from pathlib import Path

from paperaudit.analysis.repo import audit_repo, repo_urls
from paperaudit.models import Category

LEAKY = """
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
scaler = StandardScaler()
X = scaler.fit_transform(X)
X_train, X_test, y_train, y_test = train_test_split(X, y)
model.fit(X_test, y_test)
model.fit(X_train, y_train, eval_set=[X_test])
threshold = best_cut(y_test, p_test)
"""
CLEAN = """
from sklearn.model_selection import train_test_split
X_train, X_test, y_train, y_test = train_test_split(X, y, random_state=0)
scaler.fit(X_train)
model.fit(scaler.transform(X_train), y_train, eval_set=[X_val])
print(model.score(scaler.transform(X_test), y_test))
"""
PLOT = "import matplotlib.pyplot as plt\nacc = [91.37, 88.42, 79.15]\nplt.bar([1, 2, 3], acc)\n"


def test_leakage_and_literals(tmp_path: Path) -> None:
    (tmp_path / "train.py").write_text(LEAKY)
    nb = {"cells": [{"cell_type": "code", "source": PLOT.splitlines(True)}]}
    (tmp_path / "fig.ipynb").write_text(json.dumps(nb))
    found, cov = audit_repo(tmp_path, "d", ["91.37", "88.42", "79.15", "3"])
    msgs = [f.observed for f in found]
    assert sum("test split" in m for m in msgs) >= 2
    assert any("full data before" in m for m in msgs)
    assert any("threshold" in m for m in msgs)
    assert any("typed as literals" in m for m in msgs)
    assert cov["accessible"] and cov["values_compared"] == 3


def test_clean_and_missing(tmp_path: Path) -> None:
    (tmp_path / "train.py").write_text(CLEAN)
    found, _ = audit_repo(tmp_path, "d", ["91.37"])
    assert found == []
    found, cov = audit_repo(None, "d", [], url="https://github.com/example/missing")
    assert found[0].category == Category.reproducibility and not cov["accessible"]


def test_urls() -> None:
    t = "Code: https://github.com/example/repo. Data at https://zenodo.org/records/1 (CC-BY)."
    assert repo_urls(t) == ["https://github.com/example/repo", "https://zenodo.org/records/1"]
