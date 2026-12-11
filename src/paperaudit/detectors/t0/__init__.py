"""T0 detectors: run on every paper (design.md §4 M5).

Implemented: range.metric_domain, recompute.derived, stats.constraints, dup.table_rows,
             pattern.sequence, pattern.grid,
             dup.curves_intra
Planned:     physics.bounds, pattern.grid, pattern.sequence, consistency.text_vs_tables,
             dup.images_intra, provenance.baseline_tagging,
             meta.publication_status
"""

from . import (  # noqa: F401
    derived,
    dup_curves,
    dup_rows,
    metric_domain,
    patterns,
    stats_constraints,
)
