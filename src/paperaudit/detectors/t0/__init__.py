"""T0 detectors: run on every paper (design.md §4 M5).

Implemented: range.metric_domain, recompute.derived, stats.constraints, dup.table_rows
Planned:     physics.bounds, pattern.grid, pattern.sequence, consistency.text_vs_tables,
             dup.curves_intra, dup.images_intra, provenance.baseline_tagging,
             meta.publication_status
"""

from . import derived, dup_rows, metric_domain, stats_constraints  # noqa: F401
