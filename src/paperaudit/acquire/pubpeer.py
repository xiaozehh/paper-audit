"""PubPeer lookups (ACQ-04).

Findings from research (Dec 2026): PubPeer has no documented public API. Its own FAQ and its
staff describe the API as *keyed*: access is granted on request. The public site searches by
DOI, PMID or arXiv id. So by default this module does not query PubPeer at all: it produces the
search link for a reviewer to open, and stores the comment count and thread URL that a reviewer
records by hand. Comment text is never copied. A keyed adapter can be added once a key and its
documented endpoint are obtained from PubPeer; until then nothing here guesses an endpoint.

PubPeer threads are context, like publication notices: anonymous comments are leads to read,
never evidence by themselves.
"""

from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SEARCH = "https://pubpeer.com/search?q="


def search_url(identifier: str) -> str:
    return SEARCH + urllib.parse.quote(identifier.strip(), safe="")


def needs_section(dois: list[str]) -> str:
    """Markdown block for needs.md: one PubPeer search link per DOI."""
    if not dois:
        return ""
    lines = ["", "## External discussion (manual)", "",
             ("Open each link, then record what you see with "
              "`paperaudit pubpeer CASE_DIR DOI --comments N --url THREAD_URL` "
              "(counts and links only; do not copy comment text)."), ""]
    lines += [f"- [ ] {d}: {search_url(d)}" for d in dict.fromkeys(dois)]
    return "\n".join(lines) + "\n"


def record(case_dir: str | Path, doi: str, comments: int, url: str | None = None,
           reviewer: str = "user") -> Path:
    if comments < 0:
        raise ValueError("comments must be ≥ 0")
    path = Path(case_dir) / "pubpeer.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"doi": doi, "comments": comments, "url": url, "reviewer": reviewer,
                             "source": "manual", "at": datetime.now(UTC).isoformat()}) + "\n")
    return path


def load(case_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Latest manual record per DOI."""
    path = Path(case_dir) / "pubpeer.jsonl"
    out: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                out[d["doi"]] = d
    return out
