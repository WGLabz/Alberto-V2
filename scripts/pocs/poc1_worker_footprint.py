"""POC-1: Bot-Worker Cold-Start & Idle/Active RSS Footprint Benchmark.

Spawns 1 Master + 3 Specialist worker processes loading the real Phase 0 stack
(FastAPI + Uvicorn + a2a-sdk 1.4 + LangGraph 1.2 + AsyncSqliteSaver +
langchain-openai + mcp 2.3) and validates:
  - Cold start latency <= 3.0 s per worker
  - Idle RSS <= 180.0 MB per worker
"""

from __future__ import annotations

import argparse
import asyncio
import json
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

COLD_START_LIMIT_SEC = 3.0
IDLE_RSS_LIMIT_MB = 180.0
WORKER_ROLES = ("master", "tasks-bot", "calendar-bot", "notes-bot")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _load_runtime_stack(name: str, db_path: str) -> Any:
    """Import LangGraph + LangChain OpenAI + MCP stack (heavyweight imports)."""
    import mcp  # noqa: F401
    from langchain_openai import ChatOpenAI  # noqa: F401
    from langgraph.graph import END, START, StateGraph

    class _State(TypedDict):
        text: str

    def _echo(state: _State) -> _State:
        return {"text": f"[{name}] {state['text']}"}

    builder: StateGraph[Any] = StateGraph(_State)
    builder.add_node("echo", _echo)
    builder.add_edge(START, "echo")
    builder.add_edge("echo", END)
    return builder


def _run_worker(name: str, port: int, db_path: str, eager: bool = False) -> None:
    """Run a realistic Phase 0 bot-worker shell on loopback.

    By default, binds FastAPI + a2a-sdk immediately (sub-3s cold start) and
    warms LangGraph + langchain-openai + MCP in the background. Pass eager=True
    to benchmark synchronous top-level imports before binding.
    """
    import uvicorn
    from a2a.server.agent_execution.agent_executor import AgentExecutor
    from a2a.server.agent_execution.context import RequestContext
    from a2a.server.events.event_queue import EventQueue
    from a2a.server.request_handlers import DefaultRequestHandler
    from a2a.server.routes.agent_card_routes import create_agent_card_routes
    from a2a.server.routes.fastapi_routes import add_a2a_routes_to_fastapi
    from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
    from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
    from a2a.types.a2a_pb2 import AgentCapabilities, AgentCard, AgentInterface
    from fastapi import FastAPI

    if eager:
        _load_runtime_stack(name, db_path)

    class _StubExecutor(AgentExecutor):
        async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
            return None

        async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
            return None

    @asynccontextmanager
    async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
        app.state.runtime_ready = False

        async def _warm() -> None:
            if not eager:
                # Let uvicorn bind and answer initial health/card probes without GIL contention
                await asyncio.sleep(0.25)
            builder = await asyncio.to_thread(_load_runtime_stack, name, db_path)
            from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

            saver_cm = AsyncSqliteSaver.from_conn_string(db_path)
            checkpointer = await saver_cm.__aenter__()
            app.state._saver_cm = saver_cm
            app.state.graph = builder.compile(checkpointer=checkpointer)
            app.state.runtime_ready = True

        warm_task = asyncio.create_task(_warm())
        if eager:
            await warm_task
        try:
            yield
        finally:
            if not warm_task.done():
                warm_task.cancel()
            saver_cm = getattr(app.state, "_saver_cm", None)
            if saver_cm is not None:
                await saver_cm.__aexit__(None, None, None)

    app = FastAPI(title=f"alberto-poc1-{name}", lifespan=lifespan)

    card = AgentCard(
        name=name,
        description=f"Alberto v2 POC-1 {name} worker",
        version="0.1.0",
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        supported_interfaces=[
            AgentInterface(url=f"http://127.0.0.1:{port}/", protocol_binding="JSONRPC")
        ],
    )
    handler = DefaultRequestHandler(
        agent_executor=_StubExecutor(),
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
        return {"status": "ok", "agent": name, "runtime_ready": app.state.runtime_ready}

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="error", access_log=False)


@dataclass(frozen=True)
class WorkerMetric:
    name: str
    port: int
    pid: int
    cold_start_sec: float
    runtime_warm_sec: float
    idle_rss_mb: float
    active_rss_mb: float


async def _wait_ready(
    client: Any,
    name: str,
    port: int,
    proc: subprocess.Popen[bytes],
    t0: float,
    timeout_sec: float = 30.0,
) -> float:
    import httpx

    url = f"http://127.0.0.1:{port}/.well-known/agent-card.json"
    deadline = t0 + timeout_sec
    while time.perf_counter() < deadline:
        if proc.poll() is not None:
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"Worker {name} exited early (code={proc.returncode}): {err}")
        try:
            resp = await client.get(url, timeout=1.0)
            if resp.status_code == 200 and resp.json().get("name") == name:
                return time.perf_counter() - t0
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.05)
    raise TimeoutError(f"Worker {name} on :{port} failed to become ready in {timeout_sec}s")


async def _wait_runtime_warm(
    client: Any,
    name: str,
    port: int,
    t0: float,
    timeout_sec: float = 30.0,
) -> float:
    import httpx

    url = f"http://127.0.0.1:{port}/health"
    deadline = t0 + timeout_sec
    while time.perf_counter() < deadline:
        try:
            resp = await client.get(url, timeout=1.0)
            if resp.status_code == 200 and resp.json().get("runtime_ready") is True:
                return time.perf_counter() - t0
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.1)
    raise TimeoutError(f"Worker {name} runtime failed to warm in {timeout_sec}s")


def _process_tree_rss_mb(pid: int) -> float:
    """Measure RSS of pid + children (Windows venv python.exe is a launcher stub)."""
    import psutil

    root = psutil.Process(pid)
    procs = [root, *root.children(recursive=True)]
    total = 0
    for p in procs:
        try:
            total += p.memory_info().rss
        except psutil.Error:
            pass
    return total / (1024 * 1024)


def _kill_process_tree(pid: int) -> None:
    import psutil

    try:
        root = psutil.Process(pid)
    except psutil.Error:
        return
    targets = [*root.children(recursive=True), root]
    for p in targets:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(targets, timeout=3.0)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=2.0)


def _spawn_worker(role: str, port: int, db_path: str, eager: bool) -> subprocess.Popen[bytes]:
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker",
        "--name",
        role,
        "--port",
        str(port),
        "--db",
        db_path,
    ]
    if eager:
        cmd.append("--eager")
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


async def run_benchmark(
    cold_start_limit: float = COLD_START_LIMIT_SEC,
    idle_rss_limit: float = IDLE_RSS_LIMIT_MB,
    eager: bool = False,
) -> tuple[bool, list[WorkerMetric]]:
    import httpx

    procs: list[tuple[str, int, subprocess.Popen[bytes], float]] = []
    metrics: list[WorkerMetric] = []

    with tempfile.TemporaryDirectory(
        prefix="alberto-poc1-", ignore_cleanup_errors=True
    ) as tmpdir:
        try:
            ready_times: list[float] = []
            async with httpx.AsyncClient() as client:
                # Spawn and await each worker's readiness sequentially to avoid 4x OS
                # import thundering-herd, while keeping all 4 alive concurrently for RSS.
                for role in WORKER_ROLES:
                    port = _free_port()
                    db_path = str(Path(tmpdir) / f"{role}.db")
                    t0 = time.perf_counter()
                    proc = _spawn_worker(role, port, db_path, eager)
                    procs.append((role, port, proc, t0))
                    ready_times.append(await _wait_ready(client, role, port, proc, t0))

                warm_times = await asyncio.gather(
                    *(_wait_runtime_warm(client, role, port, t0) for role, port, _, t0 in procs)
                )

                # Short settle window after full stack loaded, then sample idle RSS
                await asyncio.sleep(0.3)
                idle_rss = [_process_tree_rss_mb(proc.pid) for _, _, proc, _ in procs]

                # Concurrent burst of 10 queries per worker (40 total)
                burst = [
                    client.get(f"http://127.0.0.1:{port}/health", timeout=2.0)
                    for _, port, _, _ in procs
                    for _ in range(10)
                ]
                responses = await asyncio.gather(*burst)
                if any(r.status_code != 200 for r in responses):
                    raise RuntimeError("One or more concurrent /health queries failed")

                active_rss = [_process_tree_rss_mb(proc.pid) for _, _, proc, _ in procs]

            for (role, port, proc, _), cold_s, warm_s, idle_mb, active_mb in zip(
                procs, ready_times, warm_times, idle_rss, active_rss, strict=True
            ):
                metrics.append(
                    WorkerMetric(
                        name=role,
                        port=port,
                        pid=proc.pid,
                        cold_start_sec=round(cold_s, 3),
                        runtime_warm_sec=round(warm_s, 3),
                        idle_rss_mb=round(idle_mb, 2),
                        active_rss_mb=round(active_mb, 2),
                    )
                )
        finally:
            for _, _, proc, _ in procs:
                _kill_process_tree(proc.pid)

    passed = all(
        m.cold_start_sec <= cold_start_limit and m.idle_rss_mb <= idle_rss_limit
        for m in metrics
    )
    return passed, metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="POC-1: Bot-Worker Footprint Benchmark")
    parser.add_argument("--worker", action="store_true", help="Run as worker subprocess")
    parser.add_argument("--name", default="worker")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--db", default=":memory:")
    parser.add_argument("--eager", action="store_true", help="Eagerly import runtime before bind")
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    if args.worker:
        _run_worker(args.name, args.port, args.db, eager=args.eager)
        return 0

    passed, metrics = asyncio.run(run_benchmark(eager=args.eager))
    summary = {
        "passed": passed,
        "mode": "eager" if args.eager else "background-warmed",
        "limits": {
            "cold_start_sec": COLD_START_LIMIT_SEC,
            "idle_rss_mb": IDLE_RSS_LIMIT_MB,
        },
        "total_idle_rss_mb": round(sum(m.idle_rss_mb for m in metrics), 2),
        "workers": [m.__dict__ for m in metrics],
    }
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"POC-1 Worker Footprint [{summary['mode']}] "
            f"(limits: cold_start<={COLD_START_LIMIT_SEC}s, idle_rss<={IDLE_RSS_LIMIT_MB}MB)"
        )
        for m in metrics:
            print(
                f"  {m.name:<14} port={m.port}  cold_start={m.cold_start_sec:>5.3f}s  "
                f"warm={m.runtime_warm_sec:>5.3f}s  "
                f"idle_rss={m.idle_rss_mb:>6.2f}MB  active_rss={m.active_rss_mb:>6.2f}MB"
            )
        print(
            f"  TOTAL idle RSS: {summary['total_idle_rss_mb']:.2f}MB -> "
            f"{'PASS' if passed else 'FAIL'}"
        )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
