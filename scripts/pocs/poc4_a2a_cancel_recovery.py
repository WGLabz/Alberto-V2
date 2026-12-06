"""POC-4: A2A 1.4 CancelTask & AsyncSqliteSaver SIGKILL Checkpoint Recovery.

Validates:
  1. a2a-sdk 1.4.0 mid-stream CancelTask transitions an active streaming task to
     TASK_STATE_CANCELED cleanly.
  2. Hard-killing (SIGKILL / TerminateProcess) a worker while:
       - Task A is paused at LangGraph interrupt() (HITL gate)
       - Task B is mid-flight ('running' in sessions.db)
     and restarting the worker against the same checkpoints.db & sessions.db:
       - Marks Task B as 'interrupted_by_restart' on boot (no duplicate run)
       - Resumes Task A via Command(resume={"approved": True}) cleanly
       - Executes the guarded side-effect tool exactly once (0 duplicates)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, TypedDict

import httpx


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _init_sessions_db(sessions_db: str) -> None:
    conn = sqlite3.connect(sessions_db)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS task_runs (
                thread_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                tool_exec_count INTEGER NOT NULL DEFAULT 0,
                result TEXT
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def _recover_inflight_tasks(sessions_db: str) -> int:
    """Mark mid-flight 'running' tasks as 'interrupted_by_restart' on worker boot."""
    conn = sqlite3.connect(sessions_db)
    try:
        cur = conn.execute(
            "UPDATE task_runs SET status = 'interrupted_by_restart' WHERE status = 'running'"
        )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def _run_worker(port: int, checkpoints_db: str, sessions_db: str) -> None:
    import uvicorn
    from a2a.server.agent_execution.agent_executor import AgentExecutor
    from a2a.server.agent_execution.context import RequestContext
    from a2a.server.events.event_queue import EventQueue
    from a2a.server.request_handlers import DefaultRequestHandler
    from a2a.server.routes.agent_card_routes import create_agent_card_routes
    from a2a.server.routes.fastapi_routes import add_a2a_routes_to_fastapi
    from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
    from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
    from a2a.server.tasks.task_updater import TaskUpdater
    from a2a.types.a2a_pb2 import (
        AgentCapabilities,
        AgentCard,
        AgentInterface,
        Part,
        Task,
        TaskState,
        TaskStatus,
    )
    from fastapi import FastAPI
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt

    _init_sessions_db(sessions_db)
    recovered_count = _recover_inflight_tasks(sessions_db)

    class _HitlState(TypedDict):
        thread_id: str
        action: str
        approved: bool
        output: str

    def _approval_gate(state: _HitlState) -> dict[str, Any]:
        decision = interrupt({"action": state["action"], "thread_id": state["thread_id"]})
        return {"approved": bool(decision.get("approved", False))}

    def _commit_tool(state: _HitlState) -> dict[str, Any]:
        if not state.get("approved"):
            return {"output": "denied"}
        conn = sqlite3.connect(sessions_db)
        try:
            conn.execute(
                """
                UPDATE task_runs
                SET status = 'completed',
                    tool_exec_count = tool_exec_count + 1,
                    result = 'deleted:t_42'
                WHERE thread_id = ?
                """,
                (state["thread_id"],),
            )
            conn.commit()
        finally:
            conn.close()
        return {"output": "deleted:t_42"}

    cancel_events: dict[str, asyncio.Event] = {}

    class _Poc4Executor(AgentExecutor):
        async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
            task_id = context.task_id or "t_unknown"
            context_id = context.context_id or "c_unknown"
            updater = TaskUpdater(event_queue, task_id=task_id, context_id=context_id)
            cancel_ev = asyncio.Event()
            cancel_events[task_id] = cancel_ev

            text = context.get_user_input().strip()
            await event_queue.enqueue_event(
                Task(
                    id=task_id,
                    context_id=context_id,
                    status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
                )
            )
            await updater.start_work(
                message=updater.new_agent_message([Part(text=f"started:{text}")])
            )
            try:
                if text == "slow_stream":
                    for step in range(50):
                        if cancel_ev.is_set():
                            await updater.cancel()
                            return
                        await updater.start_work(
                            message=updater.new_agent_message([Part(text=f"chunk:{step}")])
                        )
                        try:
                            await asyncio.wait_for(cancel_ev.wait(), timeout=0.1)
                            await updater.cancel()
                            return
                        except TimeoutError:
                            pass
                    await updater.complete(
                        message=updater.new_agent_message([Part(text="done")])
                    )
                else:
                    await updater.complete(
                        message=updater.new_agent_message([Part(text=f"echo:{text}")])
                    )
            finally:
                cancel_events.pop(task_id, None)

        async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
            task_id = context.task_id or "t_unknown"
            context_id = context.context_id or "c_unknown"
            ev = cancel_events.get(task_id)
            if ev is not None:
                ev.set()
            updater = TaskUpdater(event_queue, task_id=task_id, context_id=context_id)
            await updater.cancel()

    @asynccontextmanager
    async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
        builder: StateGraph[Any] = StateGraph(_HitlState)
        builder.add_node("approval_gate", _approval_gate)
        builder.add_node("commit_tool", _commit_tool)
        builder.add_edge(START, "approval_gate")
        builder.add_edge("approval_gate", "commit_tool")
        builder.add_edge("commit_tool", END)

        async with AsyncSqliteSaver.from_conn_string(checkpoints_db) as checkpointer:
            app.state.graph = builder.compile(checkpointer=checkpointer)
            app.state.recovered_on_boot = recovered_count
            yield

    app = FastAPI(title="alberto-poc4-worker", lifespan=lifespan)

    card = AgentCard(
        name="poc4-worker",
        description="Alberto v2 POC-4 cancel & crash-recovery worker",
        version="0.1.0",
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        supported_interfaces=[
            AgentInterface(url=f"http://127.0.0.1:{port}/", protocol_binding="JSONRPC")
        ],
    )
    handler = DefaultRequestHandler(
        agent_executor=_Poc4Executor(),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(card),
        jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url="/"),
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "recovered_on_boot": app.state.recovered_on_boot}

    @app.post("/poc/start-interrupt/{thread_id}")
    async def start_interrupt(thread_id: str) -> dict[str, Any]:
        conn = sqlite3.connect(sessions_db)
        try:
            conn.execute(
                "INSERT OR REPLACE INTO task_runs(thread_id, status, tool_exec_count) "
                "VALUES (?, 'input_required', 0)",
                (thread_id,),
            )
            conn.commit()
        finally:
            conn.close()
        cfg = {"configurable": {"thread_id": thread_id}}
        result = await app.state.graph.ainvoke(
            {
                "thread_id": thread_id,
                "action": "delete_task:t_42",
                "approved": False,
                "output": "",
            },
            config=cfg,
        )
        state = await app.state.graph.aget_state(cfg)
        return {
            "paused": bool(state.next),
            "next": list(state.next),
            "interrupts": [str(i.value) for t in state.tasks for i in t.interrupts],
            "result_keys": sorted(result.keys()),
        }

    @app.post("/poc/start-midflight/{thread_id}")
    async def start_midflight(thread_id: str) -> dict[str, Any]:
        conn = sqlite3.connect(sessions_db)
        try:
            conn.execute(
                "INSERT OR REPLACE INTO task_runs(thread_id, status, tool_exec_count) "
                "VALUES (?, 'running', 0)",
                (thread_id,),
            )
            conn.commit()
        finally:
            conn.close()
        return {"status": "running", "thread_id": thread_id}

    @app.post("/poc/resume/{thread_id}")
    async def resume_interrupt(thread_id: str) -> dict[str, Any]:
        cfg = {"configurable": {"thread_id": thread_id}}
        state_before = await app.state.graph.aget_state(cfg)
        resumed = await app.state.graph.ainvoke(
            Command(resume={"approved": True}),
            config=cfg,
        )
        return {
            "was_paused": bool(state_before.next),
            "output": resumed.get("output"),
            "approved": resumed.get("approved"),
        }

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="error", access_log=False)


def _spawn_worker(port: int, checkpoints_db: str, sessions_db: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--worker",
            "--port",
            str(port),
            "--checkpoints-db",
            checkpoints_db,
            "--sessions-db",
            sessions_db,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def _kill_process_tree(pid: int) -> None:
    import psutil

    try:
        root = psutil.Process(pid)
    except psutil.Error:
        return
    targets = [*root.children(recursive=True), root]
    for p in targets:
        try:
            p.kill()  # Hard kill (SIGKILL on POSIX, TerminateProcess on Windows)
        except psutil.Error:
            pass
    psutil.wait_procs(targets, timeout=3.0)


async def _wait_health(
    client: httpx.AsyncClient,
    port: int,
    proc: subprocess.Popen[bytes],
    timeout_sec: float = 20.0,
) -> dict[str, Any]:
    deadline = time.perf_counter() + timeout_sec
    while time.perf_counter() < deadline:
        if proc.poll() is not None:
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"POC-4 worker exited early (code={proc.returncode}): {err}")
        try:
            r = await client.get(f"http://127.0.0.1:{port}/health", timeout=1.0)
            if r.status_code == 200:
                return dict(r.json())
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.05)
    raise TimeoutError(f"POC-4 worker on :{port} did not become healthy in {timeout_sec}s")


@dataclass(frozen=True)
class Poc4Result:
    passed: bool
    a2a_cancel_state: str
    recovered_on_boot: int
    midflight_status_after_restart: str
    interrupt_resumed_output: str
    tool_exec_count: int


async def run_poc4() -> Poc4Result:
    with tempfile.TemporaryDirectory(
        prefix="alberto-poc4-", ignore_cleanup_errors=True
    ) as tmpdir:
        checkpoints_db = str(Path(tmpdir) / "checkpoints.db")
        sessions_db = str(Path(tmpdir) / "sessions.db")
        port1 = _free_port()
        proc1 = _spawn_worker(port1, checkpoints_db, sessions_db)
        proc2: subprocess.Popen[bytes] | None = None

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                await _wait_health(client, port1, proc1)

                # --- 1. A2A 1.4 mid-stream CancelTask ---
                send_payload = {
                    "jsonrpc": "2.0",
                    "id": "req-stream-1",
                    "method": "SendStreamingMessage",
                    "params": {
                        "message": {
                            "messageId": "msg-1",
                            "role": "ROLE_USER",
                            "parts": [{"text": "slow_stream"}],
                        }
                    },
                }
                a2a_headers = {"A2A-Version": "1.0"}
                task_id = ""
                seen_events: list[str] = []
                async with client.stream(
                    "POST",
                    f"http://127.0.0.1:{port1}/",
                    json=send_payload,
                    headers=a2a_headers,
                ) as stream_resp:
                    stream_resp.raise_for_status()
                    async for line in stream_resp.aiter_lines():
                        if not line.strip():
                            continue
                        seen_events.append(line)
                        raw_json = line[5:].strip() if line.startswith("data:") else line.strip()
                        try:
                            evt = json.loads(raw_json)
                        except json.JSONDecodeError:
                            continue
                        result_obj = evt.get("result", {})
                        su = (
                            result_obj.get("statusUpdate")
                            or result_obj.get("status_update")
                            or result_obj.get("task")
                            or {}
                        )
                        tid = su.get("taskId") or su.get("task_id") or su.get("id")
                        if tid:
                            task_id = str(tid)
                            break

                if not task_id:
                    raise RuntimeError(
                        f"Did not receive taskId from SendStreamingMessage stream; "
                        f"seen={seen_events[:3]}"
                    )

                cancel_resp = await client.post(
                    f"http://127.0.0.1:{port1}/",
                    headers=a2a_headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": "req-cancel-1",
                        "method": "CancelTask",
                        "params": {"id": task_id},
                    },
                )
                cancel_resp.raise_for_status()
                cancel_json = cancel_resp.json()
                cancel_state = str(
                    cancel_json.get("result", {}).get("status", {}).get("state", "")
                )

                # --- 2. Trigger HITL interrupt() + mid-flight running task ---
                intr = await client.post(f"http://127.0.0.1:{port1}/poc/start-interrupt/thr_hitl")
                intr.raise_for_status()
                if not intr.json().get("paused"):
                    raise RuntimeError(f"Expected interrupt pause, got: {intr.json()}")

                mid = await client.post(f"http://127.0.0.1:{port1}/poc/start-midflight/thr_crash")
                mid.raise_for_status()

            # --- 3. Hard SIGKILL / TerminateProcess ---
            _kill_process_tree(proc1.pid)
            await asyncio.sleep(0.2)

            # --- 4. Restart fresh worker on same checkpoints.db & sessions.db ---
            port2 = _free_port()
            proc2 = _spawn_worker(port2, checkpoints_db, sessions_db)
            async with httpx.AsyncClient(timeout=15.0) as client:
                health2 = await _wait_health(client, port2, proc2)
                recovered_on_boot = int(health2.get("recovered_on_boot", 0))

                # Resume paused interrupt() checkpoint via Command(resume=...)
                resumed = await client.post(f"http://127.0.0.1:{port2}/poc/resume/thr_hitl")
                resumed.raise_for_status()
                resumed_json = resumed.json()

            # Inspect persisted sessions.db directly
            conn = sqlite3.connect(sessions_db)
            try:
                rows = dict(
                    conn.execute("SELECT thread_id, status FROM task_runs").fetchall()
                )
                exec_count = int(
                    conn.execute(
                        "SELECT tool_exec_count FROM task_runs WHERE thread_id = 'thr_hitl'"
                    ).fetchone()[0]
                )
            finally:
                conn.close()

            midflight_status = str(rows.get("thr_crash", ""))
            resumed_output = str(resumed_json.get("output", ""))
            passed = (
                cancel_state == "TASK_STATE_CANCELED"
                and recovered_on_boot == 1
                and midflight_status == "interrupted_by_restart"
                and resumed_json.get("was_paused") is True
                and resumed_output == "deleted:t_42"
                and exec_count == 1
            )
            return Poc4Result(
                passed=passed,
                a2a_cancel_state=cancel_state,
                recovered_on_boot=recovered_on_boot,
                midflight_status_after_restart=midflight_status,
                interrupt_resumed_output=resumed_output,
                tool_exec_count=exec_count,
            )
        finally:
            _kill_process_tree(proc1.pid)
            if proc2 is not None:
                _kill_process_tree(proc2.pid)


def main() -> int:
    parser = argparse.ArgumentParser(description="POC-4: A2A Cancel & SIGKILL Recovery")
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--port", type=int, default=8104)
    parser.add_argument("--checkpoints-db", default=":memory:")
    parser.add_argument("--sessions-db", default=":memory:")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.worker:
        _run_worker(args.port, args.checkpoints_db, args.sessions_db)
        return 0

    result = asyncio.run(run_poc4())
    if args.json:
        print(json.dumps(asdict(result), indent=2))
    else:
        print("POC-4 A2A Cancel & SIGKILL Checkpoint Recovery")
        print(f"  A2A CancelTask state   : {result.a2a_cancel_state}")
        print(f"  Recovered on boot      : {result.recovered_on_boot}")
        print(f"  Mid-flight post-SIGKILL: {result.midflight_status_after_restart}")
        print(f"  Interrupt resumed out  : {result.interrupt_resumed_output}")
        print(f"  Side-effect exec count : {result.tool_exec_count}")
        print(f"  RESULT                 : {'PASS' if result.passed else 'FAIL'}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
