"""Detailed per-run telemetry recorder (harvest_run_steps + SecretScrubber + live WS progress)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.stores import harvest as store


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class RunRecorder:
    """Records every stage/step of a Harvest run with scrubbed args & truncated samples."""

    def __init__(
        self,
        automation_db: Path,
        *,
        run_id: str,
        sample_max_bytes: int = 4096,
        village_bus: Any | None = None,
    ) -> None:
        self._db = automation_db
        self._run_id = run_id
        self._max_bytes = max(256, int(sample_max_bytes))
        self._village_bus = village_bus
        self._scrubber = SecretScrubber()
        self._seq = 0

    def _scrub_and_cap(self, obj: Any) -> str | None:
        if obj is None:
            return None
        raw = obj if isinstance(obj, str) else json.dumps(obj, sort_keys=True, ensure_ascii=False)
        scrubbed = self._scrubber.scrub(raw).scrubbed_text
        encoded = scrubbed.encode("utf-8")
        if len(encoded) > self._max_bytes:
            scrubbed = (
                encoded[: self._max_bytes - 20].decode("utf-8", errors="ignore") + "...[truncated]"
            )
        return scrubbed

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    async def record(
        self,
        *,
        stage: str,
        status: str = "ok",
        parent_seq: int | None = None,
        recipe_id: str | None = None,
        agent_id: str | None = None,
        tool_name: str | None = None,
        args: Any | None = None,
        duration_ms: int | None = None,
        counts: dict[str, Any] | None = None,
        sample: Any | None = None,
        error: str | None = None,
    ) -> int:
        seq = self.next_seq()
        await self._write_step(
            seq=seq,
            stage=stage,
            status=status,
            parent_seq=parent_seq,
            recipe_id=recipe_id,
            agent_id=agent_id,
            tool_name=tool_name,
            args=args,
            duration_ms=duration_ms,
            counts=counts,
            sample=sample,
            error=error,
        )
        return seq

    async def _write_step(
        self,
        *,
        seq: int,
        stage: str,
        status: str,
        parent_seq: int | None,
        recipe_id: str | None,
        agent_id: str | None,
        tool_name: str | None,
        args: Any | None,
        duration_ms: int | None,
        counts: dict[str, Any] | None,
        sample: Any | None,
        error: str | None,
    ) -> None:
        args_json = self._scrub_and_cap(args)
        sample_json = self._scrub_and_cap(sample)
        counts_json = json.dumps(counts, sort_keys=True) if counts is not None else None
        clean_err = self._scrubber.scrub(error).scrubbed_text if error else None
        await store.insert_run_step(
            self._db,
            run_id=self._run_id,
            seq=seq,
            parent_seq=parent_seq,
            stage=stage,
            recipe_id=recipe_id,
            agent_id=agent_id,
            tool_name=tool_name,
            args_json=args_json,
            status=status,
            started_at=_now_iso(),
            duration_ms=duration_ms,
            counts_json=counts_json,
            sample_json=sample_json,
            error=clean_err,
        )
        if self._village_bus is not None:
            self._village_bus.publish(
                "harvest.run_progress",
                {
                    "run_id": self._run_id,
                    "seq": seq,
                    "stage": stage,
                    "status": status,
                    "recipe_id": recipe_id,
                    "agent_id": agent_id,
                    "tool_name": tool_name,
                    "counts": counts,
                },
            )
