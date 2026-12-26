"""Tests for Scouts schema, store CRUD, ScoutService (diff-only/3-strike/dry-run) & Soul venue."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from alberto.agents.scouts.service import ScoutService
from alberto.core.config import Settings
from alberto.core.db import migrate_control_databases
from alberto.events.scheduler import DeterministicScheduler
from alberto.hub.event_bus import AgentEventBus
from alberto.models.soul import KNOWN_VENUES
from alberto.stores.automation import (
    delete_scout,
    get_scout,
    insert_scout,
    list_scout_runs,
    list_scouts,
)
from alberto.stores.registry import register_agent


class _FakeHub:
    def __init__(
        self, reply: str = "Living Room: Nest Thermostat, Bedroom: AC", fail: bool = False
    ) -> None:
        self.reply = reply
        self.fail = fail
        self.calls: list[dict[str, Any]] = []

    async def resolve_agent_state(self, _agent_id: str) -> str:
        return "offline"

    async def ask_bot(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("integration bot unreachable")
        return {"reply": self.reply}


@pytest.mark.asyncio
async def test_scout_lifecycle_and_service(tmp_path: Path) -> None:
    assert "scout_town" in KNOWN_VENUES

    cfg = Settings(
        env="test",
        data_dir=tmp_path / "data",
        default_llm_endpoint_id="ep_test",
        default_llm_model="test-model",
    )
    await migrate_control_databases(cfg)
    auto_db = cfg.control_db_path("automation")

    scheduler = DeterministicScheduler(auto_db)
    job = await scheduler.create_job(
        title="Scout: Home Sentry",
        schedule_kind="cron",
        cron_expr="0 2 * * *",
        timezone="UTC",
        action_mode="dispatch_agent",
        target_agent_id="scout_home-sentry",
        prompt_or_message="List rooms and devices",
        created_by="owner",
    )
    await register_agent(
        agent_id="scout_home-sentry",
        name="Home Sentry",
        role="specialist",
        category="scout",
        avatar_style="scout",
        settings=cfg,
    )
    created = await insert_scout(
        auto_db,
        scout_id="scout_home-sentry",
        name="Home Sentry",
        schedule_job_id=str(job["id"]),
        target_integration_bot_id="smarthome-bot",
        fetch_prompt="List rooms and devices",
        diff_only=True,
    )
    assert created["id"] == "scout_home-sentry"
    assert len(await list_scouts(auto_db)) == 1

    hub = _FakeHub()
    bus = AgentEventBus()
    published: list[tuple[str, dict[str, Any]]] = []
    orig_pub = bus.publish

    def _spy_publish(topic: str, *, publisher_id: str, payload: dict[str, Any], **kw: Any) -> Any:
        published.append((topic, payload))
        return orig_pub(topic, publisher_id=publisher_id, payload=payload, **kw)

    bus.publish = _spy_publish  # type: ignore[method-assign]

    llm_calls = 0

    async def _fake_llm(_sys: str, _usr: str) -> str:
        nonlocal llm_calls
        llm_calls += 1
        return json.dumps(
            {
                "notify_butler": True,
                "butler_summary": "New Nest Thermostat found in Living Room.",
                "memory_candidate": "Living Room has a Nest Thermostat; Bedroom has an AC.",
                "summary": "Synced 2 smart home devices.",
            }
        )

    idle = asyncio.Event()
    idle.set()
    svc = ScoutService(cfg, hub=hub, event_bus=bus, chat_idle_event=idle, llm_invoker=_fake_llm)

    # 1. Dry-run should not record runs or publish events
    dry = await svc.run_scout("scout_home-sentry", dry_run=True)
    assert dry["status"] == "dry_run"
    assert dry["notify_butler"] is True
    assert "Nest Thermostat" in (dry["memory_candidate"] or "")
    assert len(await list_scout_runs(auto_db, "scout_home-sentry")) == 0
    assert len(published) == 0

    # 2. Live run publishes both agent.alert and scout.memory_candidate
    live = await svc.run_scout("scout_home-sentry", dry_run=False)
    assert live["status"] == "ok"
    assert llm_calls == 2
    topics = [t for t, _ in published]
    assert "agent.alert" in topics
    assert "scout.memory_candidate" in topics
    assert len(await list_scout_runs(auto_db, "scout_home-sentry")) == 1

    # 3. Second live run with identical payload skips LLM (diff_only=True)
    unchanged = await svc.run_scout("scout_home-sentry", dry_run=False)
    assert unchanged["status"] == "unchanged"
    assert llm_calls == 2  # LLM was NOT called again

    # 4. 3-strike failure alerting
    hub.fail = True
    published.clear()
    for expected_fails in (1, 2, 3):
        err = await svc.run_scout("scout_home-sentry", dry_run=False)
        assert err["status"] == "error"
        row = await get_scout(auto_db, "scout_home-sentry")
        assert row is not None and row["consecutive_failures"] == expected_fails
    alert_events = [p for t, p in published if t == "agent.alert"]
    assert len(alert_events) == 1
    assert "3 times in a row" in alert_events[0]["summary"]

    # 5. Cleanup
    deleted_job = await delete_scout(auto_db, "scout_home-sentry")
    assert deleted_job == str(job["id"])
    assert await get_scout(auto_db, "scout_home-sentry") is None


@pytest.mark.asyncio
async def test_scout_uses_master_caller_and_honors_bkl05_thinking_modes(tmp_path: Path) -> None:
    """Verify Scout passes caller_agent_id='master' (no star violation) & BKL-05 modes."""
    from alberto.worker.model_factory import is_thinking_enabled

    cfg = Settings(
        env="test",
        data_dir=tmp_path / "data",
        default_llm_endpoint_id="ep_test",
        default_llm_model="test-model",
    )
    await migrate_control_databases(cfg)
    auto_db = cfg.control_db_path("automation")
    scheduler = DeterministicScheduler(auto_db)
    await register_agent(
        agent_id="gmail-bot",
        name="Gmail Bot",
        role="specialist",
        category="email",
        settings=cfg,
    )

    observed_llm_thinking: list[bool] = []

    async def _llm(_sys: str, _usr: str) -> str:
        observed_llm_thinking.append(is_thinking_enabled())
        return json.dumps(
            {
                "publish_attention": True,
                "title": "Critical Email",
                "severity": "urgent",
                "summary": "Bill due today.",
                "details_md": "### Action Required\n- Pay bill today.",
                "memory_candidate": None,
            }
        )

    hub = _FakeHub(reply="Unread: LIC premium due")
    svc = ScoutService(cfg, hub=hub, llm_invoker=_llm)

    for mode, exp_bot, exp_analysis in [
        ("fast", False, False),
        ("butler", False, True),
        ("deep", True, True),
    ]:
        sid = f"scout_mail_{mode}"
        job = await scheduler.create_job(
            title=f"Scout: {mode}",
            schedule_kind="cron",
            cron_expr="0 8 * * *",
            timezone="UTC",
            action_mode="dispatch_agent",
            target_agent_id=sid,
            prompt_or_message="Check urgent emails",
            thinking_mode=mode,
        )
        await insert_scout(
            auto_db,
            scout_id=sid,
            name=f"Mail {mode}",
            schedule_job_id=str(job["id"]),
            target_integration_bot_id="gmail-bot",
            fetch_prompt="Check urgent emails",
            thinking_mode=mode,
        )
        hub.calls.clear()
        observed_llm_thinking.clear()
        res = await svc.run_scout(sid, dry_run=True)
        assert res["status"] == "dry_run"
        assert res["details_html"] and "<h4>Action Required</h4>" in res["details_html"]
        assert len(hub.calls) == 1
        assert hub.calls[0]["caller_agent_id"] == "master"
        assert hub.calls[0]["enable_thinking"] is exp_bot
        assert hub.calls[0]["timeout_sec"] == 600.0
        assert observed_llm_thinking == [exp_analysis]


@pytest.mark.asyncio
async def test_scout_auto_routing_multi_bot_and_briefing_minion_sanitizer(tmp_path: Path) -> None:
    """Verify Auto multi-bot, briefing-minion XSS sanitizer, Attention Hub & prompt analysis."""
    from alberto.agents.minions.briefing import BriefingMinionService, sanitize_briefing_html
    from alberto.core.vault import CredentialVault
    from alberto.stores.automation import count_unread_attention, list_attention_items

    # 1. Strict HTML sanitizer strips scripts, iframes, on* handlers, and javascript: URLs
    dirty = (
        '<section class="briefing-section">'
        "<h3>Morning</h3><script>alert(1)</script>"
        '<iframe src="https://evil.test"></iframe>'
        '<p onclick="steal()">Safe <strong>text</strong></p>'
        '<a href="javascript:alert(2)">bad</a>'
        '<a href="https://example.com">good</a>'
        "</section>"
    )
    clean = sanitize_briefing_html(dirty)
    assert "<script" not in clean and "alert(1)" not in clean
    assert "<iframe" not in clean
    assert "onclick" not in clean
    assert "javascript:" not in clean
    assert 'href="https://example.com"' in clean
    assert "<strong>text</strong>" in clean

    # 2. BriefingMinion format_and_publish persists to attention_items & relays push
    cfg = Settings(env="test", data_dir=tmp_path / "data")
    await migrate_control_databases(cfg)
    auto_db = cfg.control_db_path("automation")
    vault = CredentialVault.from_settings(cfg)
    pushed: list[dict[str, Any]] = []

    class _FakePush:
        enabled = True

        async def send(self, **kw: Any) -> dict[str, Any]:
            pushed.append(kw)
            return {"delivered": True}

    async def _fake_minion_llm(sys_p: str, usr_p: str) -> str:
        if "auditing a user's Scout configuration" in sys_p:
            return json.dumps(
                {
                    "status": "good",
                    "matched_bots": ["gmail-bot", "weather-bot"],
                    "missing_capabilities": [],
                    "warnings": [],
                    "suggested_fetch_prompt": "Fetch urgent emails and today's weather.",
                    "suggested_analysis_prompt": "Publish a concise morning briefing.",
                    "recommended_thinking_mode": "fast",
                }
            )
        return '<section class="briefing-section"><h3>Briefing</h3><p>All clear.</p></section>'

    minion = BriefingMinionService(
        settings=cfg, vault=vault, push_service=_FakePush(), llm_fn=_fake_minion_llm
    )
    pub = await minion.format_and_publish(
        source_type="scout",
        source_id="scout_morning",
        source_name="Morning Briefing",
        title="Morning Briefing",
        summary="2 meetings and sunny weather.",
        details_md="## Schedule\n- 10am Standup",
        severity="info",
    )
    assert pub["item"]["id"].startswith("att_")
    assert "<h3>Briefing</h3>" in pub["item"]["details_html"]
    assert await count_unread_attention(auto_db) == 1
    assert len(await list_attention_items(auto_db, status="unread")) == 1
    assert len(pushed) == 1 and pushed[0]["data"]["attention_id"] == pub["item"]["id"]

    # 3. Auto-routing selects multiple bots from prompt
    await register_agent(
        agent_id="gmail-bot",
        name="Gmail Bot",
        role="specialist",
        category="email",
        summary="Reads emails",
        settings=cfg,
    )
    await register_agent(
        agent_id="weather-bot",
        name="Weather Bot",
        role="specialist",
        category="weather",
        summary="Forecasts weather",
        settings=cfg,
    )
    analysis = await minion.analyze_scout_prompt(
        name="Morning",
        fetch_prompt="Check emails and weather",
        analysis_prompt="Brief me every morning",
        cron_expr="30 7 * * *",
        thinking_mode="fast",
        pinned_bot_ids=[],
        available_bots=[
            {
                "id": "gmail-bot",
                "name": "Gmail Bot",
                "category": "email",
                "summary": "Reads emails",
            },
            {
                "id": "weather-bot",
                "name": "Weather Bot",
                "category": "weather",
                "summary": "Forecasts weather",
            },
        ],
    )
    assert analysis["status"] == "good"
    assert set(analysis["matched_bots"]) == {"gmail-bot", "weather-bot"}

    scheduler = DeterministicScheduler(auto_db)
    job = await scheduler.create_job(
        title="Scout: Morning Auto",
        schedule_kind="cron",
        cron_expr="30 7 * * *",
        timezone="UTC",
        action_mode="dispatch_agent",
        target_agent_id="scout_morning-auto",
        prompt_or_message="Check emails and weather",
    )
    await insert_scout(
        auto_db,
        scout_id="scout_morning-auto",
        name="Morning Auto",
        schedule_job_id=str(job["id"]),
        target_integration_bot_id="",
        target_bot_ids_json="[]",
        fetch_prompt="Check emails and weather",
    )

    async def _auto_llm(sys_p: str, _usr: str) -> str:
        if "fast Scout router" in sys_p:
            return json.dumps(
                {
                    "targets": [
                        {"agent_id": "gmail-bot", "instruction": "Check urgent emails"},
                        {"agent_id": "weather-bot", "instruction": "Get today's forecast"},
                    ]
                }
            )
        return json.dumps(
            {
                "publish_attention": True,
                "title": "Morning Digest",
                "severity": "info",
                "summary": "Sunny 28C and 1 urgent email.",
                "details_md": "### Weather\nSunny 28C",
                "memory_candidate": None,
            }
        )

    hub = _FakeHub(reply="Mock data")
    svc = ScoutService(cfg, hub=hub, briefing_minion=minion, llm_invoker=_auto_llm)
    res = await svc.run_scout("scout_morning-auto", dry_run=True)
    assert res["status"] == "dry_run"
    assert set(res["queried_bots"]) == {"gmail-bot", "weather-bot"}
    assert "<h3>Briefing</h3>" in res["details_html"]


@pytest.mark.asyncio
async def test_scout_injects_owner_user_context(tmp_path: Path) -> None:
    from alberto.stores.auth import insert_user
    from alberto.stores.automation import update_scout

    cfg = Settings(
        env="test",
        data_dir=tmp_path / "data",
        default_llm_endpoint_id="ep_test",
        default_llm_model="test-model",
    )
    await migrate_control_databases(cfg)
    auth_db = cfg.control_db_path("auth")
    auto_db = cfg.control_db_path("automation")

    await insert_user(
        auth_db,
        user_id="usr_alice",
        username="alice",
        display_name="Alice",
        password_hash="hashed",
        role="adult",
        now_iso="2026-12-25T10:00:00Z",
        email="alice@example.com",
        relationship_label="Mom",
    )

    scheduler = DeterministicScheduler(auto_db)
    job = await scheduler.create_job(
        title="Scout: Alice Calendar",
        schedule_kind="cron",
        cron_expr="0 8 * * *",
        timezone="UTC",
        action_mode="dispatch_agent",
        target_agent_id="scout_alice-calendar",
        prompt_or_message="Check calendar for today",
        owner_user_id="usr_alice",
    )
    await insert_scout(
        auto_db,
        scout_id="scout_alice-calendar",
        name="Alice Calendar",
        schedule_job_id=str(job["id"]),
        target_integration_bot_id="gcal-bot",
        fetch_prompt="Check calendar for today",
        owner_user_id="usr_primary",
    )
    updated = await update_scout(auto_db, "scout_alice-calendar", owner_user_id="usr_alice")
    assert updated is not None and updated["owner_user_id"] == "usr_alice"

    seen_prompts: list[str] = []

    async def _capture_llm(_sys: str, usr: str) -> str:
        seen_prompts.append(usr)
        return json.dumps(
            {
                "publish_attention": False,
                "summary": "No meetings today.",
            }
        )

    hub = _FakeHub(reply="Today: 10am Dentist")
    svc = ScoutService(cfg, hub=hub, llm_invoker=_capture_llm)
    res = await svc.run_scout("scout_alice-calendar", dry_run=True)

    assert res["status"] == "dry_run"
    assert res["telemetry"]["llm_calls"] == 1
    assert len(hub.calls) == 1
    instr = hub.calls[0]["instruction"]
    assert "[Speaker: Alice (user_id=usr_alice, role=adult)]" in instr
    assert "Role in family: Mom" in instr
    assert "Email: alice@example.com" in instr
    assert "Check calendar for today" in instr
    assert any("[Speaker: Alice (user_id=usr_alice, role=adult)]" in p for p in seen_prompts)

    # Non-dry-run should write scout.run_completed + telemetry to audit_logs.db
    from alberto.stores.control import list_activity_delta

    live = await svc.run_scout("scout_alice-calendar", dry_run=False)
    assert live["status"] == "ok"
    assert live["telemetry"]["llm_calls"] == 1
    events, _ = await list_activity_delta(0, settings=cfg)
    scout_events = [e for e in events if e.get("source") == "scout"]
    assert len(scout_events) >= 1
    ev = scout_events[-1]
    assert ev["event_type"] == "scout.run_completed"
    meta = json.loads(ev["metadata_json"])
    assert meta["telemetry"]["llm_calls"] == 1
    step_names = [s["name"] for s in meta["steps"]]
    assert step_names == ["route", "fetch:gcal-bot", "diff", "analyze", "alert", "memory"]


@pytest.mark.asyncio
async def test_scouts_api_owner_validation_and_job_sync(tmp_path: Path) -> None:
    import httpx

    from pydantic import SecretStr

    from alberto.hub.app import create_hub_app
    from alberto.stores.auth import insert_user

    cfg = Settings(
        env="test",
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
        default_llm_endpoint_id="ep_test",
        default_llm_model="test-model",
    )
    await migrate_control_databases(cfg)
    await insert_user(
        cfg.control_db_path("auth"),
        user_id="usr_alice",
        username="alice",
        display_name="Alice",
        password_hash="hashed",
        role="adult",
        now_iso="2026-12-25T10:00:00Z",
    )

    app = create_hub_app(cfg)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "secret-pass-123"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # Invalid owner rejected on create
        bad = await client.post(
            "/api/v1/scouts",
            headers=headers,
            json={
                "name": "Bad Owner Scout",
                "cron_expr": "0 8 * * *",
                "fetch_prompt": "Check",
                "owner_user_id": "usr_nonexistent",
            },
        )
        assert bad.status_code == 400
        assert bad.json()["detail"]["error"]["code"] == "INVALID_OWNER_USER"

        # Valid create
        created = await client.post(
            "/api/v1/scouts",
            headers=headers,
            json={
                "name": "Sync Check Scout",
                "cron_expr": "0 8 * * *",
                "timezone": "UTC",
                "fetch_prompt": "Check calendar",
            },
        )
        assert created.status_code == 200, created.text
        sc = created.json()
        scout_id = sc["id"]
        job_id = sc["schedule_job_id"]

        # Invalid owner rejected on update
        bad_upd = await client.put(
            f"/api/v1/scouts/{scout_id}",
            headers=headers,
            json={"owner_user_id": "usr_missing"},
        )
        assert bad_upd.status_code == 400
        assert bad_upd.json()["detail"]["error"]["code"] == "INVALID_OWNER_USER"

        # Valid owner + timezone update syncs to scheduled_jobs and recomputes next_run_at
        upd = await client.put(
            f"/api/v1/scouts/{scout_id}",
            headers=headers,
            json={"owner_user_id": "usr_alice", "timezone": "Asia/Kolkata"},
        )
        assert upd.status_code == 200, upd.text
        assert upd.json()["owner_user_id"] == "usr_alice"
        assert upd.json()["timezone"] == "Asia/Kolkata"
        assert "T02:30:00" in upd.json()["next_run_at"]

        sched = DeterministicScheduler(cfg.control_db_path("automation"))
        job = next((j for j in await sched.list_jobs() if j["id"] == job_id), None)
        assert job is not None
        assert job["owner_user_id"] == "usr_alice"
        assert job["timezone"] == "Asia/Kolkata"

