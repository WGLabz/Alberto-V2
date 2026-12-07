"""Zero-permission Deno subprocess runner for deterministic JS helpers (P4-01)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
from dataclasses import dataclass
from typing import Any

from alberto.core.logging import get_logger
from alberto.models.api.v1 import HelperRunResult

logger = get_logger(__name__)

DEFAULT_TIMEOUT_SEC = 2.0
MAX_TIMEOUT_SEC = 5.0
DEFAULT_MEMORY_MB = 64
MAX_OUTPUT_BYTES = 256 * 1024
RESULT_SENTINEL = "__ALBERTO_HELPER_RESULT__:"

# Minimal OS env keys so deno can boot without leaking any ALBERTO_* or user secrets
_MINIMAL_ENV_KEYS = ("PATH", "SYSTEMROOT", "TEMP", "TMP")
_EXPORT_DEFAULT_RE = re.compile(r"^\s*export\s+default\s+", re.MULTILINE)


class DenoNotInstalledError(RuntimeError):
    """Raised when the deno binary is not available on PATH."""


@dataclass(frozen=True)
class SandboxLimits:
    timeout_sec: float = DEFAULT_TIMEOUT_SEC
    memory_mb: int = DEFAULT_MEMORY_MB
    max_output_bytes: int = MAX_OUTPUT_BYTES


def resolve_deno_binary(explicit_path: str | None = None) -> str | None:
    """Locate the Deno executable on PATH or standard user install path."""
    if explicit_path:
        return explicit_path
    found = shutil.which("deno")
    if found:
        return found
    home = os.path.expanduser("~")
    for candidate in (
        os.path.join(home, ".deno", "bin", "deno.exe"),
        os.path.join(home, ".deno", "bin", "deno"),
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def build_deno_command(deno_bin: str, *, memory_mb: int = DEFAULT_MEMORY_MB) -> list[str]:
    """Build strict zero-permission Deno CLI args (no --allow-* flags, no remote, 64MB heap)."""
    return [
        deno_bin,
        "run",
        "--no-prompt",
        "--no-remote",
        "--no-npm",
        f"--v8-flags=--max-old-space-size={int(memory_mb)}",
        "-",
    ]


def build_sandbox_env() -> dict[str, str]:
    """Return scrubbed minimal subprocess environment with zero secrets."""
    env: dict[str, str] = {"NO_COLOR": "1"}
    for key in _MINIMAL_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    return env


def build_harness_script(code_source: str, payload: dict[str, Any]) -> str:
    """Wrap user JS helper source in a strict deterministic execution harness."""
    normalized = _EXPORT_DEFAULT_RE.sub("", code_source)
    input_literal = json.dumps(payload, ensure_ascii=False)
    sentinel_literal = json.dumps(RESULT_SENTINEL)
    return (
        '"use strict";\n'
        f"const __alberto_input = {input_literal};\n"
        f"{normalized}\n"
        "(async () => {\n"
        "  if (typeof run !== 'function') {\n"
        "    throw new Error('Helper must define function run(input)');\n"
        "  }\n"
        "  const __out = await run(__alberto_input);\n"
        f"  console.log({sentinel_literal} + JSON.stringify(__out === undefined ? null : __out));\n"
        "})().catch((err) => {\n"
        "  const msg = err && err.message ? err.message : String(err);\n"
        "  console.error(msg);\n"
        "  Deno.exit(1);\n"
        "});\n"
    )


def _extract_result(stdout_text: str) -> Any:
    for line in reversed(stdout_text.splitlines()):
        if line.startswith(RESULT_SENTINEL):
            raw = line[len(RESULT_SENTINEL) :]
            return json.loads(raw)
    raise ValueError("Helper produced no structured result.")


class JSHelperRunner:
    """Executes deterministic JS helpers inside an isolated zero-permission Deno subprocess."""

    def __init__(
        self,
        *,
        deno_bin: str | None = None,
        limits: SandboxLimits | None = None,
    ) -> None:
        self._explicit_deno_bin = deno_bin
        self._limits = limits or SandboxLimits()

    @property
    def deno_binary(self) -> str | None:
        return resolve_deno_binary(self._explicit_deno_bin)

    @property
    def is_available(self) -> bool:
        return self.deno_binary is not None

    async def execute(
        self,
        *,
        helper_id: str,
        code_source: str,
        payload: dict[str, Any] | None = None,
        timeout_sec: float | None = None,
    ) -> HelperRunResult:
        """Run code_source(payload) in zero-permission Deno with hard timeout & 64 MB cap."""
        started = time.perf_counter()
        deno_bin = self.deno_binary
        if not deno_bin:
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return HelperRunResult(
                ok=False,
                helper_id=helper_id,
                duration_ms=elapsed,
                error=(
                    "Deno runtime is not installed on host PATH. "
                    "Install Deno to execute JS helpers."
                ),
            )

        effective_timeout = min(
            MAX_TIMEOUT_SEC,
            max(0.1, float(timeout_sec if timeout_sec is not None else self._limits.timeout_sec)),
        )
        cmd = build_deno_command(deno_bin, memory_mb=self._limits.memory_mb)
        harness = build_harness_script(code_source, payload or {})
        env = build_sandbox_env()

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(harness.encode("utf-8")),
                timeout=effective_timeout,
            )
        except TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            logger.warning("js_helper_timeout", helper_id=helper_id, timeout_sec=effective_timeout)
            return HelperRunResult(
                ok=False,
                helper_id=helper_id,
                duration_ms=elapsed,
                error=f"Helper timed out after {effective_timeout:.1f}s.",
                timed_out=True,
            )

        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        if len(stdout_bytes) > self._limits.max_output_bytes:
            return HelperRunResult(
                ok=False,
                helper_id=helper_id,
                duration_ms=elapsed,
                error=f"Helper output exceeded {self._limits.max_output_bytes} bytes limit.",
            )

        stdout_text = stdout_bytes.decode("utf-8", errors="replace")
        stderr_text = stderr_bytes[:32768].decode("utf-8", errors="replace").strip()

        if proc.returncode != 0:
            err_msg = stderr_text or f"Deno exited with code {proc.returncode}"
            return HelperRunResult(
                ok=False,
                helper_id=helper_id,
                duration_ms=elapsed,
                error=err_msg,
            )

        try:
            output = _extract_result(stdout_text)
        except (ValueError, json.JSONDecodeError) as exc:
            return HelperRunResult(
                ok=False,
                helper_id=helper_id,
                duration_ms=elapsed,
                error=f"Invalid helper output: {exc}",
            )

        return HelperRunResult(
            ok=True,
            helper_id=helper_id,
            output=output,
            duration_ms=elapsed,
        )
