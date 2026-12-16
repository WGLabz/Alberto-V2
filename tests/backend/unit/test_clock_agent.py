"""Unit & internal API tests for OOB clock-agent, clock-mcp, and dedicated clock.db."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.bots.clock import CLOCK_AGENT_ID, seed_builtin_clock_agent
from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.app import create_hub_app, seed_default_control_records
from alberto.launcher.supervisor import _builtin_clock_mcp_config


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


def _load_clock_mcp_module() -> Any:
    mcp_path = Path(__file__).resolve().parents[3] / "backend" / "mcps" / "clock-mcp" / "server.py"
    spec = importlib.util.spec_from_file_location("clock_mcp_server", mcp_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.asyncio
async def test_clock_agent_seeded_discovered_and_mcp_attached(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await seed_default_control_records(cfg)
    agent_id = await seed_builtin_clock_agent(cfg)
    assert agent_id == CLOCK_AGENT_ID

    files = read_bot_prompt_files(CLOCK_AGENT_ID, settings=cfg)
    assert "Clock Bot" in files["prompt_md"]
    assert "set_alarm" in files["skills_md"]
    assert "set_timer" in files["skills_md"]
    assert len(files["soul_md"]) > 10

    app = create_hub_app(settings=cfg)
    candidates = await app.state.hub.discover_agents(include_unavailable=True)
    assert CLOCK_AGENT_ID in {c.agent_id for c in candidates}

    cfg_mcp = _builtin_clock_mcp_config()
    assert cfg_mcp is not None
    assert cfg_mcp.server_id == "clock-mcp"
    assert cfg_mcp.transport == "stdio"


@pytest.mark.asyncio
async def test_internal_clock_acl_crud_and_child_isolation(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(settings=cfg)
    async with app.router.lifespan_context(app):
        hub = app.state.hub
        rem_reg = hub.register_worker(
            agent_id=CLOCK_AGENT_ID,
            role="specialist",
            base_url="http://127.0.0.1:8195",
            worker_bearer_token="tok-rem-w",
            hub_token="tok-rem-h",
        )
        browser_reg = hub.register_worker(
            agent_id="browser-agent",
            role="specialist",
            base_url="http://127.0.0.1:8196",
            worker_bearer_token="tok-br-w",
            hub_token="tok-br-h",
        )

        child = await app.state.auth.create_user(
            username="kid1",
            password="kid-password-123",
            display_name="Kid One",
            role="child",
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Non-reminder bot is forbidden
            denied = await client.get(
                "/internal/clock",
                headers={"Authorization": f"Bearer {browser_reg.hub_token}"},
            )
            assert denied.status_code == 403

            rem_headers = {"Authorization": f"Bearer {rem_reg.hub_token}"}

            # Create an owner timer via delay_seconds — stored in clock.db, NOT automation.db
            created = await client.post(
                "/internal/clock",
                headers=rem_headers,
                json={
                    "kind": "timer",
                    "title": "Tea Timer",
                    "spoken_message": "Tea is ready",
                    "schedule_kind": "once",
                    "delay_seconds": 300,
                },
            )
            assert created.status_code == 201
            item = created.json()
            assert item["id"].startswith("clk_")
            assert item["kind"] == "timer"
            assert item["next_run_at"] is not None

            # Verify automation.db scheduled_jobs stayed 100% clean (zero clock pollution)
            wf_jobs = await app.state.scheduler.list_jobs(limit=100)
            assert wf_jobs == []

            # Switch active speaker to child — child cannot see or delete owner's timer
            hub.set_active_speaker("sess_kid", child)
            kid_list = await client.get("/internal/clock", headers=rem_headers)
            assert kid_list.status_code == 200
            assert all(j["id"] != item["id"] for j in kid_list.json()["items"])

            kid_del_owner = await client.delete(
                f"/internal/clock/{item['id']}", headers=rem_headers
            )
            assert kid_del_owner.status_code == 403

            # Child creates their own alarm — automatically forced owner_only
            kid_created = await client.post(
                "/internal/clock",
                headers=rem_headers,
                json={
                    "kind": "alarm",
                    "title": "School Bus",
                    "spoken_message": "Time for the school bus",
                    "schedule_kind": "cron",
                    "cron_expr": "30 7 * * 1-5",
                },
            )
            assert kid_created.status_code == 201
            assert kid_created.json()["visibility"] == "owner_only"
            assert kid_created.json()["owner_user_id"] == child.id

            # Switch back to owner: snooze & verify BOTH run_at and next_run_at advance
            hub.clear_active_speaker("sess_kid")
            old_next = item["next_run_at"]
            snoozed = await client.patch(
                f"/internal/clock/{item['id']}",
                headers=rem_headers,
                json={"delay_seconds": 900, "status": "active"},
            )
            assert snoozed.status_code == 200
            snoozed_data = snoozed.json()
            assert snoozed_data["status"] == "active"
            assert snoozed_data["next_run_at"] == snoozed_data["run_at"]
            assert snoozed_data["next_run_at"] > old_next

            # Verify non-UTC offset run_at normalizes to canonical UTC ISO for SQLite ordering
            tz_rem = await client.post(
                "/internal/clock",
                headers=rem_headers,
                json={
                    "kind": "reminder",
                    "title": "IST Reminder",
                    "spoken_message": "Morning call",
                    "schedule_kind": "once",
                    "run_at": "2027-01-10T10:30:00+05:30",
                },
            )
            assert tz_rem.status_code == 201
            assert tz_rem.json()["next_run_at"].startswith("2027-01-10T05:00:00")

            deleted = await client.delete(
                f"/internal/clock/{item['id']}",
                headers=rem_headers,
            )
            assert deleted.status_code == 200
            assert deleted.json()["deleted"] is True


@pytest.mark.asyncio
async def test_v1_clock_create_and_zero_llm_fire(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(settings=cfg)
    async with app.router.lifespan_context(app):
        llm_called = False

        async def _fail_if_llm_called(*args: Any, **kwargs: Any) -> Any:
            nonlocal llm_called
            llm_called = True
            raise AssertionError("LLM must not be called for deterministic clock fire")

        if hasattr(app.state, "briefing_minion"):
            monkeypatch.setattr(
                app.state.briefing_minion,
                "_invoke_llm",
                _fail_if_llm_called,
                raising=False,
            )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            login = await client.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "secret-pass-123"},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            resp = await client.post(
                "/api/v1/clock",
                headers=headers,
                json={
                    "kind": "alarm",
                    "title": "Gym Alarm",
                    "spoken_message": "Time for gym!",
                    "schedule_kind": "once",
                    "delay_seconds": 120,
                },
            )
            assert resp.status_code == 201
            item = resp.json()
            assert item["kind"] == "alarm"
            assert item["run_at"] is not None

            before_seq = app.state.notification_engine.latest_seq
            await app.state.dispatch_clock_item(item)
            for _ in range(20):
                if app.state.notification_engine.latest_seq > before_seq:
                    break
                await asyncio.sleep(0.05)

            assert llm_called is False
            assert app.state.notification_engine.latest_seq > before_seq

            att = await client.get("/api/v1/attention?status=unread", headers=headers)
            assert att.status_code == 200
            titles = [row["title"] for row in att.json()["items"]]
            assert any("Gym Alarm" in t for t in titles)

            # Re-enabling a completed one-time alarm reschedules next_run_at to a future time
            await client.patch(
                f"/api/v1/clock/{item['id']}",
                headers=headers,
                json={"status": "completed"},
            )
            re_on = await client.patch(
                f"/api/v1/clock/{item['id']}",
                headers=headers,
                json={"status": "active"},
            )
            assert re_on.status_code == 200
            assert re_on.json()["status"] == "active"
            assert re_on.json()["next_run_at"] is not None


@pytest.mark.asyncio
async def test_clock_mcp_exposes_six_tools() -> None:
    mod = _load_clock_mcp_module()
    server = mod.build_clock_mcp_server(hub_url="http://127.0.0.1:8000", hub_token="tok-test")
    tools = await server.list_tools()
    tool_names = {t.name for t in tools}
    assert tool_names == {
        "set_alarm",
        "set_timer",
        "create_reminder",
        "list_reminders",
        "snooze_reminder",
        "cancel_reminder",
    }
