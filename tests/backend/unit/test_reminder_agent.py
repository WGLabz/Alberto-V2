"""Unit & internal API tests for OOB reminder-agent, scheduler-mcp, and deterministic firing."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from alberto.agents.bots.reminder import REMINDER_AGENT_ID, seed_builtin_reminder_agent
from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.hub.app import create_hub_app, seed_default_control_records
from alberto.launcher.supervisor import _builtin_scheduler_mcp_config


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
    )


def _load_scheduler_mcp_module() -> Any:
    mcp_path = (
        Path(__file__).resolve().parents[3] / "backend" / "mcps" / "scheduler-mcp" / "server.py"
    )
    spec = importlib.util.spec_from_file_location("scheduler_mcp_server", mcp_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.asyncio
async def test_reminder_agent_seeded_discovered_and_mcp_attached(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    await migrate_control_databases(cfg)
    await seed_default_control_records(cfg)
    agent_id = await seed_builtin_reminder_agent(cfg)
    assert agent_id == REMINDER_AGENT_ID

    files = read_bot_prompt_files(REMINDER_AGENT_ID, settings=cfg)
    assert "Reminder" in files["prompt_md"]
    assert "set_timer" in files["skills_md"]
    assert len(files["soul_md"]) > 10

    app = create_hub_app(settings=cfg)
    candidates = await app.state.hub.discover_agents(include_unavailable=True)
    assert REMINDER_AGENT_ID in {c.agent_id for c in candidates}

    cfg_mcp = _builtin_scheduler_mcp_config()
    assert cfg_mcp.server_id == "scheduler-mcp"
    assert cfg_mcp.transport == "stdio"


@pytest.mark.asyncio
async def test_internal_schedules_acl_crud_and_child_isolation(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(settings=cfg)
    async with app.router.lifespan_context(app):
        hub = app.state.hub
        rem_reg = hub.register_worker(
            agent_id=REMINDER_AGENT_ID,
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

        # Create a child user in auth.db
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
                "/internal/schedules",
                headers={"Authorization": f"Bearer {browser_reg.hub_token}"},
            )
            assert denied.status_code == 403

            rem_headers = {"Authorization": f"Bearer {rem_reg.hub_token}"}

            # Create an owner timer via delay_seconds
            created = await client.post(
                "/internal/schedules",
                headers=rem_headers,
                json={
                    "title": "Tea Timer",
                    "schedule_kind": "once",
                    "delay_seconds": 300,
                    "prompt_or_message": "Tea is ready",
                },
            )
            assert created.status_code == 201
            job = created.json()
            assert job["title"] == "Tea Timer"
            assert job["run_at"] is not None

            # Switch active speaker to child — child cannot see or delete owner's timer
            hub.set_active_speaker("sess_kid", child)
            kid_list = await client.get("/internal/schedules", headers=rem_headers)
            assert kid_list.status_code == 200
            assert all(j["id"] != job["id"] for j in kid_list.json()["items"])

            kid_del_owner = await client.delete(
                f"/internal/schedules/{job['id']}", headers=rem_headers
            )
            assert kid_del_owner.status_code == 403

            # Child creates their own reminder — automatically forced private
            kid_created = await client.post(
                "/internal/schedules",
                headers=rem_headers,
                json={
                    "title": "Soccer Practice",
                    "schedule_kind": "once",
                    "delay_seconds": 600,
                    "prompt_or_message": "Pack cleats",
                },
            )
            assert kid_created.status_code == 201
            assert kid_created.json()["visibility"] == "owner_only"
            assert kid_created.json()["owner_user_id"] == child.id

            # Switch back to owner: snooze & verify BOTH run_at and next_run_at advance
            hub.clear_active_speaker("sess_kid")
            old_next = job["next_run_at"]
            snoozed = await client.patch(
                f"/internal/schedules/{job['id']}",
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
                "/internal/schedules",
                headers=rem_headers,
                json={
                    "title": "IST Reminder",
                    "schedule_kind": "once",
                    "run_at": "2027-01-10T10:30:00+05:30",
                    "prompt_or_message": "Morning call",
                },
            )
            assert tz_rem.status_code == 201
            assert tz_rem.json()["next_run_at"].startswith("2027-01-10T05:00:00")

            deleted = await client.delete(
                f"/internal/schedules/{job['id']}",
                headers=rem_headers,
            )
            assert deleted.status_code == 200
            assert deleted.json()["deleted"] is True


@pytest.mark.asyncio
async def test_v1_schedules_delay_seconds_and_zero_llm_fire(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _make_settings(tmp_path)
    app = create_hub_app(settings=cfg)
    async with app.router.lifespan_context(app):
        # Ensure BriefingMinion never calls an LLM on deterministic timer fire
        llm_called = False

        async def _fail_if_llm_called(*args: Any, **kwargs: Any) -> Any:
            nonlocal llm_called
            llm_called = True
            raise AssertionError("LLM must not be called for deterministic timer/reminder fire")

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
                "/api/v1/schedules",
                headers=headers,
                json={
                    "title": "Pasta Timer",
                    "schedule_kind": "once",
                    "delay_seconds": 120,
                    "action_mode": "deterministic_notify",
                    "prompt_or_message": "Drain the pasta!",
                },
            )
            assert resp.status_code in (200, 201)
            job = resp.json()
            assert job["run_at"] is not None

            # Fire the scheduled job directly through the Hub's scheduler callback
            before_seq = app.state.notification_engine.latest_seq
            await app.state.dispatch_scheduled_job(job)
            await asyncio.sleep(0.1)

            assert llm_called is False
            assert app.state.notification_engine.latest_seq > before_seq

            # Verify Attention Hub item was created
            att = await client.get("/api/v1/attention?status=unread", headers=headers)
            assert att.status_code == 200
            titles = [item["title"] for item in att.json()["items"]]
            assert any("Pasta Timer" in t for t in titles)


@pytest.mark.asyncio
async def test_scheduler_mcp_exposes_five_tools() -> None:
    mod = _load_scheduler_mcp_module()
    server = mod.build_scheduler_mcp_server(hub_url="http://127.0.0.1:8000", hub_token="tok-test")
    tools = await server.list_tools()
    tool_names = {t.name for t in tools}
    assert tool_names == {
        "set_timer",
        "create_reminder",
        "list_reminders",
        "snooze_reminder",
        "cancel_reminder",
    }
