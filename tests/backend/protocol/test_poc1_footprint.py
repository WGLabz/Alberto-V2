"""Phase 0 P0-02 (POC-1): Automated bot-worker footprint verification."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
POC1_PATH = ROOT_DIR / "scripts" / "pocs" / "poc1_worker_footprint.py"


def _load_poc1():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("poc1_worker_footprint", POC1_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


async def test_poc1_worker_footprint() -> None:
    poc1 = _load_poc1()
    passed, metrics = await poc1.run_benchmark()
    assert len(metrics) == 4
    assert passed, f"POC-1 footprint failed: {metrics}"
    for m in metrics:
        assert m.cold_start_sec <= poc1.COLD_START_LIMIT_SEC
        assert m.idle_rss_mb <= poc1.IDLE_RSS_LIMIT_MB
