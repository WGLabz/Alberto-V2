"""Fault & security tests for P0-13: Process Launcher, PortPool, hot-reload & crash backoff."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx
import psutil
import pytest

from alberto.core import Settings, migrate_control_databases, open_sqlite
from alberto.launcher import PortPool, WorkerLauncher, compute_backoff_sec
from alberto.models.domain.mcp import MCPServerConfig
from alberto.provisioning import ProvisioningService

ROOT_DIR = Path(__file__).resolve().parents[3]
TASKS_MCP_SERVER = ROOT_DIR / "backend" / "mcps" / "tasks-mcp" / "server.py"


def test_port_pool_and_exponential_backoff() -> None:
    pool = PortPool(host="127.0.0.1", min_port=18100, max_port=18101)
    p1 = pool.acquire()
    p2 = pool.acquire()
    assert p1 != p2
    with pytest.raises(RuntimeError, match="No free loopback ports"):
        pool.acquire()
    pool.release(p1)
    assert pool.acquire() == p1

    assert [compute_backoff_sec(i) for i in range(1, 7)] == [1.0, 2.0, 4.0, 8.0, 16.0, 16.0]


async def test_launcher_spawn_token_isolation_hot_reload_and_crash_recovery(
    tmp_path: Path,
) -> None:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        worker_port_min=18200,
        worker_port_max=18220,
    )
    await migrate_control_databases(cfg)
    prov = ProvisioningService.from_settings(cfg)

    res_a = await prov.provision_mcp_integration(
        provider_id="custom_mcp",
        display_label="Tasks Alpha",
        server_cfg=MCPServerConfig(
            server_id="tasks-a",
            transport="stdio",
            command=sys.executable,
            args=[str(TASKS_MCP_SERVER), "--db", str(tmp_path / "a.db")],
        ),
        agent_id="tasks-alpha",
    )
    await prov.activate_agent(res_a.agent_id)

    res_b = await prov.provision_mcp_integration(
        provider_id="custom_mcp",
        display_label="Tasks Beta",
        server_cfg=MCPServerConfig(
            server_id="tasks-b",
            transport="stdio",
            command=sys.executable,
            args=[str(TASKS_MCP_SERVER), "--db", str(tmp_path / "b.db")],
        ),
        agent_id="tasks-beta",
    )
    await prov.activate_agent(res_b.agent_id)

    launcher = WorkerLauncher(cfg)
    try:
        wa = await launcher.start_worker("tasks-alpha", ready_timeout_sec=25.0)
        wb = await launcher.start_worker("tasks-beta", ready_timeout_sec=25.0)
        assert wa.port != wb.port
        assert wa.bearer_token != wb.bearer_token
        assert wa.status == "online"
        assert wb.status == "online"

        # Sibling token isolation: tasks-alpha token gets 401 on tasks-beta port
        async with httpx.AsyncClient(timeout=5.0) as cli:
            unauth = await cli.get(
                f"{wb.base_url}/internal/sessions",
                headers={"Authorization": f"Bearer {wa.bearer_token}"},
            )
            assert unauth.status_code == 401

            ok = await cli.get(
                f"{wb.base_url}/internal/sessions",
                headers={"Authorization": f"Bearer {wb.bearer_token}"},
            )
            assert ok.status_code == 200

        # Single-agent hot-reload restarts ONLY tasks-alpha; tasks-beta PID & token stay untouched
        old_a_instance = wa.worker_instance_id
        old_a_token = wa.bearer_token
        old_b_pid = wb.proc.pid
        wa_reloaded = await launcher.hot_reload_worker("tasks-alpha", ready_timeout_sec=25.0)
        assert wa_reloaded.worker_instance_id != old_a_instance
        assert wa_reloaded.bearer_token != old_a_token
        assert wb.proc.pid == old_b_pid
        assert wb.proc.poll() is None

        # Simulate unexpected crash of tasks-alpha -> supervise_once restarts with restart_count=1
        proc_tree = psutil.Process(wa_reloaded.proc.pid)
        for child in proc_tree.children(recursive=True):
            child.kill()
        proc_tree.kill()
        await asyncio.sleep(0.3)

        actions = await launcher.supervise_once(sleep_backoff=False)
        assert actions.get("tasks-alpha") == "restarted_after_1.0s"

        # Verify runtime_state.db reflects online status and restart_count=1
        async with open_sqlite(cfg.control_db_path("runtime_state")) as conn:
            async with conn.execute(
                "SELECT status, restart_count FROM worker_instances WHERE agent_id = 'tasks-alpha'"
            ) as cur:
                row = await cur.fetchone()
                assert row is not None
                assert row["status"] == "online"
                assert int(row["restart_count"]) == 1
    finally:
        await launcher.stop_all()
