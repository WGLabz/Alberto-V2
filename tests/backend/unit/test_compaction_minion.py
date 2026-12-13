"""Unit tests for OOB Compaction Minion, SessionStore compaction, and auto/manual compaction."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from alberto.agents.minions.compaction import (
    COMPACTION_MINION_ID,
    CompactionMinionService,
    get_session_compaction_summary,
    resolve_context_window,
    session_compaction_summary_context,
)
from alberto.core.config import Settings
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
from alberto.models.domain.worker import WorkerBootBundle
from alberto.stores.worker import SessionStore
from alberto.worker.adapters import trim_messages_with_summary
from alberto.worker.server import ButlerAgentExecutor
from alberto.worker.usage import UsageLedger


async def test_compaction_minion_uses_llm_with_thinking_disabled(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    vault = CredentialVault.from_settings(cfg)
    events: list[tuple[str, dict[str, Any]]] = []

    async def _fake_summarize(_sys: str, user_prompt: str) -> str:
        assert "Bengaluru" in user_prompt
        return "- User lives in Bengaluru\n- Budget check completed"

    svc = CompactionMinionService(
        settings=cfg,
        vault=vault,
        on_event=lambda ev, data: events.append((ev, data)),
        summarizer_fn=_fake_summarize,
    )
    assert svc.status == "sleeping"

    res = await svc.compact_turns(
        caller_agent_id="master",
        turns=[
            {"role": "user", "content": "I live in Bengaluru and want to check my budget."},
            {"role": "assistant", "content": "Your monthly budget is under control."},
        ],
    )
    assert res["summary"].startswith("- User lives in Bengaluru")
    assert res["used_fallback"] is False
    assert res["compacted_turns"] == 2
    assert svc.status == "online"
    assert any(
        ev == "mesh.message_routed" and d.get("to") == COMPACTION_MINION_ID
        for ev, d in events
    )


async def test_compaction_minion_deterministic_fallback_on_error(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    vault = CredentialVault.from_settings(cfg)

    async def _boom(_sys: str, _user: str) -> str:
        raise RuntimeError("oMLX offline")

    svc = CompactionMinionService(settings=cfg, vault=vault, summarizer_fn=_boom)
    res = await svc.compact_turns(
        caller_agent_id="master",
        turns=[
            {"role": "user", "content": "Book a haircut tomorrow at 5pm"},
            {"role": "assistant", "content": "Noted: haircut tomorrow at 5pm."},
        ],
    )
    assert res["used_fallback"] is True
    assert "haircut" in res["summary"].lower()
    assert res["tokens_after"] > 0


async def test_session_store_compaction_preserves_full_message_history(tmp_path: Path) -> None:
    db_path = tmp_path / "sessions.db"
    store = SessionStore(db_path)
    await store.initialize()
    await store.ensure_session("sess_1", title="Test")
    for idx in range(8):
        await store.append_message(
            session_id="sess_1",
            role="user" if idx % 2 == 0 else "assistant",
            content=f"Turn message #{idx} " + ("detail " * 20),
        )

    assert await store.get_compaction("sess_1") is None
    saved = await store.upsert_compaction(
        session_id="sess_1",
        summary="- Summarized turns 0..3",
        compacted_message_count=4,
        tokens_before=400,
        tokens_after=80,
    )
    assert saved["summary"] == "- Summarized turns 0..3"
    assert saved["compacted_message_count"] == 4

    # Full UI scrollback messages remain 100% intact
    msgs = await store.list_messages("sess_1", limit=50)
    assert len(msgs) == 8


async def test_worker_executor_manual_and_auto_compaction(tmp_path: Path) -> None:
    sessions_db = tmp_path / "sessions.db"
    store = SessionStore(sessions_db)
    await store.initialize()
    await store.ensure_session("sess_long", title="Long Chat")

    # Add 10 turns — small enough that auto-compact does NOT fire at 65% of 32k,
    # but manual compact (force=True) compacts turns 0..5 and keeps last 4 verbatim.
    for idx in range(10):
        await store.append_message(
            session_id="sess_long",
            role="user" if idx % 2 == 0 else "assistant",
            content=f"Message {idx}: " + ("budget expense summary " * 15),
        )

    bundle = WorkerBootBundle(
        agent_id="master",
        agent_name="Butler Master",
        role="master",
        runtime_type="master_graph",
        model_spec=ModelRuntimeSpec(
            primary=LLMEndpointConfig(
                endpoint_id="ep_local",
                provider_type="openai_compatible",
                base_url="http://127.0.0.1:8800/v1",
                model_name="qwen3-8b",
            )
        ),
        checkpoints_db_path=tmp_path / "checkpoints.db",
        sessions_db_path=sessions_db,
    )
    executor = ButlerAgentExecutor(
        bundle=bundle,
        get_graph=lambda: None,
        sessions=store,
        usage_ledger=UsageLedger(sessions_db),
    )

    # Auto-compaction stays idle well below 65% fill
    auto_res = await executor.compact_session("sess_long", force=False)
    assert auto_res["compacted"] is False

    # Manual compaction folds older messages and saves tokens
    manual_res = await executor.compact_session("sess_long", force=True)
    assert manual_res["compacted"] is True
    assert manual_res["compacted_message_count"] == 6
    assert manual_res["summary"]
    assert manual_res["tokens_after"] < manual_res["tokens_before"]
    assert len(await store.list_messages("sess_long", limit=50)) == 10


def test_trim_messages_with_summary_preserves_active_turn_and_human_boundary() -> None:
    msgs = [
        HumanMessage(content="turn 1"),
        AIMessage(content="reply 1"),
        HumanMessage(content="turn 2"),
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "t1", "args": {}}]),
        ToolMessage(content="result 2", tool_call_id="c1", name="t1"),
        AIMessage(content="reply 2"),
        HumanMessage(content="turn 3"),
        AIMessage(content="reply 3"),
        HumanMessage(content="active turn 4"),
        AIMessage(content="", tool_calls=[{"id": "c4", "name": "t4", "args": {}}]),
        ToolMessage(content="active tool result", tool_call_id="c4", name="t4"),
    ]
    trimmed = trim_messages_with_summary(msgs, summary="- Summary of turns 1-2", keep_recent=3)
    # Must start on a HumanMessage boundary and preserve the entire active turn (last 3 messages)
    assert isinstance(trimmed[0], HumanMessage)
    assert trimmed[-3].content == "active turn 4"
    assert isinstance(trimmed[-1], ToolMessage)
    assert trimmed[-1].content == "active tool result"


def test_compaction_context_var_and_context_window_resolution() -> None:
    assert get_session_compaction_summary() == ""
    with session_compaction_summary_context("  - Key fact  "):
        assert get_session_compaction_summary() == "- Key fact"
    assert get_session_compaction_summary() == ""
    assert resolve_context_window("qwen3-8b") == 32_768
    assert resolve_context_window("gemini-2.5-flash") == 1_000_000
    assert resolve_context_window("claude-sonnet-4") == 200_000


async def test_compaction_minion_soul_and_hub_http_endpoints(tmp_path: Path) -> None:
    import httpx

    from alberto.core.bot_files import read_bot_prompt_files
    from alberto.hub.app import create_hub_app
    from alberto.models.soul import parse_soul_md

    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="owner",
        auth_password="strong-password-123",
    )
    files = read_bot_prompt_files(COMPACTION_MINION_ID, settings=cfg)
    assert files["prompt_md"].strip()
    assert files["skills_md"].strip()
    parsed = parse_soul_md(files["soul_md"])
    assert parsed.traits.favorite_venues == ["bookshop", "bench", "memory_library"]

    app = create_hub_app(cfg)
    async with app.router.lifespan_context(app):
        # Inject deterministic test summarizer so no live oMLX call is required
        async def _stub_sum(_sys: str, _usr: str) -> str:
            return "- Compacted via Hub HTTP endpoint"

        app.state.compaction_minion._summarizer_fn = _stub_sum
        reg = app.state.hub.register_worker(
            agent_id="master",
            role="master",
            base_url="http://127.0.0.1:8199",
            worker_bearer_token="tok-master-worker",
            hub_token="tok-master-hub",
        )
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Unauthenticated internal call rejected
            unauth = await client.post(
                "/internal/minions/compaction/compact",
                json={"turns": [{"role": "user", "content": "hi"}]},
            )
            assert unauth.status_code == 401

            # 2. Authenticated worker call succeeds via Hub Compaction Minion
            ok = await client.post(
                "/internal/minions/compaction/compact",
                headers={"Authorization": f"Bearer {reg.hub_token}"},
                json={
                    "turns": [
                        {"role": "user", "content": "Meeting at 3pm IST"},
                        {"role": "assistant", "content": "Booked for 3pm IST."},
                    ]
                },
            )
            assert ok.status_code == 200
            body = ok.json()
            assert body["summary"] == "- Compacted via Hub HTTP endpoint"
            assert body["used_fallback"] is False

            # 3. OOB compaction-minion cannot be renamed via /api/v1/agents/{id}
            login = await client.post(
                "/api/v1/auth/login",
                json={"username": "owner", "password": "strong-password-123"},
            )
            assert login.status_code == 200
            owner_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            rename = await client.patch(
                f"/api/v1/agents/{COMPACTION_MINION_ID}",
                headers=owner_headers,
                json={"name": "Custom Compactor"},
            )
            assert rename.status_code == 403
