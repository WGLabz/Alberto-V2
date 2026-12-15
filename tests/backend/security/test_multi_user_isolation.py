"""Security & isolation tests for household multi-user accounts (owner, adult, child)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from alberto.agents.bots.memory.scopes import (
    canonical_entity_label,
    normalize_entity_id,
    scope_token_for_user,
)
from alberto.core import Settings, open_sqlite
from alberto.hub.app import create_hub_app


async def test_multi_user_roles_qr_isolation_and_revocation(tmp_path: Path) -> None:
    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("owner-secret-pass-42"),
    )
    app = create_hub_app(cfg)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as cli:
            # 1. Owner logs in
            owner_login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "owner", "password": "owner-secret-pass-42"},
            )
            assert owner_login.status_code == 200
            owner_hdrs = {"Authorization": f"Bearer {owner_login.json()['access_token']}"}
            assert owner_login.json()["session"]["user"]["role"] == "owner"

            # 2. Owner creates an Adult (sam) and a Child (mia)
            sam_res = await cli.post(
                "/api/v1/users",
                headers=owner_hdrs,
                json={
                    "username": "sam",
                    "display_name": "Sam",
                    "password": "sam-password-123",
                    "role": "adult",
                },
            )
            assert sam_res.status_code == 201
            sam_id = sam_res.json()["id"]

            mia_res = await cli.post(
                "/api/v1/users",
                headers=owner_hdrs,
                json={
                    "username": "mia",
                    "display_name": "Mia",
                    "password": "mia-password-123",
                    "role": "child",
                },
            )
            assert mia_res.status_code == 201
            mia_id = mia_res.json()["id"]

            # 3. Adult logs in; can access /auth/me, blocked (403) from /api/v1/users
            sam_login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "sam", "password": "sam-password-123"},
            )
            assert sam_login.status_code == 200
            sam_hdrs = {"Authorization": f"Bearer {sam_login.json()['access_token']}"}
            assert (await cli.get("/api/v1/users", headers=sam_hdrs)).status_code == 403

            # 4. Owner mints a QR code specifically for child Mia -> Mia's tablet claims it
            qr_mia = await cli.post(
                "/api/v1/auth/pair/qr",
                headers=owner_hdrs,
                json={"target_user_id": mia_id},
            )
            assert qr_mia.status_code == 200
            assert qr_mia.json()["target_user_id"] == mia_id

            mia_claim = await cli.post(
                "/api/v1/auth/pair/claim",
                json={
                    "pair_code": qr_mia.json()["pair_code"],
                    "device_name": "Mia iPad",
                    "platform": "ios",
                },
            )
            assert mia_claim.status_code == 200
            mia_hdrs = {"Authorization": f"Bearer {mia_claim.json()['access_token']}"}
            mia_me = await cli.get("/api/v1/auth/me", headers=mia_hdrs)
            assert mia_me.status_code == 200
            assert mia_me.json()["id"] == mia_id
            assert mia_me.json()["role"] == "child"

            # 5. Seed an adult-owned bot (Sam's Calendar) in registry.db
            async with open_sqlite(cfg.control_db_path("registry")) as conn:
                await conn.execute("BEGIN IMMEDIATE;")
                await conn.execute(
                    """
                    INSERT INTO agents(
                        id, name, role, kind, lifecycle_status, category,
                        summary, trust_zone, owner_user_id, visibility
                    ) VALUES (
                        'sam-calendar', 'Sam Calendar', 'specialist', 'llm_agent',
                        'active', 'calendar', 'Sam personal calendar', 'trusted_local',
                        ?, 'adults'
                    )
                    """,
                    (sam_id,),
                )
                await conn.execute("COMMIT;")

            # Owner & Sam see 'sam-calendar'; child Mia does NOT
            sam_agents = (await cli.get("/api/v1/agents", headers=sam_hdrs)).json()["items"]
            assert any(a["id"] == "sam-calendar" for a in sam_agents)

            mia_agents = (await cli.get("/api/v1/agents", headers=mia_hdrs)).json()["items"]
            assert not any(a["id"] == "sam-calendar" for a in mia_agents)

            # Mia gets 403 if she tries to chat directly with Sam's calendar bot
            chat_blocked = await cli.post(
                "/api/v1/chat/sam-calendar",
                headers=mia_hdrs,
                json={"message": "What is on Sam's calendar?"},
            )
            assert chat_blocked.status_code == 403

            # 6. Memory scope isolation: Child cannot escalate to adult scopes
            child_tok = scope_token_for_user(
                mia_id,
                role="child",
                all_user_ids=["usr_primary", sam_id, mia_id],
                requested_scopes=["household:adults", "user:usr_primary", f"user:{sam_id}"],
            )
            assert "household:adults" not in child_tok.authorized_scope_keys
            assert "user:usr_primary" not in child_tok.authorized_scope_keys
            assert f"user:{sam_id}" not in child_tok.authorized_scope_keys
            assert "global:system" in child_tok.authorized_scope_keys
            assert f"user:{mia_id}" in child_tok.authorized_scope_keys

            adult_tok = scope_token_for_user(
                sam_id,
                role="adult",
                all_user_ids=["usr_primary", sam_id, mia_id],
            )
            assert "household:adults" in adult_tok.authorized_scope_keys
            assert "user:usr_primary" in adult_tok.authorized_scope_keys
            assert f"user:{mia_id}" in adult_tok.authorized_scope_keys

            # Per-person Graph entity normalization (Sam & Mia get distinct nodes, not 'owner')
            sam_eid = normalize_entity_id("me", speaker_user_id=sam_id, speaker_display_name="Sam")
            mia_eid = normalize_entity_id("I", speaker_user_id=mia_id, speaker_display_name="Mia")
            owner_eid = normalize_entity_id("me", speaker_user_id="usr_primary")
            assert owner_eid == "owner"
            assert sam_eid == f"person_{sam_id.lower()}"
            assert mia_eid == f"person_{mia_id.lower()}"
            assert sam_eid != mia_eid
            assert canonical_entity_label("me", sam_eid, speaker_display_name="Sam") == "Sam"
            assert canonical_entity_label("me", mia_eid, speaker_display_name="Mia") == "Mia"

            # 7. Profiles, Relationships, personality.md on disk & Cyber City residents
            owner_prof = await cli.patch(
                "/api/v1/auth/me/profile",
                headers=owner_hdrs,
                json={
                    "relationship_label": "Father",
                    "email": "owner@home.local",
                    "avatar_style": "male",
                },
            )
            assert owner_prof.status_code == 200
            assert owner_prof.json()["relationship_label"] == "Father"
            assert owner_prof.json()["avatar_style"] == "male"

            mia_pers = await cli.put(
                "/api/v1/auth/me/personality",
                headers=mia_hdrs,
                json={"content": "# Mia\nLoves soccer and robotics."},
            )
            assert mia_pers.status_code == 200
            mia_pers_file = cfg.data_dir / "users" / mia_id / "personality.md"
            assert mia_pers_file.exists()
            assert "robotics" in mia_pers_file.read_text(encoding="utf-8")

            # Child Mia cannot read or edit Owner's personality.md
            assert (
                await cli.get("/api/v1/users/usr_primary/personality", headers=mia_hdrs)
            ).status_code == 403
            assert (
                await cli.put(
                    "/api/v1/users/usr_primary/personality",
                    headers=mia_hdrs,
                    json={"content": "hacked"},
                )
            ).status_code == 403

            # Owner adds parent_of relation -> mirrored to LadybugDB + /bootstrap residents
            rel_res = await cli.post(
                "/api/v1/users/usr_primary/relationships",
                headers=owner_hdrs,
                json={"related_user_id": mia_id, "relation_type": "parent_of"},
            )
            assert rel_res.status_code == 201
            owner_ent = await cli.get("/api/v1/memory/entities/owner", headers=owner_hdrs)
            assert owner_ent.status_code == 200
            owner_preds = {f["predicate"] for f in owner_ent.json()["facts"]}
            assert {"HAS_FAMILY_ROLE", "HAS_EMAIL", "PARENT_OF"}.issubset(owner_preds)

            # Default /api/v1/memory/graph returns all household scopes for owner
            # (including inverse CHILD_OF on Mia), while child Mia sees only her own scope
            owner_graph = (await cli.get("/api/v1/memory/graph", headers=owner_hdrs)).json()
            owner_graph_preds = {f["predicate"] for f in owner_graph["facts"]}
            assert {"PARENT_OF", "CHILD_OF", "HAS_FAMILY_ROLE"}.issubset(owner_graph_preds)
            mia_graph = (await cli.get("/api/v1/memory/graph", headers=mia_hdrs)).json()
            assert all(f["subject_id"] == mia_eid for f in mia_graph["facts"])
            assert any(f["predicate"] == "CHILD_OF" for f in mia_graph["facts"])

            # Updating another user's profile mirrors attributes to Graph
            await cli.patch(
                f"/api/v1/users/{sam_id}",
                headers=owner_hdrs,
                json={
                    "telegram_user_id": "tg_998877",
                    "school_or_work": "Acme Lab",
                    "dob": "1992-03-15",
                },
            )
            sam_resp = await cli.get(f"/api/v1/memory/entities/{sam_eid}", headers=owner_hdrs)
            sam_preds = {f["predicate"] for f in sam_resp.json()["facts"]}
            assert {"WORKS_OR_STUDIES_AT", "HAS_BIRTHDAY"}.issubset(sam_preds)
            tg_user = await app.state.auth.resolve_telegram_user("tg_998877")
            assert tg_user is not None and tg_user.id == sam_id

            sam_boot = (await cli.get("/api/v1/bootstrap", headers=sam_hdrs)).json()
            assert len(sam_boot["residents"]) == 3
            mia_boot = (await cli.get("/api/v1/bootstrap", headers=mia_hdrs)).json()
            assert [r["id"] for r in mia_boot["residents"]] == [mia_id]

            # 8. Gap 1: Python-enforced MCP isolation during a child's active turn
            app.state.hub.register_worker(
                agent_id="master",
                role="master",
                base_url="http://127.0.0.1:8199",
                worker_bearer_token="w-master",
                hub_token="hub-master-tok",
            )
            mia_user_obj = await app.state.auth.get_user(mia_id)
            assert mia_user_obj is not None
            app.state.hub.set_active_speaker("sess_mia_mcp", mia_user_obj)
            try:
                disc = await cli.post(
                    "/internal/mcp/master",
                    headers={"Authorization": "Bearer hub-master-tok"},
                    json={"tool": "discover_agents", "arguments": {"context_id": "sess_mia_mcp"}},
                )
                assert disc.status_code == 200
                assert not any(a["agent_id"] == "sam-calendar" for a in disc.json()["agents"])

                ask_blocked = await cli.post(
                    "/internal/mcp/master",
                    headers={"Authorization": "Bearer hub-master-tok"},
                    json={
                        "tool": "ask_bot",
                        "arguments": {
                            "agent_id": "sam-calendar",
                            "instruction": "Read Sam's events",
                            "context_id": "sess_mia_mcp",
                        },
                    },
                )
                assert ask_blocked.status_code == 403
            finally:
                app.state.hub.clear_active_speaker("sess_mia_mcp")

            # 9. Gap 2: Schedules & Files ownership isolation
            sam_file = await cli.post(
                "/api/v1/files",
                headers=sam_hdrs,
                files={"file": ("adult-note.txt", b"Adults only note", "text/plain")},
                data={"purpose": "chat_attachment"},
            )
            assert sam_file.status_code == 200
            sam_file_id = sam_file.json()["file_id"]
            assert (
                await cli.get(f"/api/v1/files/{sam_file_id}", headers=owner_hdrs)
            ).status_code == 200
            assert (
                await cli.get(f"/api/v1/files/{sam_file_id}", headers=mia_hdrs)
            ).status_code == 403

            sam_sched = await cli.post(
                "/api/v1/schedules",
                headers=sam_hdrs,
                json={
                    "title": "Adult Budget Review",
                    "schedule_kind": "once",
                    "run_at": "2026-12-20T10:00:00Z",
                    "prompt_or_message": "Review household budget",
                },
            )
            assert sam_sched.status_code == 200
            sam_sched_id = sam_sched.json()["id"]
            mia_scheds = (await cli.get("/api/v1/schedules", headers=mia_hdrs)).json()["items"]
            assert not any(s["id"] == sam_sched_id for s in mia_scheds)
            assert (
                await cli.patch(
                    f"/api/v1/schedules/{sam_sched_id}",
                    headers=mia_hdrs,
                    json={"title": "Hacked"},
                )
            ).status_code == 403
            assert (
                await cli.delete(f"/api/v1/schedules/{sam_sched_id}", headers=mia_hdrs)
            ).status_code == 403

            # 10. Deactivating Mia immediately revokes her active session
            deact = await cli.delete(f"/api/v1/users/{mia_id}", headers=owner_hdrs)
            assert deact.status_code == 200
            assert (await cli.get("/api/v1/auth/me", headers=mia_hdrs)).status_code == 401


async def test_multi_user_hardening_gaps(tmp_path: Path) -> None:
    """Verify entity ACL, password revocation, rate limit, QR hint, vector rebuild & backup."""
    from alberto.core.backup import create_encrypted_backup, restore_encrypted_backup

    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password=SecretStr("owner-secret-pass-42"),
        public_base_url="https://alberto.home.vpn",
        auth_rate_limit_max_attempts=4,
        auth_rate_limit_window_sec=60,
    )
    app = create_hub_app(cfg)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as cli:
            owner_login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "owner", "password": "owner-secret-pass-42"},
            )
            assert owner_login.status_code == 200
            owner_hdrs = {"Authorization": f"Bearer {owner_login.json()['access_token']}"}

            # Create adult Sam and child Mia
            sam_id = (
                await cli.post(
                    "/api/v1/users",
                    headers=owner_hdrs,
                    json={
                        "username": "sam",
                        "display_name": "Sam",
                        "password": "sam-init-pass",
                        "role": "adult",
                    },
                )
            ).json()["id"]
            mia_id = (
                await cli.post(
                    "/api/v1/users",
                    headers=owner_hdrs,
                    json={
                        "username": "mia",
                        "display_name": "Mia",
                        "password": "mia-init-pass",
                        "role": "child",
                    },
                )
            ).json()["id"]

            sam_login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "sam", "password": "sam-init-pass"},
            )
            assert sam_login.status_code == 200
            sam_hdrs = {"Authorization": f"Bearer {sam_login.json()['access_token']}"}

            mia_login = await cli.post(
                "/api/v1/auth/login",
                json={"username": "mia", "password": "mia-init-pass"},
            )
            assert mia_login.status_code == 200
            mia_hdrs = {"Authorization": f"Bearer {mia_login.json()['access_token']}"}

            # 1. Entity detail ACL: Child cannot read Owner's entity (404), Owner & Adult can
            await cli.post(
                "/api/v1/users/usr_primary/relationships",
                headers=owner_hdrs,
                json={"related_user_id": sam_id, "relation_type": "spouse_of"},
            )
            assert (
                await cli.get("/api/v1/memory/entities/owner", headers=owner_hdrs)
            ).status_code == 200
            assert (
                await cli.get("/api/v1/memory/entities/owner", headers=sam_hdrs)
            ).status_code == 200
            assert (
                await cli.get("/api/v1/memory/entities/owner", headers=mia_hdrs)
            ).status_code == 404

            # 2. Vector rebuild includes non-primary user facts (user:<sam_id>)
            sam_fact = await cli.post(
                "/api/v1/memory/facts",
                headers=sam_hdrs,
                json={
                    "subject_id": f"person_{sam_id.lower()}",
                    "predicate": "PREFERS",
                    "statement": "Sam enjoys mountain biking.",
                    "scope": "user",
                    "owner_id": sam_id,
                },
            )
            assert sam_fact.status_code == 200
            rebuilt = await cli.post("/api/v1/memory/admin/rebuild-vectors", headers=owner_hdrs)
            assert rebuilt.status_code == 200
            assert rebuilt.json()["vector_count"] >= 2

            # 3. QR pair response respects ALBERTO_PUBLIC_BASE_URL and returns lan_vpn_hint
            qr_resp = await cli.post("/api/v1/auth/pair/qr", headers=owner_hdrs)
            assert qr_resp.status_code == 200
            assert qr_resp.json()["base_url"] == "https://alberto.home.vpn"
            assert "alberto.home.vpn" in qr_resp.json()["lan_vpn_hint"]

            # 4. Primary owner password cannot be changed via API (managed via .env)
            assert (
                await cli.post(
                    "/api/v1/auth/me/password",
                    headers=owner_hdrs,
                    json={"current_password": "owner-secret-pass-42", "new_password": "new-pass-1"},
                )
            ).status_code == 403
            assert (
                await cli.patch(
                    "/api/v1/users/usr_primary",
                    headers=owner_hdrs,
                    json={"password": "new-pass-1"},
                )
            ).status_code == 403

            # 5. Self-service password change revokes existing sessions for Sam
            pw_change = await cli.post(
                "/api/v1/auth/me/password",
                headers=sam_hdrs,
                json={"current_password": "sam-init-pass", "new_password": "sam-new-pass-2"},
            )
            assert pw_change.status_code == 200
            assert (await cli.get("/api/v1/auth/me", headers=sam_hdrs)).status_code == 401
            sam_relogin = await cli.post(
                "/api/v1/auth/login",
                json={"username": "sam", "password": "sam-new-pass-2"},
            )
            assert sam_relogin.status_code == 200

            # 6. Owner resetting Mia's password revokes Mia's active session
            reset = await cli.patch(
                f"/api/v1/users/{mia_id}",
                headers=owner_hdrs,
                json={"password": "mia-reset-pass-2"},
            )
            assert reset.status_code == 200
            assert (await cli.get("/api/v1/auth/me", headers=mia_hdrs)).status_code == 401

            # 7. Backup & restore preserves data/users/<id>/personality.md
            await cli.put(
                f"/api/v1/users/{mia_id}/personality",
                headers=owner_hdrs,
                json={"content": "# Mia\nLoves astronomy and chess."},
            )
            archive = create_encrypted_backup(cfg, "backup-passphrase-123")
            mia_pfile = cfg.data_dir / "users" / mia_id / "personality.md"
            mia_pfile.unlink()
            assert not mia_pfile.exists()
            restore_encrypted_backup(archive, "backup-passphrase-123", cfg)
            assert mia_pfile.exists()
            assert "astronomy" in mia_pfile.read_text(encoding="utf-8")

            # 8. Login rate limit triggers 429 RATE_LIMITED after max_attempts
            for _ in range(4):
                r = await cli.post(
                    "/api/v1/auth/login",
                    json={"username": "brute_target", "password": "wrong"},
                )
                assert r.status_code == 401
            blocked = await cli.post(
                "/api/v1/auth/login",
                json={"username": "brute_target", "password": "wrong"},
            )
            assert blocked.status_code == 429
            assert blocked.json()["detail"]["error"]["code"] == "RATE_LIMITED"

            # 9. TelegramAdapter resolves household users and blocks child HITL callbacks
            from alberto.channels.telegram import (
                TelegramAdapter,
                TelegramAuthError,
                sign_approval_callback,
            )

            await cli.patch(
                f"/api/v1/users/{mia_id}",
                headers=owner_hdrs,
                json={"telegram_user_id": "555001", "is_active": True},
            )
            tg = TelegramAdapter(
                allowed_chat_ids=set(),
                alias_map={"home": "home-bot"},
                hmac_secret="test-tg-hmac-secret",
                user_resolver=app.state.auth.resolve_telegram_user,
            )

            async def _fake_route(agent_id: str, msg: str, sess: str) -> str:
                return f"{agent_id}:{sess}:{msg}"

            tg_res = await tg.handle_text_message(
                chat_id=555001,
                text="Hello Butler",
                route_fn=_fake_route,
            )
            assert tg_res["user_id"] == mia_id
            assert tg_res["role"] == "child"

            signed = sign_approval_callback(
                "test-tg-hmac-secret",
                approval_id="apr_1",
                decision="approved",
                tool_args_hash="abcdef1234567890",
            )
            try:
                await tg.handle_callback_query(
                    chat_id=555001,
                    callback_data=signed,
                    approval_fn=lambda a, d, h: None,  # type: ignore[arg-type,return-value]
                )
                raise AssertionError("Child should not resolve Telegram HITL approvals")
            except TelegramAuthError:
                pass

            # 10. TelegramPollingRunner poll_once dispatches message & sends reply via Bot API
            from alberto.channels.telegram import TelegramPollingRunner

            sent_calls: list[tuple[str, dict[str, Any]]] = []

            def _mock_tg_handler(request: httpx.Request) -> httpx.Response:
                import json as _json

                method = request.url.path.rsplit("/", 1)[-1]
                body = _json.loads(request.content.decode("utf-8"))
                sent_calls.append((method, body))
                if method == "getUpdates":
                    return httpx.Response(
                        200,
                        json={
                            "ok": True,
                            "result": [
                                {
                                    "update_id": 101,
                                    "message": {
                                        "chat": {"id": 555001},
                                        "from": {"id": 555001},
                                        "text": "Hi from Telegram",
                                    },
                                }
                            ],
                        },
                    )
                return httpx.Response(200, json={"ok": True, "result": {}})

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(_mock_tg_handler)
            ) as mock_cli:
                runner = TelegramPollingRunner(
                    bot_token="123456:TEST_TOKEN",
                    adapter=tg,
                    route_fn=_fake_route,
                    approval_fn=lambda a, d, h: None,  # type: ignore[arg-type,return-value]
                    http_client=mock_cli,
                )
                outcomes = await runner.poll_once()
                assert len(outcomes) == 1
                assert outcomes[0]["user_id"] == mia_id
                assert any(m == "sendMessage" and b["chat_id"] == 555001 for m, b in sent_calls)
