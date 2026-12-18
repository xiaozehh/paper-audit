"""paper-audit: evidence-first screening of scientific papers.

See docs/design.md for the architecture. Module map:

    acquire/      M1  metadata, open-access files, needs.md / inbox
    extract/      M2  text, tables, numbers, curves, images (with anchors)
    understand/   M3  claim card, semantic and experimental-identity annotation
    ledger/       M4  SQLite ledger
    detectors/    M5  plugin detectors (T0 / T1 / T2)
    provenance/   M6  one-hop source checks
    investigate/  M7  human-gated expansion to related papers
    fingerprint/  M8  cross-document index
    review/       M9  proposer / refuter / rule-based adjudicator
    synthesis/    M10 root-cause merge, intent tags, report
    auditlog.py   M11 run, finding, expansion and review logs
"""

__version__ = "0.1.0"
