"""Phase 0 P0-04 (POC-4): A2A CancelTask & SIGKILL checkpoint recovery test."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
POC4_PATH = ROOT_DIR / "scripts" / "pocs" / "poc4_a2a_cancel_recovery.py"


def _load_poc4():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("poc4_a2a_cancel_recovery", POC4_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


async def test_poc4_a2a_cancel_and_sigkill_recovery() -> None:
    poc4 = _load_poc4()
    result = await poc4.run_poc4()
    assert result.passed, f"POC-4 failed: {result}"
    assert result.a2a_cancel_state == "TASK_STATE_CANCELED"
    assert result.recovered_on_boot == 1
    assert result.midflight_status_after_restart == "interrupted_by_restart"
    assert result.interrupt_resumed_output == "deleted:t_42"
    assert result.tool_exec_count == 1
