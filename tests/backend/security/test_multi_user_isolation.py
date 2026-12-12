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

            # Per-person Graph entity normalization (Sam & Mia get distinct person nodes, not 'owner')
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
                json={"relationship_label": "Father", "email": "owner@home.local"},
            )
            assert owner_prof.status_code == 200
            assert owner_prof.json()["relationship_label"] == "Father"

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

            # Owner adds parent_of relationship -> mirrored to LadybugDB + visible in /bootstrap residents
            rel_res = await cli.post(
                "/api/v1/users/usr_primary/relationships",
                headers=owner_hdrs,
                json={"related_user_id": mia_id, "relation_type": "parent_of"},
            )
            assert rel_res.status_code == 201
            owner_ent = await cli.get("/api/v1/memory/entities/owner", headers=owner_hdrs)
            assert owner_ent.status_code == 200

            # Telegram user mapping resolves to Sam
            await cli.patch(
                f"/api/v1/users/{sam_id}",
                headers=owner_hdrs,
                json={"telegram_user_id": "tg_998877"},
            )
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
            assert (await cli.get(f"/api/v1/files/{sam_file_id}", headers=owner_hdrs)).status_code == 200
            assert (await cli.get(f"/api/v1/files/{sam_file_id}", headers=mia_hdrs)).status_code == 403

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
