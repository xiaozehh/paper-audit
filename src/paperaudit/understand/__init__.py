"""M3 Understand (docs/design.md). Planned for milestone M-b.

Claim card, semantic labels (method/dataset/metric), experimental identities, metric ontology.
Every annotation must quote source text verbatim; otherwise it is dropped.
"""

from .core import (
    Claim,
    ClaimCard,
    TableLabels,
    Understanding,
    apply_labels,
    claim_task,
    table_task,
    understand,
)

__all__ = ["Claim", "ClaimCard", "TableLabels", "Understanding", "apply_labels",
           "claim_task", "table_task", "understand"]
