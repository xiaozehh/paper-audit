"""SQLite ledger (design.md §4 M4)."""

from __future__ import annotations

import sqlite3
from importlib import resources
from pathlib import Path


def open_ledger(path: str | Path) -> sqlite3.Connection:
    """Open (and create if needed) a case ledger."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    schema = resources.files("paperaudit.ledger").joinpath("schema.sql").read_text("utf-8")
    conn.executescript(schema)
    return conn


# ───────────────────────── insert / query API (LED-01/02) ─────────────────────────

def insert_images(conn: sqlite3.Connection, doc_id: str, images: list[object]) -> int:
    rows = []
    for im in images:
        ph = getattr(im, "phash", None) or {}
        rows.append((f"{doc_id}:{im.id}", doc_id, getattr(im, "page", None),  # type: ignore[attr-defined]
                     str(list(getattr(im, "bbox", ()) or ())), getattr(im, "pixel_sha256", None),
                     format(ph.get("identity", 0), "016x") if isinstance(ph, dict) else None,
                     getattr(im, "hint", None) or getattr(im, "role", None)))
    conn.executemany("INSERT OR REPLACE INTO images (id, doc_id, page, bbox_json, "
                     "sha256_pixels, phash, role) VALUES (?,?,?,?,?,?,?)", rows)
    return len(rows)


def insert_identities(conn: sqlite3.Connection, doc_id: str,
                      facts: list[tuple[str, dict[str, list[str]], str]]) -> int:
    """facts: (source key e.g. 'Fig. 3', {'material': [...], 'distance': [...], ...}, verbatim)."""
    import json

    rows = []
    for i, (src, f, verbatim) in enumerate(facts):
        if not any(f.values()):
            continue
        rows.append((f"{doc_id}:id{i}", doc_id, src, ";".join(f.get("material", [])), None,
                     json.dumps({k: v for k, v in f.items() if k != "material"}), verbatim[:500]))
    conn.executemany("INSERT OR REPLACE INTO identities (id, doc_id, sample, material, "
                     "instrument, condition_json, verbatim) VALUES (?,?,?,?,?,?,?)", rows)
    return len(rows)


def values_in(conn: sqlite3.Connection, table_id: str) -> list[sqlite3.Row]:
    return list(conn.execute('SELECT * FROM "values" WHERE table_id = ? ORDER BY row_key, col_key',
                             (table_id,)))


def curves_of(conn: sqlite3.Connection, figure: str) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT * FROM curves WHERE figure = ? ORDER BY panel, id",
                             (figure,)))


def find_raw(conn: sqlite3.Connection, raw: str) -> list[sqlite3.Row]:
    """Every occurrence of a printed number (exact string) in the ledger."""
    return list(conn.execute('SELECT * FROM "values" WHERE raw = ?', (raw,)))
