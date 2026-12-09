"""M9 Review (docs/design.md). Planned for milestone M-b.

Proposer (LLM) → refuter (different model family; may only add CONTESTED) →
rule-based adjudicator (config/rules.yaml, rules implemented as named functions).
"""

from .adjudicator import adjudicate, load_rules

__all__ = ["adjudicate", "load_rules"]
