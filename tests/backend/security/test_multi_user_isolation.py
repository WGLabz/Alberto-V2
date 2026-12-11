"""Security & isolation tests for household multi-user accounts (owner, adult, child)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from alberto.agents.bots.memory.scopes import scope_token_for_user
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

            # 7. Deactivating Mia immediately revokes her active session
            deact = await cli.delete(f"/api/v1/users/{mia_id}", headers=owner_hdrs)
            assert deact.status_code == 200
            assert (await cli.get("/api/v1/auth/me", headers=mia_hdrs)).status_code == 401
