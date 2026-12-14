"""T0 detectors: run on every paper (design.md §4 M5).

Implemented: range.metric_domain, recompute.derived, stats.constraints, dup.table_rows,
             pattern.sequence, pattern.grid,
             dup.curves_intra, physics.bounds, dup.images_intra
Planned:     consistency.text_vs_tables,
             provenance.baseline_tagging,
             meta.publication_status
"""

from . import (  # noqa: F401
    derived,
    dup_curves,
    dup_images,
    dup_rows,
    metric_domain,
    patterns,
    physics,
    stats_constraints,
)
