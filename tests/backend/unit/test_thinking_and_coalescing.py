"""Unit tests for per-turn enable_thinking toggle and Butler same-agent subtask coalescing."""

from __future__ import annotations

from pydantic import SecretStr

from alberto.agents.butler.master_graph import _coalesce_subtasks
from alberto.models.domain.llm import LLMEndpointConfig
from alberto.models.llm.routing import DelegationSubtask
from alberto.worker.model_factory import (
    ModelFactory,
    enable_thinking_context,
    is_thinking_enabled,
)


def test_openai_compatible_enables_thinking_by_default_and_honors_context() -> None:
    cfg = LLMEndpointConfig(
        endpoint_id="omlx-local",
        provider_type="openai_compatible",
        model_name="Qwen3-8B-4bit",
        base_url="http://127.0.0.1:8001/v1",
        api_key=SecretStr("local-key"),
    )
    model = ModelFactory.build_chat_model(cfg)

    assert is_thinking_enabled() is True
    payload_on = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
    assert payload_on["extra_body"]["chat_template_kwargs"]["enable_thinking"] is True

    with enable_thinking_context(False):
        assert is_thinking_enabled() is False
        payload_off = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
        assert (
            payload_off["extra_body"]["chat_template_kwargs"]["enable_thinking"]
            is False
        )

    # Context cleanly resets back to True
    assert is_thinking_enabled() is True
    payload_after = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
    assert (
        payload_after["extra_body"]["chat_template_kwargs"]["enable_thinking"] is True
    )


def test_cloud_openai_does_not_inject_chat_template_kwargs() -> None:
    cfg = LLMEndpointConfig(
        endpoint_id="openai-cloud",
        provider_type="openai",
        model_name="gpt-4o-mini",
        api_key=SecretStr("sk-test"),
    )
    model = ModelFactory.build_chat_model(cfg)
    payload = model._get_request_payload([{"role": "user", "content": "hi"}])  # type: ignore[attr-defined]
    assert "extra_body" not in payload


def test_coalesce_subtasks_merges_same_agent_but_preserves_multi_agent_plans() -> None:
    # Two subtasks for the same specialist merge into one combined instruction
    same_bot = [
        DelegationSubtask(
            agent_id="agt_wx", instruction="Get current weather in Bengaluru"
        ),
        DelegationSubtask(
            agent_id="agt_wx", instruction="Get air quality in Bengaluru"
        ),
    ]
    merged = _coalesce_subtasks(same_bot)
    assert len(merged) == 1
    assert merged[0].agent_id == "agt_wx"
    assert "1. Get current weather in Bengaluru" in merged[0].instruction
    assert "2. Get air quality in Bengaluru" in merged[0].instruction

    # Cross-specialist plan stays untouched (separate parallel subtasks in original order)
    cross_bot = [
        DelegationSubtask(agent_id="agt_wx", instruction="Check weather"),
        DelegationSubtask(agent_id="agt_cal", instruction="Check calendar"),
        DelegationSubtask(agent_id="agt_wx", instruction="Check AQI"),
    ]
    mixed = _coalesce_subtasks(cross_bot)
    assert [s.agent_id for s in mixed] == ["agt_wx", "agt_cal"]
    assert "1. Check weather" in mixed[0].instruction
    assert "2. Check AQI" in mixed[0].instruction
    assert mixed[1].instruction == "Check calendar"


def test_compact_prior_tool_messages_elides_old_turns_and_preserves_current_turn() -> (
    None
):
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from alberto.worker.adapters import compact_prior_tool_messages

    big_old = "x" * 2_500
    big_cur = "y" * 2_500
    msgs = [
        HumanMessage(content="Budget check"),
        AIMessage(
            content="",
            tool_calls=[{"id": "c1", "name": "get_budget_status", "args": {}}],
        ),
        ToolMessage(content=big_old, tool_call_id="c1", name="get_budget_status"),
        AIMessage(content="Summary of turn 1"),
        HumanMessage(content="What about today?"),
        AIMessage(
            content="",
            tool_calls=[{"id": "c2", "name": "search_transactions", "args": {}}],
        ),
        ToolMessage(content=big_cur, tool_call_id="c2", name="search_transactions"),
    ]
    out = compact_prior_tool_messages(msgs, max_prior_tool_chars=400)
    # Turn 1 giant ToolMessage is compacted
    assert isinstance(out[2], ToolMessage)
    assert len(str(out[2].content)) < 200
    assert "get_budget_status" in str(out[2].content)
    # Turn 2 (active turn) giant ToolMessage is preserved 100% intact
    assert isinstance(out[6], ToolMessage)
    assert out[6].content == big_cur
    # Original message objects were not mutated in-place
    assert msgs[2].content == big_old


def test_build_roster_for_llm_maps_opaque_ulids_to_readable_aliases() -> None:
    from alberto.agents.butler.master_graph import _build_roster_for_llm

    roster_md, alias_map = _build_roster_for_llm(
        [
            {
                "agent_id": "agt_01M9QAVA9SX8FEAQ22K1H2J956",
                "name": "WealthFam Agent",
                "category": "finance",
                "status": "sleeping",
                "summary": "Household net worth and expenses.",
            },
            {
                "agent_id": "agt_01M9Q65XS0QBX2WKECATJCWCA9",
                "name": "Weather Agent",
                "category": "utility",
                "status": "online",
                "summary": "Live weather and forecasts.",
            },
            {
                "agent_id": "agt_01M9Q5TV1KXVKK1KM3NKJP5D9M",
                "name": "Weather Agent",
                "category": "utility",
                "status": "detached",
                "summary": "Old detached weather bot.",
            },
        ]
    )
    assert "`wealthfam`" in roster_md
    assert "`weather`" in roster_md
    assert "agt_01M9" not in roster_md
    assert alias_map["wealthfam"] == "agt_01M9QAVA9SX8FEAQ22K1H2J956"
    assert alias_map["weather"] == "agt_01M9Q65XS0QBX2WKECATJCWCA9"
    # Raw IDs also remain resolvable
    assert (
        alias_map["agt_01M9QAVA9SX8FEAQ22K1H2J956"] == "agt_01M9QAVA9SX8FEAQ22K1H2J956"
    )


def test_merge_delegation_results_resets_each_turn_and_appends_within_turn() -> None:
    from alberto.agents.butler.master_graph import (
        DelegationResult,
        _merge_delegation_results,
    )

    r1: DelegationResult = {"agent_id": "cal", "status": "ok", "response": "Turn 1"}
    r2: DelegationResult = {
        "agent_id": "cal",
        "status": "ok",
        "response": "Approval ID: `apr_123`",
    }
    # Appends within a turn
    assert _merge_delegation_results([r1], [r2]) == [r1, r2]
    # Empty list resets cleanly at start of a new turn (prevents Turn 1 leaking into Turn 2)
    assert _merge_delegation_results([r1, r2], []) == []


def test_subagent_thinking_defaults_false_and_scopes_cleanly() -> None:
    from alberto.models.api.v1 import ChatRequest
    from alberto.worker.model_factory import (
        is_subagent_thinking_enabled,
        subagent_thinking_context,
    )

    req = ChatRequest(message="Check calendar")
    assert req.enable_thinking is True
    assert req.enable_subagent_thinking is False
    assert is_subagent_thinking_enabled() is False

    with subagent_thinking_context(True):
        assert is_subagent_thinking_enabled() is True
    assert is_subagent_thinking_enabled() is False


def test_compact_mcp_json_schema_drops_deprecated_and_trims_verbose_descriptions() -> (
    None
):
    from alberto.worker.mcp_manager import _compact_json_schema

    raw = {
        "type": "object",
        "required": ["startTime"],
        "properties": {
            "startTime": {
                "type": "string",
                "description": "Required. ISO-8601 start timestamp for the query range. "
                + ("Extra verbose prose. " * 20),
            },
            "eventTypeFilter": {
                "type": "array",
                "description": "Optional. Deprecated: use `eventType` instead.",
            },
            "calendarId": {
                "type": ["string", "null"],
                "description": (
                    "Optional. ID of the calendar containing events. Defaults to primary."
                ),
            },
        },
    }
    compact = _compact_json_schema(raw)
    assert compact["required"] == ["startTime"]
    assert "eventTypeFilter" not in compact["properties"]
    assert compact["properties"]["calendarId"]["type"] == "string"
    assert not compact["properties"]["calendarId"]["description"].startswith(
        "Optional."
    )
    assert len(compact["properties"]["startTime"]["description"]) <= 220
    assert "ISO-8601" in compact["properties"]["startTime"]["description"]
    assert "anyOf" not in str(compact)


def test_build_langchain_tools_switches_to_deferred_on_schema_byte_budget() -> None:
    from alberto.models.domain.mcp import DiscoveredMCPTool
    from alberto.worker.mcp_manager import MCPClientManager

    mgr = MCPClientManager(servers=[])
    # Only 4 tools (< 16 count threshold), but huge total schema payload (> byte budget)
    big_props = {
        f"field_{i}": {
            "type": "string",
            "description": f"Field {i} value in ISO format.",
        }
        for i in range(40)
    }
    for idx in range(4):
        name = f"heavy_tool_{idx}"
        mgr._discovered[name] = DiscoveredMCPTool(
            server_id="srv",
            tool_name=name,
            description="Heavy tool",
            input_schema={"type": "object", "properties": big_props},
        )
    tools = mgr.build_langchain_tools(
        deferred_threshold=16, deferred_schema_bytes=2_000
    )
    assert [t.name for t in tools] == ["search_tools", "invoke_tool"]


def test_worker_reads_enable_thinking_from_protobuf_struct_without_user_id() -> None:
    import asyncio
    from pathlib import Path
    from types import SimpleNamespace

    from google.protobuf.struct_pb2 import Struct

    from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
    from alberto.models.domain.worker import WorkerBootBundle
    from alberto.worker.server import ButlerAgentExecutor
    from alberto.worker.sessions import SessionStore
    from alberto.worker.usage import UsageLedger

    observed: dict[str, bool] = {}

    class _FakeGraph:
        checkpointer = None

        async def ainvoke(self, _inp, config=None):  # type: ignore[no-untyped-def]
            from alberto.worker.model_factory import (
                is_subagent_thinking_enabled,
                is_thinking_enabled,
            )

            observed["thinking"] = is_thinking_enabled()
            observed["subagent_thinking"] = is_subagent_thinking_enabled()
            return {"messages": [SimpleNamespace(content="ok")]}

    class _FakeQueue:
        async def enqueue_event(self, _ev):  # type: ignore[no-untyped-def]
            return None

    async def _run() -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "sessions.db"
            sessions = SessionStore(db)
            await sessions.initialize()
            ledger = UsageLedger(db)
            bundle = WorkerBootBundle(
                agent_id="cal-bot",
                agent_name="Calendar Bot",
                runtime_type="langgraph_agent",
                model_spec=ModelRuntimeSpec(
                    primary=LLMEndpointConfig(
                        endpoint_id="omlx",
                        provider_type="openai_compatible",
                        model_name="Qwen3-8B-4bit",
                        base_url="http://127.0.0.1:8001/v1",
                    )
                ),
                checkpoints_db_path=Path(td) / "checkpoints.db",
                sessions_db_path=db,
            )
            exec_ = ButlerAgentExecutor(
                bundle=bundle,
                get_graph=lambda: asyncio.sleep(0, result=_FakeGraph()),
                sessions=sessions,
                usage_ledger=ledger,
            )
            meta = Struct()
            meta.update({"enable_thinking": False})
            ctx = SimpleNamespace(
                task_id="t1",
                context_id="c1",
                message=SimpleNamespace(metadata=meta),
                get_user_input=lambda: "list events",
            )
            await exec_.execute(ctx, _FakeQueue())  # type: ignore[arg-type]

    asyncio.run(_run())
    assert observed == {"thinking": False, "subagent_thinking": False}


def test_duplicate_active_tool_call_guard_breaks_identical_loops_only() -> None:
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from alberto.worker.adapters import detect_duplicate_active_tool_call

    # Different args in the same turn are allowed (e.g., today then tomorrow)
    distinct = [
        HumanMessage(content="Check today and tomorrow"),
        AIMessage(
            content="",
            tool_calls=[
                {"id": "c1", "name": "list_events", "args": {"startTime": "2026-12-13"}}
            ],
        ),
        ToolMessage(content="{}", tool_call_id="c1", name="list_events"),
        AIMessage(
            content="",
            tool_calls=[
                {"id": "c2", "name": "list_events", "args": {"startTime": "2026-12-14"}}
            ],
        ),
        ToolMessage(content="{}", tool_call_id="c2", name="list_events"),
    ]
    assert detect_duplicate_active_tool_call(distinct) is None

    # Identical (tool_name, args) repeated in the active turn triggers the loop guard
    repeated = [
        HumanMessage(content="Check today"),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "c1",
                    "name": "list_events",
                    "args": {"calendarId": "primary", "startTime": "2026-12-13"},
                }
            ],
        ),
        ToolMessage(
            content='{"summary":"user@gmail.com"}',
            tool_call_id="c1",
            name="list_events",
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "c2",
                    "name": "list_events",
                    "args": {"startTime": "2026-12-13", "calendarId": "primary"},
                }
            ],
        ),
        ToolMessage(
            content='{"summary":"user@gmail.com"}',
            tool_call_id="c2",
            name="list_events",
        ),
    ]
    assert detect_duplicate_active_tool_call(repeated) == "list_events"

    # Prior-turn calls do not trigger on a fresh user turn
    fresh_turn = [
        *repeated,
        AIMessage(content="No events today."),
        HumanMessage(content="Check today again"),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "c3",
                    "name": "list_events",
                    "args": {"calendarId": "primary", "startTime": "2026-12-13"},
                }
            ],
        ),
        ToolMessage(
            content='{"summary":"user@gmail.com"}',
            tool_call_id="c3",
            name="list_events",
        ),
    ]
    assert detect_duplicate_active_tool_call(fresh_turn) is None


def test_extract_delegation_subtasks_handles_stringified_and_flat_local_model_args() -> (
    None
):
    from langchain_core.messages import AIMessage

    from alberto.agents.butler.master_graph import (
        _DELEGATE_TOOL_SCHEMA,
        _extract_delegation_subtasks,
    )

    # Inline JSON schema must not use $defs / $ref (breaks some local templates like Gemma 4)
    assert "$defs" not in str(_DELEGATE_TOOL_SCHEMA)
    assert "$ref" not in str(_DELEGATE_TOOL_SCHEMA)

    # Stringified subtasks JSON
    m1 = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "c1",
                "name": "delegate_to_specialists",
                "args": {
                    "subtasks": '[{"agent_id": "calendar", "instruction": "Check today"}]'
                },
            }
        ],
    )
    out1 = _extract_delegation_subtasks(m1)
    assert len(out1) == 1 and out1[0].agent_id == "calendar"

    # Flat args without subtasks wrapper
    m2 = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "c2",
                "name": "delegate_to_specialists",
                "args": {"agent_id": "calendar", "instruction": "Check tomorrow"},
            }
        ],
    )
    out2 = _extract_delegation_subtasks(m2)
    assert len(out2) == 1 and out2[0].instruction == "Check tomorrow"


def test_content_to_text_never_leaks_reasoning_content() -> None:
    from alberto.worker.server import _content_to_text

    assert _content_to_text("", {"reasoning_content": "secret internal thought"}) == ""
    assert (
        _content_to_text("Final answer", {"reasoning_content": "thought"})
        == "Final answer"
    )


def test_worker_resume_preserves_paused_turn_thinking_mode() -> None:
    import asyncio
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace

    import httpx
    from langchain_core.messages import AIMessage

    from alberto.models.domain.llm import LLMEndpointConfig, ModelRuntimeSpec
    from alberto.models.domain.worker import WorkerBootBundle
    from alberto.worker.model_factory import (
        is_subagent_thinking_enabled,
        is_thinking_enabled,
    )
    from alberto.worker.server import create_worker_app

    observed: list[tuple[bool, bool]] = []

    class _PausedGraph:
        checkpointer = object()

        async def aget_state(self, _cfg: dict[str, object]) -> object:
            return SimpleNamespace(next=("tools",))

        async def ainvoke(
            self, _inp: object, config: object = None
        ) -> dict[str, object]:
            _ = config
            observed.append((is_thinking_enabled(), is_subagent_thinking_enabled()))
            return {"messages": [AIMessage(content="resumed ok")]}

    async def _run() -> None:
        with TemporaryDirectory() as td:
            p = Path(td)
            spec = ModelRuntimeSpec(
                primary=LLMEndpointConfig(
                    endpoint_id="ep1",
                    name="local",
                    provider_type="openai_compatible",
                    base_url="http://127.0.0.1:9/v1",
                    model_name="gemma-4",
                )
            )
            bundle = WorkerBootBundle(
                agent_id="calendar-bot",
                agent_name="Calendar Bot",
                role="specialist",
                runtime_type="langgraph_agent",
                model_spec=spec,
                checkpoints_db_path=p / "c.db",
                sessions_db_path=p / "s.db",
                worker_host="127.0.0.1",
                worker_port=9998,
            )
            app = create_worker_app(
                bundle, bearer_token="tok", graph_override=_PausedGraph()
            )
            async with app.router.lifespan_context(app):
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://test"
                ) as cli:
                    headers = {"Authorization": "Bearer tok"}
                    await app.state.butler_executor._sessions.ensure_session(
                        "th_cold", title="t"
                    )
                    await app.state.butler_executor._sessions.ensure_session(
                        "th_deep", title="t"
                    )
                    # Case 1: No recorded turn on specialist -> defaults to fast (False, False)
                    r1 = await cli.post(
                        "/internal/resume/th_cold",
                        json={"approved": True},
                        headers=headers,
                    )
                    assert r1.status_code == 200

                    # Case 2: Recorded Deep turn (True, False) -> preserved on resume
                    app.state.butler_executor.last_turn_thinking["th_deep"] = (
                        True,
                        False,
                    )
                    r2 = await cli.post(
                        "/internal/resume/th_deep",
                        json={"approved": True},
                        headers=headers,
                    )
                    assert r2.status_code == 200

                    # Case 3: Explicit override in ResumeRequest wins
                    r3 = await cli.post(
                        "/internal/resume/th_deep",
                        json={"approved": True, "enable_thinking": False},
                        headers=headers,
                    )
                    assert r3.status_code == 200

    asyncio.run(_run())
    assert observed == [(False, False), (True, False), (False, False)]


def test_graph_minion_runs_llm_extraction_with_thinking_disabled(tmp_path) -> None:
    import asyncio
    from unittest.mock import AsyncMock, patch

    from alberto.agents.minions.graph.service import GraphMinionService
    from alberto.core.config import Settings
    from alberto.core.vault import CredentialVault
    from alberto.models.domain.llm import LLMEndpointConfig
    from alberto.models.llm.extraction import GraphExtractionBatch
    from alberto.worker.model_factory import is_thinking_enabled

    observed: list[bool] = []

    class _FakeStructured:
        async def ainvoke(self, _msgs: object) -> GraphExtractionBatch:
            observed.append(is_thinking_enabled())
            return GraphExtractionBatch(entities=[], facts=[])

    class _FakeModel:
        def with_structured_output(
            self, *_args: object, **_kwargs: object
        ) -> _FakeStructured:
            return _FakeStructured()

    settings = Settings(data_dir=tmp_path)
    vault = CredentialVault.from_settings(settings)
    svc = GraphMinionService(
        settings=settings,
        vault=vault,
        graph=None,  # type: ignore[arg-type]
        memory_api=None,  # type: ignore[arg-type]
        vector=None,  # type: ignore[arg-type]
    )
    fake_cfg = LLMEndpointConfig(
        endpoint_id="ep1",
        name="local",
        provider_type="openai_compatible",
        base_url="http://127.0.0.1:9/v1",
        model_name="gemma-4",
    )

    async def _run() -> None:
        with (
            patch.object(svc, "_resolve_llm_config", AsyncMock(return_value=fake_cfg)),
            patch(
                "alberto.agents.minions.graph.service.ModelFactory.build_chat_model",
                return_value=_FakeModel(),
            ),
        ):
            await svc._run_llm_extraction("User: I live in Bengaluru.")

    asyncio.run(_run())
    assert observed == [False]


def test_build_roster_for_llm_is_kv_prefix_stable_across_wake_sleep_and_order() -> None:
    from alberto.agents.butler.master_graph import _build_roster_for_llm

    a = {
        "agent_id": "agt_01A",
        "name": "Calendar Agent",
        "category": "calendar",
        "status": "sleeping",
        "summary": "Events and schedules.",
    }
    b = {
        "agent_id": "agt_01B",
        "name": "Weather Agent",
        "category": "weather",
        "status": "online",
        "summary": "Forecasts.",
    }
    c_off = {
        "agent_id": "agt_01C",
        "name": "Broken Agent",
        "category": "utility",
        "status": "offline",
        "summary": "Unavailable.",
    }
    d_unconf = {
        "agent_id": "agt_01D",
        "name": "Pending Agent",
        "category": "email",
        "status": "unconfigured",
        "summary": "Needs setup.",
    }

    md1, _ = _build_roster_for_llm([b, a, c_off, d_unconf])
    md2, _ = _build_roster_for_llm(
        [{**a, "status": "online"}, {**b, "status": "sleeping"}, c_off, d_unconf]
    )
    assert md1 == md2
    assert "(calendar)" in md1
    assert "(weather)" in md1
    assert "(utility, offline)" in md1
    assert "(email, unconfigured)" in md1


def test_master_graph_synthesize_disables_thinking_for_multi_specialist_merge() -> None:
    import asyncio
    from typing import Any

    from langchain_core.messages import AIMessage, HumanMessage

    from alberto.agents.butler.master_graph import build_master_graph
    from alberto.models.domain.worker import CandidateAgentMeta

    observed_thinking: list[bool] = []

    class _FakeModel:
        def bind_tools(self, _tools: Any) -> _FakeModel:
            return self

        async def ainvoke(self, msgs: Any) -> AIMessage:
            # First call is route_and_plan -> delegate to two bots
            if len(observed_thinking) == 0:
                observed_thinking.append(is_thinking_enabled())
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "tc1",
                            "name": "delegate_to_specialists",
                            "args": {
                                "subtasks": [
                                    {"agent_id": "bot-a", "instruction": "Check A"},
                                    {"agent_id": "bot-b", "instruction": "Check B"},
                                ]
                            },
                        }
                    ],
                )
            # Second call is synthesize -> must run with thinking disabled
            observed_thinking.append(is_thinking_enabled())
            return AIMessage(content="Combined A and B.")

    async def _discover() -> list[CandidateAgentMeta]:
        return [
            CandidateAgentMeta(
                agent_id="bot-a", name="Bot A", category="utility", status="online"
            ),
            CandidateAgentMeta(
                agent_id="bot-b", name="Bot B", category="utility", status="online"
            ),
        ]

    async def _ask(aid: str, _instr: str) -> str:
        return f"Result from {aid}"

    graph = build_master_graph(
        model=_FakeModel(),  # type: ignore[arg-type]
        discover_agents=_discover,
        ask_bot=_ask,
    )
    out = asyncio.run(
        graph.ainvoke({"messages": [HumanMessage(content="Check A and B")]})
    )
    assert out["messages"][-1].content == "Combined A and B."
    assert observed_thinking == [True, False]


def test_mcp_client_manager_read_only_ttl_cache_and_write_invalidation() -> None:
    import asyncio
    from types import SimpleNamespace

    from alberto.models.domain.mcp import DiscoveredMCPTool
    from alberto.worker.mcp_manager import MCPClientManager

    calls: list[tuple[str, dict[str, object]]] = []
    fail_next = {"flag": False}

    class _FakeSession:
        async def call_tool(self, name: str, arguments: dict[str, object]) -> object:
            calls.append((name, dict(arguments)))
            is_err = fail_next["flag"]
            fail_next["flag"] = False
            return SimpleNamespace(
                is_error=is_err,
                content=[SimpleNamespace(text=f"{name}:{len(calls)}")],
            )

    mgr = MCPClientManager(servers=[], read_cache_ttl_sec=60.0)
    mgr._sessions["srv"] = _FakeSession()  # type: ignore[assignment]
    mgr._discovered["get_weather"] = DiscoveredMCPTool(
        server_id="srv",
        tool_name="get_weather",
        description="Read weather",
        input_schema={},
        read_only_hint=True,
    )
    mgr._discovered["set_light"] = DiscoveredMCPTool(
        server_id="srv",
        tool_name="set_light",
        description="Toggle light",
        input_schema={},
        read_only_hint=False,
    )

    async def _run() -> None:
        r1 = await mgr.call_tool("get_weather", {"city": "BLR", "units": "c"})
        r2 = await mgr.call_tool("get_weather", {"units": "c", "city": "BLR"})
        assert r1 == r2 == "get_weather:1"
        assert len(calls) == 1

        # Write tool clears read cache
        await mgr.call_tool("set_light", {"on": True})
        assert len(calls) == 2

        # Tool errors (is_error=True) must never be cached
        fail_next["flag"] = True
        r_err = await mgr.call_tool("get_weather", {"city": "BLR", "units": "c"})
        assert r_err == "get_weather:3"
        r3 = await mgr.call_tool("get_weather", {"city": "BLR", "units": "c"})
        assert r3 == "get_weather:4"
        assert len(calls) == 4

        # Concurrent read completing while a write is in flight must not poison cache
        write_started = asyncio.Event()
        release_write = asyncio.Event()
        orig_call = mgr._sessions["srv"].call_tool

        async def _slow_write(name: str, arguments: dict[str, object]) -> object:
            if name == "set_light":
                write_started.set()
                await release_write.wait()
            return await orig_call(name, arguments)

        mgr._sessions["srv"].call_tool = _slow_write  # type: ignore[method-assign]
        write_task = asyncio.create_task(mgr.call_tool("set_light", {"on": False}))
        await write_started.wait()
        # Read runs while write is mid-flight -> returns result, but write's finally invalidates it
        r_during = await mgr.call_tool("get_weather", {"city": "DEL"})
        assert r_during == "get_weather:5"
        release_write.set()
        await write_task
        # Subsequent read must NOT hit the stale value from during the write
        r_after = await mgr.call_tool("get_weather", {"city": "DEL"})
        assert r_after == "get_weather:7"

    asyncio.run(_run())


def test_read_only_tool_cache_ttl_expiry_lru_eviction_and_disabled() -> None:
    from unittest.mock import patch

    from alberto.worker.tool_cache import ReadOnlyToolCache

    now = [100.0]

    with patch("alberto.worker.tool_cache.time.monotonic", side_effect=lambda: now[0]):
        cache = ReadOnlyToolCache(ttl_sec=10.0, max_entries=2)
        k1 = cache.make_key("t", {"a": 1})
        k2 = cache.make_key("t", {"a": 2})
        k3 = cache.make_key("t", {"a": 3})

        ep = cache.epoch
        cache.set(k1, "v1", expected_epoch=ep)
        cache.set(k2, "v2", expected_epoch=ep)
        # Touch k1 so k2 becomes least-recently-used
        assert cache.get(k1) == "v1"
        cache.set(k3, "v3", expected_epoch=ep)
        assert cache.get(k2) is None
        assert cache.get(k1) == "v1"
        assert cache.get(k3) == "v3"

        # TTL expiry
        now[0] = 111.0
        assert cache.get(k1) is None
        assert cache.get(k3) is None

    # Disabled cache never stores or returns entries
    disabled = ReadOnlyToolCache(ttl_sec=0.0, max_entries=64)
    assert disabled.enabled is False
    dk = disabled.make_key("t", {})
    disabled.set(dk, "v", expected_epoch=disabled.epoch)
    assert disabled.get(dk) is None
