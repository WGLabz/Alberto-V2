"""Hub-hosted non-chat specialized Minions (one folder per minion, like bots)."""

from alberto.agents.minions.compaction import (
    COMPACTION_MINION_ID,
    CompactionMinionService,
)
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
    "COMPACTION_MINION_ID",
    "GRAPH_MINION_ID",
    "SYNTHESIS_MINION_ID",
    "CompactionMinionService",
    "GraphMinionService",
    "SynthesisMinionService",
    "seed_builtin_minions",
]
