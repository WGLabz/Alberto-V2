"""Phase 1 Entry POC-2 (P1-04): Deep Agents 0.7.x StateBackend Zero-Host-Disk Lockdown."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable

from alberto.worker.deep_adapter import build_deep_agent_graph


class _WriteAttemptModel(BaseChatModel):
    """Attempts to call write_file to test that StateBackend touches zero host disk."""

    @property
    def _llm_type(self) -> str:
        return "poc2-write-attempt"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if any(isinstance(m, ToolMessage) for m in messages):
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="Virtual write done"))]
            )
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "name": "write_file",
                                "args": {"file_path": "/scratch.txt", "content": "in-memory-only"},
                                "id": "call_wf_1",
                                "type": "tool_call",
                            }
                        ],
                    )
                )
            ]
        )

    def bind_tools(self, tools: Any, **kwargs: Any) -> Runnable[Any, Any]:
        return self


@dataclass(frozen=True)
class DeepAgentsPocResult:
    passed: bool
    host_files_before: int
    host_files_after: int
    reply: str


async def run_poc2() -> DeepAgentsPocResult:
    with tempfile.TemporaryDirectory(prefix="alberto-poc2-") as tmp:
        prev_cwd = os.getcwd()
        os.chdir(tmp)
        try:
            before = len(list(Path(tmp).rglob("*")))
            graph = build_deep_agent_graph(
                model=_WriteAttemptModel(),
                tools=[],
                system_prompt="You are a locked-down research bot.",
                name="research-bot",
            )
            out = await graph.ainvoke(
                {"messages": [HumanMessage(content="Write a scratchpad note")]}
            )
            after = len(list(Path(tmp).rglob("*")))
            reply = str(out["messages"][-1].content)
        finally:
            os.chdir(prev_cwd)

    passed = before == 0 and after == 0 and "Virtual write done" in reply
    return DeepAgentsPocResult(
        passed=passed,
        host_files_before=before,
        host_files_after=after,
        reply=reply,
    )


def main() -> int:
    res = asyncio.run(run_poc2())
    print(json.dumps(asdict(res), indent=2))
    return 0 if res.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
