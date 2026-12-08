"""Graph Minion folder package (prompt.md, skills.md, service.py)."""

from alberto.agents.minions.graph.service import (
    GRAPH_MINION_ID,
    GraphMinionService,
    seed_builtin_minions,
)

__all__ = ["GRAPH_MINION_ID", "GraphMinionService", "seed_builtin_minions"]
