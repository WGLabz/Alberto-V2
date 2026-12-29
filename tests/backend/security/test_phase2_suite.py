"""Phase 2 Verification Suite (P2-01..09, P2-M3-01..02): Drift, HITL, Events, Backup & Browser."""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import InvalidToken

from alberto.agents.bots.browser.registration import BROWSER_AGENT_ID, seed_builtin_browser_agent
from alberto.agents.bots.memory import (
    CallerScopeToken,
    GraphRepository,
    LocalHashEmbeddingProvider,
    MarkdownManager,
    MemoryAPI,
    VectorRepository,
    migrate_memory_ops,
)
from alberto.agents.bots.memory.reconciler import MarkdownReconciler
from alberto.agents.bots.memory.retention import RetentionManager
from alberto.channels.telegram import (
    TelegramAdapter,
    TelegramAuthError,
    sign_approval_callback,
)
from alberto.core import Settings, migrate_control_databases, open_sqlite
from alberto.core.backup import create_encrypted_backup, restore_encrypted_backup
from alberto.core.ssrf import SSRFBlockedError
from alberto.events.bridge import EventBridge, verify_webhook_signature
from alberto.events.scheduler import DeterministicScheduler
from alberto.hub.approvals import ApprovalError, ApprovalService, ApprovalTamperError
from alberto.models.domain.mcp import DiscoveredMCPTool
from alberto.provisioning.drift import IntegrationDriftService

ROOT_DIR = Path(__file__).resolve().parents[3]
BROWSER_MCP_PATH = ROOT_DIR / "backend" / "mcps" / "browser-mcp" / "server.py"


def _load_browser_mcp():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("browser_mcp_server", BROWSER_MCP_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


async def test_p2_01_and_p2_02_drift_quarantine_and_hitl_anti_toctou(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)

    # Seed integration + specialist + v1 manifest + Layer 3 user prompt
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute(
            "INSERT INTO integration_instances(id, provider_id, display_label, integration_type, "
            "auth_method, connection_status, active_manifest_version) VALUES "
            "('int_1', 'custom_mcp', 'Tasks', 'mcp_stdio', 'none', 'healthy', 1)"
        )
        await conn.execute(
            "INSERT INTO integration_manifests(id, integration_instance_id, manifest_version, "
            "schema_hash) VALUES (1, 'int_1', 1, 'oldhash')"
        )
        await conn.execute(
            "INSERT INTO integration_tools(id, manifest_id, tool_name, input_schema_json, "
            "permission_class) VALUES (1, 1, 'delete_task', '{\"v\":1}', 'destructive')"
        )
        await conn.execute(
            "INSERT INTO agents(id, name, role, kind, integration_instance_id, lifecycle_status, "
            "category, summary, trust_zone, active_prompt_version) VALUES "
            "('agt_1', 'Tasks Bot', 'specialist', 'llm_agent', 'int_1', 'active', 'utility', "
            "'Tasks', 'trusted_local', 1)"
        )
        await conn.execute(
            "INSERT INTO agent_prompt_versions(agent_id, version, manifest_version, origin, "
            "status, layer2_specialist_text, layer3_user_text, is_user_modified) VALUES "
            "('agt_1', 1, 1, 'master_generated', 'active', 'L2 v1', 'Keep it concise!', 1)"
        )

    approvals = ApprovalService.from_settings(cfg)
    stale_apr = await approvals.create_approval(
        request_id="req_1",
        agent_id="agt_1",
        thread_id="thr_1",
        a2a_task_id="tsk_1",
        tool_name="delete_task",
        tool_args={"task_id": "t_1"},
        manifest_version=1,
    )

    # Run 10-step drift: delete_task schema changed + new destructive 'purge_all' added
    drift_svc = IntegrationDriftService.from_settings(cfg)
    res = await drift_svc.reconcile_drift(
        integration_instance_id="int_1",
        discovered_tools=[
            DiscoveredMCPTool(
                server_id="tasks",
                tool_name="delete_task",
                input_schema={"v": 2},
                destructive_hint=True,
            ),
            DiscoveredMCPTool(
                server_id="tasks",
                tool_name="purge_all",
                input_schema={"type": "object"},
                destructive_hint=True,
            ),
            DiscoveredMCPTool(
                server_id="tasks",
                tool_name="list_tasks",
                input_schema={"type": "object"},
                read_only_hint=True,
            ),
        ],
    )
    assert res.drifted is True
    assert res.new_version == 2
    assert res.quarantined_tools == ("purge_all",)
    assert res.invalidated_approvals == 1

    # Stale approval invalidated to 'schema_changed' -> cannot be approved!
    with pytest.raises(ApprovalError, match="schema_changed"):
        await approvals.decide_approval(
            approval_id=stale_apr["id"],
            decision="approved",
            supplied_tool_args_hash=stale_apr["tool_args_hash"],
        )

    # Layer 3 user prompt preserved untouched in proposed v2 draft
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT status, layer3_user_text FROM agent_prompt_versions "
            "WHERE agent_id = 'agt_1' AND version = 2"
        ) as cur:
            p2 = await cur.fetchone()
            assert p2 is not None
            assert p2["status"] == "proposed"
            assert p2["layer3_user_text"] == "Keep it concise!"

    # Fresh HITL approval: anti-TOCTOU rejects tampered hash, accepts exact hash & resumes
    fresh = await approvals.create_approval(
        request_id="req_2",
        agent_id="agt_1",
        thread_id="thr_2",
        a2a_task_id="tsk_2",
        tool_name="delete_task",
        tool_args={"task_id": "t_99"},
        manifest_version=2,
    )
    with pytest.raises(ApprovalTamperError):
        await approvals.decide_approval(
            approval_id=fresh["id"],
            decision="approved",
            supplied_tool_args_hash="0" * 64,
        )

    resumed_calls: list[tuple[str, str, bool]] = []

    async def _resume(agt: str, thr: str, approved: bool, _h: str) -> dict[str, Any]:
        resumed_calls.append((agt, thr, approved))
        return {"ok": True}

    decided = await approvals.decide_approval(
        approval_id=fresh["id"],
        decision="approved",
        supplied_tool_args_hash=fresh["tool_args_hash"],
        worker_resume_fn=_resume,
    )
    assert decided["status"] == "approved"
    assert resumed_calls == [("agt_1", "thr_2", True)]


async def test_drift_annotation_update_clears_hitl_and_dedupes_perms(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute(
            "INSERT INTO integration_instances(id, provider_id, display_label, integration_type, "
            "auth_method, connection_status, active_manifest_version) VALUES "
            "('int_inv', 'invento', 'Invento Lab', 'mcp_http', 'api_key', 'healthy', 1)"
        )
        await conn.execute(
            "INSERT INTO integration_manifests(id, integration_instance_id, manifest_version, "
            "schema_hash) VALUES (1, 'int_inv', 1, 'oldhash')"
        )
        await conn.execute(
            "INSERT INTO integration_tools(id, manifest_id, tool_name, input_schema_json, "
            "mcp_annotations_json, permission_class) VALUES "
            "(1, 1, 'inventory_summary', '{}', "
            "'{\"read_only_hint\": null, \"destructive_hint\": null, \"idempotent_hint\": null}', 'write')"
        )
        await conn.execute(
            "INSERT INTO agents(id, name, role, kind, integration_instance_id, lifecycle_status, "
            "category, summary, trust_zone, active_prompt_version) VALUES "
            "('invento-test', 'Invento Bot', 'specialist', 'llm_agent', 'int_inv', 'active', "
            "'homelab', 'Invento', 'trusted_local', 1)"
        )
        await conn.execute(
            "INSERT INTO agent_tool_permissions(agent_id, tool_id, tool_name, enabled, "
            "requires_approval, quarantined) VALUES ('invento-test', 1, 'inventory_summary', 1, 1, 0)"
        )

    drift_svc = IntegrationDriftService.from_settings(cfg)
    res = await drift_svc.reconcile_drift(
        integration_instance_id="int_inv",
        discovered_tools=[
            DiscoveredMCPTool(
                server_id="invento",
                tool_name="inventory_summary",
                input_schema={},
                read_only_hint=True,
                destructive_hint=False,
            ),
        ],
    )
    assert res.drifted is True
    assert res.previous_version == 1
    assert res.new_version == 2
    assert res.changed_tools == ("inventory_summary",)
    assert len(res.changed_details) == 1
    detail = res.changed_details[0]
    assert detail["prev_class"] == "write"
    assert detail["new_class"] == "read"
    assert detail["prev_requires_approval"] is True
    assert detail["new_requires_approval"] is False
    assert "permission" in detail["changes"]
    assert "annotations" in detail["changes"]

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT tool_name, enabled, requires_approval FROM agent_tool_permissions "
            "WHERE agent_id = 'invento-test'"
        ) as cur:
            perms = await cur.fetchall()
            assert len(perms) == 1
            assert perms[0]["enabled"] == 1
            assert perms[0]["requires_approval"] == 0
        async with conn.execute(
            "SELECT mcp_annotations_json, permission_class FROM integration_tools "
            "WHERE manifest_id = (SELECT id FROM integration_manifests WHERE manifest_version = 2)"
        ) as cur:
            row = await cur.fetchone()
            assert row is not None
            assert row["permission_class"] == "read"
            assert '"read_only_hint": true' in str(row["mcp_annotations_json"])


async def test_p2_03_04_05_scheduler_event_bridge_and_telegram(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)

    # P2-03 Scheduler: once + cron due ticks
    sched = DeterministicScheduler.from_settings(cfg)
    past = (datetime.now(UTC) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    once_job = await sched.create_job(
        title="Call Sarah",
        schedule_kind="once",
        run_at=past,
        prompt_or_message="Remind owner to call Sarah",
    )
    fired_jobs: list[str] = []

    async def _dispatch(job: dict[str, Any]) -> None:
        fired_jobs.append(str(job["id"]))

    fired = await sched.tick_due_jobs(_dispatch)
    assert fired == [once_job["id"]]
    # Second tick does not re-fire completed once job
    assert await sched.tick_due_jobs(_dispatch) == []

    # P2-04 Event Bridge: HMAC webhook + debounce + quiet hours
    raw_body = b'{"entity":"front_door","state":"open"}'
    sig = hmac.new(b"wh-secret", raw_body, hashlib.sha256).hexdigest()
    assert verify_webhook_signature("wh-secret", raw_body, f"sha256={sig}") is True
    assert verify_webhook_signature("wh-secret", raw_body, "bad") is False

    async with open_sqlite(cfg.control_db_path("automation")) as conn:
        await conn.execute(
            "INSERT INTO event_rules(id, name, source, match_json, action_mode, debounce_sec, "
            "quiet_hours_json, enabled) VALUES ('r1', 'Door', 'webhook', "
            "'{\"entity\":\"front_door\"}', 'deterministic_notify', 30, "
            "'{\"start_hour\":23,\"end_hour\":7}', 1)"
        )
    bridge = EventBridge.from_settings(cfg)
    daytime = datetime(2026, 12, 7, 14, 0, tzinfo=UTC)
    nighttime = datetime(2026, 12, 7, 2, 0, tzinfo=UTC)

    out1 = await bridge.process_event(
        source="webhook",
        payload={"entity": "front_door", "state": "open"},
        now_monotonic=100.0,
        now_utc=daytime,
    )
    assert out1 == [{"rule_id": "r1", "outcome": "notified"}]
    out_deb = await bridge.process_event(
        source="webhook",
        payload={"entity": "front_door", "state": "open"},
        now_monotonic=110.0,
        now_utc=daytime,
    )
    assert out_deb == [{"rule_id": "r1", "outcome": "debounced"}]
    out_quiet = await bridge.process_event(
        source="webhook",
        payload={"entity": "front_door", "state": "open"},
        now_monotonic=200.0,
        now_utc=nighttime,
    )
    assert out_quiet == [{"rule_id": "r1", "outcome": "quiet_hours_suppressed"}]

    # P2-05 Telegram Adapter: chat_id allowlist, /<alias> 0-hop routing & HMAC callback
    tg = TelegramAdapter(
        allowed_chat_ids={1001},
        alias_map={"tasks": "tasks-bot"},
        hmac_secret="tg-hmac-secret",
    )
    async def _route(agent_id: str, msg: str, _sid: str) -> str:
        return f"{agent_id}:{msg}"

    with pytest.raises(TelegramAuthError):
        await tg.handle_text_message(chat_id=9999, text="hi", route_fn=_route)

    direct = await tg.handle_text_message(
        chat_id=1001, text="/tasks list open", route_fn=_route
    )
    assert direct["agent_id"] == "tasks-bot" and direct["direct_child"] is True

    cb_data = sign_approval_callback(
        "tg-hmac-secret", approval_id="apr_1", decision="approved", tool_args_hash="a" * 64
    )
    with pytest.raises(TelegramAuthError):
        await tg.handle_callback_query(
            chat_id=1001, callback_data=cb_data[:-2] + "ff", approval_fn=lambda *_: None  # type: ignore[arg-type,return-value]
        )


async def test_p2_m3_reconciler_retention_and_p2_06_backup_tombstone_non_resurrection(
    tmp_path: Path,
) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    await migrate_memory_ops(cfg)

    graph = GraphRepository.from_settings(cfg)
    md = MarkdownManager.from_settings(cfg)
    vec = VectorRepository.from_settings(LocalHashEmbeddingProvider(), cfg)
    reconciler = MarkdownReconciler(settings=cfg, markdown=md, vector=vec)
    api = MemoryAPI(
        settings=cfg,
        graph=graph,
        markdown=md,
        hmac_secret="hmac-bkp",
        vector_delete_fn=vec.delete_by_source_id,
    )

    try:
        # P2-M3-01: self-write skip + secret quarantine without overwriting user file
        doc = md.write_document(
            rel_path="notes/plan.md",
            title="Plan",
            scope="global",
            owner_id="system",
            body="# Goals\nBuild Alberto v2 cleanly.",
        )
        reconciler.record_self_write(doc.rel_path, doc.content_hash)
        assert (await reconciler.reconcile_file(doc.rel_path))["status"] == "self_write_skipped"

        # User pastes secret into .md -> quarantined, file untouched on disk!
        secret_md = cfg.data_dir / "memory" / "markdown" / "notes" / "leaked.md"
        secret_md.write_text("API_KEY=sk-proj-abcdefghijklmnop1234567890\n", encoding="utf-8")
        q_res = await reconciler.reconcile_file("notes/leaked.md")
        assert q_res["status"] == "secret_quarantined"
        assert "sk-proj-" in secret_md.read_text(encoding="utf-8")

        # P2-M3-02: RetentionManager prunes expired uploaded_files
        expired_file = cfg.files_dir / "old.txt"
        expired_file.parent.mkdir(parents=True, exist_ok=True)
        expired_file.write_text("old", encoding="utf-8")
        async with open_sqlite(cfg.control_db_path("automation")) as conn:
            await conn.execute(
                "INSERT INTO uploaded_files(id, filename, mime_type, byte_size, sha256, "
                "storage_rel_path, purpose, expires_at) VALUES "
                "('fil_old', 'old.txt', 'text/plain', 3, 'abc', 'old.txt', 'chat_attachment', "
                "'2020-01-01T00:00:00Z')"
            )
        sweep = await RetentionManager(cfg).run_sweep()
        assert sweep["pruned_files"] == 1
        assert not expired_file.exists()

        # P2-06 & P2-07: Backup -> Delete (Tombstone) -> Restore older backup -> NO RESURRECTION!
        token = CallerScopeToken(
            caller_role="owner",
            caller_agent_id="owner",
            authorized_scope_keys=frozenset({"global:system"}),
        )
        ent_id = await graph.upsert_entity(
            entity_type="Project", canonical_name="Alberto", scope="global", owner_id="system"
        )
        fact = await api.update_memory_fact(
            token,
            subject_id=ent_id,
            predicate="USES_TECHNOLOGY",
            statement="Sensitive temporary fact to delete after backup",
            scope="global",
            owner_id="system",
        )
        graph.checkpoint()

        # Take encrypted snapshot WHILE fact exists
        archive = create_encrypted_backup(cfg, "backup-passphrase-123")
        assert archive.is_file()

        # Wrong passphrase rejected
        with pytest.raises(InvalidToken):
            restore_encrypted_backup(archive, "wrong-passphrase", cfg)

        # Now delete fact (writes tombstone to tombstones.jsonl)
        await api.delete_memory(
            token,
            target_id=fact.fact_id,
            target_kind="fact",
            scope="global",
            owner_id="system",
        )
    finally:
        graph.close()
        vec.close()

    # Restore older archive -> host tombstone replays and purges fact so it NEVER resurrects!
    restored = restore_encrypted_backup(archive, "backup-passphrase-123", cfg)
    assert restored["tombstones_replayed"] >= 1

    graph_after = GraphRepository.from_settings(cfg)
    try:
        remaining = graph_after.query_facts(authorized_scope_keys={"global:system"})
        assert all(str(f["id"]) != fact.fact_id for f in remaining)
    finally:
        graph_after.close()


async def test_p2_08_and_p2_09_browser_agent_ssrf_captcha_and_profile(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    agent_id = await seed_builtin_browser_agent(cfg)
    assert agent_id == BROWSER_AGENT_ID

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT builtin, trust_zone, allow_shell, allow_host_fs FROM agents WHERE id = ?",
            (BROWSER_AGENT_ID,),
        ) as cur:
            row = await cur.fetchone()
            assert row is not None
            assert int(row["builtin"]) == 1
            assert row["trust_zone"] == "untrusted_input"
            assert int(row["allow_shell"]) == 0
            assert int(row["allow_host_fs"]) == 0

    bmod = _load_browser_mcp()
    for blocked_url in (
        "file:///etc/passwd",
        "chrome://settings",
        "http://127.0.0.1:8000/api/v1/health",
        "http://192.168.0.8:8000/admin",
        "http://169.254.169.254/latest/meta-data/",
    ):
        with pytest.raises(SSRFBlockedError):
            bmod.validate_browser_url(blocked_url, resolve_dns=False)

    assert bmod.detect_captcha_challenge("Please complete cf-turnstile to verify you are human")
    assert not bmod.detect_captcha_challenge("Welcome to Alberto v2 documentation")

    mgr = bmod.BrowserSessionManager(tmp_path / "browser-profile")
    (mgr.profile_dir / "cookies.sqlite").write_text("session", encoding="utf-8")
    await mgr.clear_profile()
    assert mgr.profile_dir.is_dir()
    assert not (mgr.profile_dir / "cookies.sqlite").exists()


async def test_periodic_drift_sweep_attention_and_telemetry(tmp_path: Path) -> None:
    from alberto.provisioning.drift import (
        MaintenanceTracker,
        run_all_integrations_drift_check,
    )
    from alberto.stores.automation import list_attention_items
    from alberto.stores.control import list_activity_delta

    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute(
            "INSERT INTO integration_instances(id, provider_id, display_label, integration_type, "
            "auth_method, endpoint_config_json, connection_status, active_manifest_version) "
            "VALUES ('int_ok', 'invento', 'Invento OK', 'mcp_http', 'none', "
            "'{\"server_id\":\"invento\",\"transport\":\"http\",\"url\":\"http://127.0.0.1:9999/mcp\"}', "
            "'healthy', 1), "
            "('int_bad', 'custom_mcp', 'Down MCP', 'mcp_http', 'none', "
            "'{\"server_id\":\"down\",\"transport\":\"http\",\"url\":\"http://127.0.0.1:9998/mcp\"}', "
            "'healthy', 1)"
        )
        await conn.execute(
            "INSERT INTO integration_manifests(id, integration_instance_id, manifest_version, "
            "schema_hash) VALUES (1, 'int_ok', 1, 'oldhash')"
        )
        await conn.execute(
            "INSERT INTO integration_tools(id, manifest_id, tool_name, input_schema_json, "
            "mcp_annotations_json, permission_class) VALUES "
            "(1, 1, 'inventory_summary', '{}', '{\"read_only_hint\": null}', 'write')"
        )
        await conn.execute(
            "INSERT INTO agents(id, name, role, kind, integration_instance_id, lifecycle_status, "
            "category, summary, trust_zone, active_prompt_version) VALUES "
            "('invento-ok', 'Invento Bot', 'specialist', 'llm_agent', 'int_ok', 'active', "
            "'homelab', 'Invento', 'trusted_local', 1)"
        )
        await conn.execute(
            "INSERT INTO agent_tool_permissions(agent_id, tool_id, tool_name, enabled, "
            "requires_approval, quarantined) VALUES ('invento-ok', 1, 'inventory_summary', 1, 1, 0)"
        )

    class _FakeVault:
        async def get_owner_secrets(self, _owner_type: str, _owner_id: str) -> dict[str, str]:
            return {}

    class _FakeProvisioning:
        async def discover_mcp_tools(self, server_cfg: Any) -> list[DiscoveredMCPTool]:
            if server_cfg.server_id == "down":
                raise ConnectionError("connection refused")
            return [
                DiscoveredMCPTool(
                    server_id="invento",
                    tool_name="inventory_summary",
                    input_schema={},
                    read_only_hint=True,
                    destructive_hint=False,
                )
            ]

    tracker = MaintenanceTracker(startup_delay_sec=60.0)
    assert tracker.should_run_drift_sweep(21600) is False  # respects startup delay
    state_file = cfg.data_dir / "control" / "maintenance_state.json"
    tracker = MaintenanceTracker.load(state_file, startup_delay_sec=0.0)
    assert tracker.should_run_drift_sweep(21600) is True

    published_calls: list[dict[str, Any]] = []

    class _FakeBriefingMinion:
        async def format_and_publish(self, **kwargs: Any) -> dict[str, Any]:
            published_calls.append(kwargs)
            from alberto.core.ids import new_ulid
            from alberto.stores.automation import insert_attention_item

            item = await insert_attention_item(
                cfg.control_db_path("automation"),
                item_id=new_ulid("att"),
                source_type=kwargs["source_type"],
                source_id=kwargs["source_id"],
                source_name=kwargs["source_name"],
                title=kwargs["title"],
                summary=kwargs["summary"],
                details_md=kwargs["details_md"],
                severity=kwargs["severity"],
            )
            return {"item": item, "used_fallback": False}

    briefing = _FakeBriefingMinion()

    # Run 1: int_ok drifts (info attention item via briefing_minion), int_bad fails (1/3)
    r1 = await run_all_integrations_drift_check(
        settings=cfg,
        vault=_FakeVault(),
        provisioning=_FakeProvisioning(),  # type: ignore[arg-type]
        tracker=tracker,
        briefing_minion=briefing,
        source="maintenance",
        publish_attention=True,
        failure_alert_threshold=3,
    )
    assert r1["checked"] == 2
    assert r1["drifted"] == 1
    assert len(r1["errors"]) == 1
    assert r1["errors"][0]["consecutive_failures"] == 1
    assert tracker.should_run_drift_sweep(21600) is False
    assert state_file.is_file()

    # Reload from disk simulates Hub restart: state & failure counts survive
    reloaded = MaintenanceTracker.load(state_file, startup_delay_sec=0.0)
    assert reloaded.last_run_at == tracker.last_run_at
    assert reloaded.consecutive_failures["int_bad"] == 1
    assert reloaded.should_run_drift_sweep(21600) is False

    items1 = await list_attention_items(cfg.control_db_path("automation"))
    assert len(items1) == 1
    assert items1[0]["source_id"] == "admin-agent"
    assert items1[0]["severity"] == "info"
    assert "Invento OK" in items1[0]["title"]
    assert len(published_calls) == 1

    # Run 2: int_ok clean (no new attention), int_bad fails (2/3 -> still no unreachable alert)
    r2 = await run_all_integrations_drift_check(
        settings=cfg,
        vault=_FakeVault(),
        provisioning=_FakeProvisioning(),  # type: ignore[arg-type]
        tracker=reloaded,
        briefing_minion=briefing,
        source="maintenance",
        publish_attention=True,
        failure_alert_threshold=3,
    )
    assert r2["drifted"] == 0
    assert len(await list_attention_items(cfg.control_db_path("automation"))) == 1

    # Run 3: int_bad fails (3/3 -> publishes warning unreachable item via briefing_minion)
    await run_all_integrations_drift_check(
        settings=cfg,
        vault=_FakeVault(),
        provisioning=_FakeProvisioning(),  # type: ignore[arg-type]
        tracker=reloaded,
        briefing_minion=briefing,
        source="maintenance",
        publish_attention=True,
        failure_alert_threshold=3,
    )
    items3 = await list_attention_items(cfg.control_db_path("automation"))
    assert len(items3) == 2
    assert len(published_calls) == 2  # BOTH drift and unreachable used briefing_minion
    assert any(
        it["severity"] == "warning" and "Down MCP" in it["title"] for it in items3
    )

    # Telemetry written to audit_logs.db
    events, _ = await list_activity_delta(0, settings=cfg)
    ev_types = {e["event_type"] for e in events}
    assert {"mcp.drift_detected", "mcp.drift_check", "mcp.drift_unreachable"}.issubset(ev_types)

    # Verify /internal/admin/inventory + /internal/admin/mcp-drift/check end-to-end
    import httpx
    from fastapi import FastAPI

    from alberto.api.internal.router import create_internal_router
    from alberto.hub.mesh import MeshHub

    hub = MeshHub(settings=cfg)
    reg = hub.register_worker(
        agent_id="admin-agent",
        role="specialist",
        base_url="http://127.0.0.1:19999",
        worker_bearer_token="wtok",
        hub_token="htok-admin",
    )
    assert reg.agent_id == "admin-agent"
    app = FastAPI()
    app.include_router(
        create_internal_router(
            hub,
            settings=cfg,
            maintenance_tracker=reloaded,
            vault=_FakeVault(),
            provisioning=_FakeProvisioning(),
            briefing_minion=briefing,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://hub"
    ) as client:
        inv_resp = await client.get(
            "/internal/admin/inventory", headers={"Authorization": "Bearer htok-admin"}
        )
        assert inv_resp.status_code == 200
        inv = inv_resp.json()
        assert inv["maintenance"]["attention_unread"] == 2
        assert inv["maintenance"]["dlq_count"] == 0
        assert inv["maintenance"]["mcp_drift"]["last_checked"] == 2

        chk_resp = await client.post(
            "/internal/admin/mcp-drift/check",
            headers={"Authorization": "Bearer htok-admin"},
            json={},
        )
        assert chk_resp.status_code == 200
        chk = chk_resp.json()
        assert chk["checked"] == 2
        assert chk["drifted"] == 0
