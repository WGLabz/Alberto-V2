"""Phase 0 P0-03 (POC-3): Remote Mac mini oMLX contract verification."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

ROOT_DIR = Path(__file__).resolve().parents[3]
POC3_PATH = ROOT_DIR / "scripts" / "pocs" / "poc3_omlx_contract.py"


def _load_poc3():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("poc3_omlx_contract", POC3_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


async def test_poc3_remote_omlx_contract() -> None:
    poc3 = _load_poc3()
    try:
        result = await poc3.run_poc3()
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        pytest.skip(f"Remote Mac mini oMLX unreachable: {exc}")

    assert result.passed, f"POC-3 failed: {result}"
    assert result.stream_input_tokens > 0
    assert result.stream_output_tokens > 0
    assert result.structured_plan["action"] == "delegate"
    assert "tasks-bot" in result.structured_plan["target_agents"]
    assert result.mcp_tool_called == "get_open_task_count"
    assert "7" in result.mcp_final_answer
