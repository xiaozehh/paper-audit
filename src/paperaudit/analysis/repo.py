"""Static audit of a paper's code repository (T1-04).

Deterministic checks on a local checkout (nothing is executed):

* the commit is pinned (``git rev-parse HEAD``) so findings refer to a fixed state;
* **test-set leakage** in Python files and notebooks: ``fit``/``fit_transform`` on a test
  split, scalers/encoders fitted on the full data before the split, model selection or early
  stopping on the test split, thresholds chosen on the test split;
* **hard-coded results**: numeric literals in plotting/reporting code that equal values reported
  in the paper (≥3 significant digits), which suggests figures are drawn from typed numbers rather
  than computed;
* **unseeded randomness** in scripts that produce reported numbers.

A repository that cannot be accessed is itself a ``reproducibility`` finding. Every finding is
a candidate for a person to read; none says the authors cheated.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ..models import Anchor, Category, Finding, Severity, Status

URL_RE = re.compile(r"https?://(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org|zenodo\.org|"
                    r"figshare\.com|osf\.io|codeocean\.com|huggingface\.co)/[^\s)\]>,;\"']+",
                    re.IGNORECASE)
TEST = re.compile(r"(^|_)(test|tst|holdout|eval)(_|$|\d)", re.IGNORECASE)
FULL = re.compile(r"^(x|data|df|features|x_all|x_full|dataset)$", re.IGNORECASE)
SPLITTERS = {"train_test_split", "KFold", "StratifiedKFold", "split"}
SELECT_KW = {"validation_data", "eval_set", "X_val", "valid_data"}
PLOT = re.compile(r"\b(plt\.|matplotlib|seaborn|plot\(|bar\(|savefig|print\(|to_latex|"
                  r"to_csv)", re.IGNORECASE)
RANDOM_USE = re.compile(r"\b(np\.random\.|random\.|torch\.rand|tf\.random\.)")
SEEDED = re.compile(r"(seed\(|random_state\s*=|manual_seed\(|set_seed\(|default_rng\(\s*\d)")


def repo_urls(text: str) -> list[str]:
    return list(dict.fromkeys(u.rstrip(".") for u in URL_RE.findall(text)))


@dataclass
class Source:
    path: str
    code: str
    cell: int | None = None


def _sources(root: Path) -> list[Source]:
    out: list[Source] = []
    for p in sorted(root.rglob("*")):
        if any(part.startswith(".") or part in {"venv", "node_modules", "site-packages"}
               for part in p.relative_to(root).parts):
            continue
        rel = str(p.relative_to(root))
        if p.suffix == ".py":
            out.append(Source(rel, p.read_text("utf-8", errors="replace")))
        elif p.suffix == ".ipynb":
            try:
                nb = json.loads(p.read_text("utf-8", errors="replace"))
            except json.JSONDecodeError:
                continue
            for i, c in enumerate(nb.get("cells", [])):
                if c.get("cell_type") == "code":
                    src = c.get("source", "")
                    out.append(Source(rel, "".join(src) if isinstance(src, list) else src, i))
    return out


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _name(node.value)
    return ""


def _call_name(c: ast.Call) -> str:
    return _name(c.func)


def leakage(src: Source) -> list[tuple[int, str]]:
    """(line, problem) pairs for one file or cell."""
    try:
        tree = ast.parse(src.code)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    split_line = min((n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call)
                      and _call_name(n) in SPLITTERS), default=None)
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        name = _call_name(n)
        args = [_name(a) for a in n.args]
        if name in {"fit", "fit_transform", "fit_resample"} and any(TEST.search(a) for a in args):
            hits.append((n.lineno, f"{name}() is called on a test split ({', '.join(args)})"))
        if (name in {"fit", "fit_transform"} and split_line is not None and n.lineno < split_line
                and args and FULL.match(args[0])):
            hits.append((n.lineno, (f"{name}({args[0]}) runs on the full data before the "
                                    f"train/test split on line {split_line}")))
        for kw in n.keywords:
            if kw.arg in SELECT_KW:
                val = kw.value
                names = ([_name(e) for e in val.elts] if isinstance(val, ast.Tuple | ast.List)
                         else [_name(val)])
                if any(TEST.search(x) for x in names):
                    hits.append((n.lineno, (f"model selection/early stopping uses the test split "
                                            f"({kw.arg}={', '.join(names)})")))
    for n in ast.walk(tree):  # threshold chosen on test predictions
        if isinstance(n, ast.Assign) and any("thresh" in _name(t).lower() for t in n.targets):
            used = {_name(x) for x in ast.walk(n.value)}
            if any(TEST.search(u) for u in used if u):
                hits.append((n.lineno, "a decision threshold is computed from test-split data"))
    return hits


def _literals(code: str) -> list[tuple[int, str]]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, float):
            seg = ast.get_source_segment(code, n) or repr(n.value)
            out.append((n.lineno, seg))
    return out


def _sig(raw: str) -> int:
    digits = raw.lstrip("-+").split("e")[0].split("E")[0].replace(".", "").lstrip("0")
    return len(digits)


def _f(doc_id: str, cat: Category, sev: Severity, loc: str, verb: str, observed: str,
       expected: str, missing: list[str], extra: dict[str, Any]) -> Finding:
    return Finding(finding_id=f"F-{uuid.uuid4().hex[:8]}", doc_id=doc_id, category=cat,
                   status=Status.candidate, severity=sev, detector="repo.static.v1",
                   anchors=[Anchor(doc_id=doc_id, locator=loc, verbatim=verb[:200])],
                   observed=observed, expected=expected, benign_explanations_tried=[],
                   missing=missing, extra=extra)


def commit_of(root: Path) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                           text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None


def audit_repo(root: str | Path | None, doc_id: str, paper_values: list[str],
               url: str | None = None) -> tuple[list[Finding], dict[str, Any]]:
    """Return findings and a coverage record (files read, commit, values compared)."""
    if root is None or not Path(root).is_dir():
        f = _f(doc_id, Category.reproducibility, Severity.minor, url or "code availability",
               url or "", f"code repository {url or '(none given)'} could not be accessed",
               "code stated as available can be inspected",
               ["is the repository private, moved, or never published?"], {"url": url})
        return [f], {"accessible": False, "url": url}
    root = Path(root)
    srcs = _sources(root)
    commit = commit_of(root)
    found: list[Finding] = []
    for s in srcs:
        loc = f"{s.path}" + (f" cell {s.cell}" if s.cell is not None else "")
        lines = s.code.splitlines()
        for ln, what in leakage(s):
            found.append(_f(doc_id, Category.methodology, Severity.major, f"{loc}:{ln}",
                            lines[ln - 1].strip() if 0 < ln <= len(lines) else "", what,
                            "test data is used once, after all fitting and selection",
                            ["is this split really the reported test set?"],
                            {"commit": commit, "file": s.path, "line": ln}))
        if RANDOM_USE.search(s.code) and not SEEDED.search(s.code) and PLOT.search(s.code):
            found.append(_f(doc_id, Category.reproducibility, Severity.info, loc, "",
                            "random numbers are drawn without a fixed seed in code that "
                            "reports or plots results", "seeded, reproducible runs",
                            ["is a seed set in another module?"],
                            {"commit": commit, "file": s.path}))
    wanted: dict[str, str] = {}
    for v in paper_values:
        try:
            d = Decimal(v.replace(",", ""))
        except InvalidOperation:
            continue
        if _sig(v) >= 3:
            wanted[str(d.normalize())] = v
    for s in srcs:
        if not PLOT.search(s.code):
            continue
        hits = []
        for ln, raw in _literals(s.code):
            try:
                key = str(Decimal(raw).normalize())
            except InvalidOperation:
                continue
            if key in wanted and _sig(raw) >= 3:
                hits.append((ln, raw))
        if len(hits) >= 3:
            loc = s.path + (f" cell {s.cell}" if s.cell is not None else "")
            found.append(_f(doc_id, Category.reproducibility, Severity.minor,
                            f"{loc}:{hits[0][0]}", ", ".join(r for _, r in hits[:8]),
                            f"{len(hits)} values reported in the paper are typed as literals in "
                            "plotting/reporting code", "reported numbers are computed from data",
                            ["are these copied from logs on purpose (e.g. a summary script)?",
                             "is the computation that produced them in the repository?"],
                            {"commit": commit, "file": s.path, "literals": hits}))
    return found, {"accessible": True, "commit": commit, "files": len({s.path for s in srcs}),
                   "sources": len(srcs), "values_compared": len(wanted)}
