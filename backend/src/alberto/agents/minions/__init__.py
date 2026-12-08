"""Hub-hosted non-chat specialized Minions (one folder per minion, like bots)."""

from alberto.agents.minions.graph import (
    GRAPH_MINION_ID,
    GraphMinionService,
    seed_builtin_minions,
)

__all__ = ["GRAPH_MINION_ID", "GraphMinionService", "seed_builtin_minions"]
