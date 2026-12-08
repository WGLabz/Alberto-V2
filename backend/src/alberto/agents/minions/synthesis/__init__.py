"""Hub-hosted Synthesis Minion (opt-in StateBackend deep knowledge synthesis)."""

from alberto.agents.bots.memory.synthesis import (
    SYNTHESIS_MINION_ID,
    DeepKnowledgeSynthesizer,
    SynthesisResult,
)

SynthesisMinionService = DeepKnowledgeSynthesizer

__all__ = [
    "SYNTHESIS_MINION_ID",
    "DeepKnowledgeSynthesizer",
    "SynthesisMinionService",
    "SynthesisResult",
]
