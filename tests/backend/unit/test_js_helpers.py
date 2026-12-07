"""Unit & API tests for P4-01 Sandboxed Deno JS Helpers, helpers-mcp, and /api/v1/helpers."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.helpers import (
    JSHelperRunner,
    SandboxLimits,
    seed_builtin_helpers,
)
from alberto.agents.helpers.runner import (
    RESULT_SENTINEL,
    build_deno_command,
    build_harness_script,
    build_sandbox_env,
)
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.app import create_hub_app
from alberto.models.api.v1 import HelperRunResult
from alberto.stores.registry import (
    delete_helper,
    get_helper,
    list_agents,
    list_helpers,
    list_specialist_agents,
    upsert_helper,
)


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


def test_deno_command_has_zero_permissions_and_64mb_cap() -> None:
    cmd = build_deno_command("/usr/local/bin/deno", memory_mb=64)
    assert cmd[0] == "/usr/local/bin/deno"
    assert cmd[1] == "run"
    assert "--no-prompt" in cmd
    assert "--no-remote" in cmd
    assert "--no-npm" in cmd
    assert "--v8-flags=--max-old-space-size=64" in cmd
    assert cmd[-1] == "-"
    # Strict zero-permission invariant: no --allow-* flags ever passed
    assert not any(arg.startswith("--allow") for arg in cmd)


def test_sandbox_env_scrubs_alberto_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALBERTO_AUTH_PASSWORD", "super-secret")
    monkeypatch.setenv("ALBERTO_DEFAULT_LLM_API_KEY", "sk-secret")
    env = build_sandbox_env()
    assert env["NO_COLOR"] == "1"
    assert "ALBERTO_AUTH_PASSWORD" not in env
    assert "ALBERTO_DEFAULT_LLM_API_KEY" not in env


def test_harness_strips_export_default_and_embeds_input() -> None:
    script = build_harness_script(
        "export default function run(input) { return input.x + 1; }",
        {"x": 41},
    )
    assert "export default" not in script
    assert '{"x": 41}' in script
    assert RESULT_SENTINEL in script


class _FakeProcess:
    def __init__(
        self,
        *,
        stdout: bytes = b"",
        stderr: bytes = b"",
        returncode: int = 0,
        delay_sec: float = 0.0,
    ) -> None:
        self._stdout = stdout
        self._stderr = stderr
        self.returncode = returncode
        self._delay_sec = delay_sec
        self.killed = False

    async def communicate(self, _stdin: bytes | None = None) -> tuple[bytes, bytes]:
        if self._delay_sec > 0:
            await asyncio.sleep(self._delay_sec)
        return self._stdout, self._stderr

    def kill(self) -> None:
        self.killed = True

    async def wait(self) -> int:
        return -9 if self.killed else self.returncode


@pytest.mark.asyncio
async def test_runner_executes_and_handles_timeout_and_output_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Success with stray console.log before sentinel
    ok_proc = _FakeProcess(
        stdout=f"debug line\n{RESULT_SENTINEL}{json.dumps({'sum': 5})}\n".encode(),
        returncode=0,
    )

    async def _fake_exec_ok(*_args: Any, **_kwargs: Any) -> _FakeProcess:
        return ok_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec_ok)
    runner = JSHelperRunner(deno_bin="fake-deno")
    res = await runner.execute(
        helper_id="adder",
        code_source="function run(i) { return { sum: i.a + i.b }; }",
        payload={"a": 2, "b": 3},
    )
    assert res.ok is True
    assert res.output == {"sum": 5}
    assert res.timed_out is False

    # 2. Hard timeout kills process
    slow_proc = _FakeProcess(delay_sec=2.0)

    async def _fake_exec_slow(*_args: Any, **_kwargs: Any) -> _FakeProcess:
        return slow_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec_slow)
    res_to = await runner.execute(
        helper_id="spin",
        code_source="function run() { while(true){} }",
        timeout_sec=0.1,
    )
    assert res_to.ok is False
    assert res_to.timed_out is True
    assert slow_proc.killed is True

    # 3. Output cap exceeded
    huge_proc = _FakeProcess(stdout=b"x" * 2048, returncode=0)

    async def _fake_exec_huge(*_args: Any, **_kwargs: Any) -> _FakeProcess:
        return huge_proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec_huge)
    capped_runner = JSHelperRunner(
        deno_bin="fake-deno", limits=SandboxLimits(max_output_bytes=512)
    )
    res_cap = await capped_runner.execute(helper_id="big", code_source="function run(){}")
    assert res_cap.ok is False
    assert "exceeded" in (res_cap.error or "")


@pytest.mark.asyncio
async def test_registry_helper_crud_and_agent_isolation(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)

    seeded = await seed_builtin_helpers(cfg)
    assert set(seeded) == {"json_to_md_table", "unit_convert", "cron_describe"}

    helpers = await list_helpers(cfg)
    assert len(helpers) == 3
    assert all(h["builtin"] for h in helpers)

    # Helpers must NOT appear in LLM agent lists or specialist discovery
    assert await list_agents(cfg) == []
    assert await list_specialist_agents(cfg.control_db_path("registry")) == []

    # Builtin helper cannot be deleted
    with pytest.raises(PermissionError):
        await delete_helper("json_to_md_table", cfg)

    # Custom helper CRUD
    created = await upsert_helper(
        helper_id="slugify",
        name="Slugify",
        summary="Convert text to slug",
        code_source="function run(i) { return String(i.text || '').toLowerCase().replace(/\\s+/g, '-'); }",
        settings=cfg,
    )
    assert created["id"] == "slugify"
    assert created["builtin"] is False
    assert await get_helper("slugify", cfg) is not None
    assert await delete_helper("slugify", cfg) is True
    assert await get_helper("slugify", cfg) is None


class _StubRunner(JSHelperRunner):
    @property
    def is_available(self) -> bool:
        return True

    async def execute(
        self,
        *,
        helper_id: str,
        code_source: str,
        payload: dict[str, Any] | None = None,
        timeout_sec: float | None = None,
    ) -> HelperRunResult:
        return HelperRunResult(
            ok=True,
            helper_id=helper_id,
            output={"echo": payload or {}, "len": len(code_source)},
            duration_ms=4.2,
        )


@pytest.mark.asyncio
async def test_api_v1_helpers_crud_run_and_ws_event(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(cfg, helper_runner=_StubRunner())

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            login = await client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "secret-pass-123"},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            # List seeded OOB helpers
            res = await client.get("/api/v1/helpers", headers=headers)
            assert res.status_code == 200
            body = res.json()
            assert body["deno_available"] is True
            ids = {h["id"] for h in body["items"]}
            assert {"json_to_md_table", "unit_convert", "cron_describe"} <= ids

            # Create custom helper
            create_res = await client.post(
                "/api/v1/helpers",
                headers=headers,
                json={
                    "id": "double_num",
                    "name": "Double Number",
                    "summary": "Multiplies x by 2",
                    "code_source": "function run(i) { return { y: i.x * 2 }; }",
                },
            )
            assert create_res.status_code == 201
            assert create_res.json()["id"] == "double_num"

            # Run helper & verify helper.invoked published to VillageEventBus
            q = app.state.village_bus.subscribe()
            run_res = await client.post(
                "/api/v1/helpers/double_num/run",
                headers=headers,
                json={"input": {"x": 21}},
            )
            assert run_res.status_code == 200
            run_data = run_res.json()
            assert run_data["ok"] is True
            assert run_data["output"]["echo"] == {"x": 21}

            ev = q.get_nowait()
            assert ev["type"] == "helper.invoked"
            assert ev["data"]["helper_id"] == "double_num"
            assert ev["data"]["ok"] is True
            app.state.village_bus.unsubscribe(q)

            # Builtin delete blocked (403); custom delete succeeds (200)
            del_oob = await client.delete("/api/v1/helpers/json_to_md_table", headers=headers)
            assert del_oob.status_code == 403
            del_custom = await client.delete("/api/v1/helpers/double_num", headers=headers)
            assert del_custom.status_code == 200


@pytest.mark.asyncio
async def test_helpers_mcp_server_tools(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await seed_builtin_helpers(cfg)

    mcp_path = Path(__file__).resolve().parents[3] / "backend" / "mcps" / "helpers-mcp" / "server.py"
    spec = importlib.util.spec_from_file_location("helpers_mcp_server", mcp_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    server = mod.build_helpers_mcp_server(cfg.data_dir, runner=_StubRunner())
    tools = await server.list_tools()
    tool_names = sorted(t.name for t in tools)
    assert tool_names == ["list_helpers_tool", "run_helper"]

    # Invoke both MCP tools directly
    list_res = await server.call_tool("list_helpers_tool", {})
    list_blocks = list_res.content if hasattr(list_res, "content") else list_res[0]
    list_payload = json.loads(list_blocks[0].text)
    assert len(list_payload["helpers"]) == 3

    run_res = await server.call_tool(
        "run_helper", {"helper_id": "unit_convert", "input_json": '{"value": 100}'}
    )
    run_blocks = run_res.content if hasattr(run_res, "content") else run_res[0]
    run_payload = json.loads(run_blocks[0].text)
    assert run_payload["ok"] is True
    assert run_payload["output"]["echo"] == {"value": 100}
