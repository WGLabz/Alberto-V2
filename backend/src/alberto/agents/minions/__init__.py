"""Hub-hosted non-chat specialized Minions (one folder per minion, like bots)."""

from alberto.agents.minions.graph import (
    GRAPH_MINION_ID,
    GraphMinionService,
    seed_builtin_minions,
)
from alberto.agents.minions.synthesis import (
    SYNTHESIS_MINION_ID,
    SynthesisMinionService,
)

__all__ = [
    "GRAPH_MINION_ID",
    "SYNTHESIS_MINION_ID",
    "GraphMinionService",
    "SynthesisMinionService",
    "seed_builtin_minions",
]
