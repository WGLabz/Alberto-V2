"""Process Launcher & Supervisor: port pool, ephemeral tokens, scoped env, hot-reload & backoff."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field

import httpx
import psutil  # type: ignore[import-untyped]
from pydantic import SecretStr

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger, register_secret_for_redaction
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig, LLMProviderType, ModelRuntimeSpec
from alberto.models.domain.mcp import MCPServerConfig, ToolPermission
from alberto.models.domain.worker import AgentRole, WorkerBootBundle, WorkerRuntimeType
from alberto.provisioning.prompts import assemble_three_layer_prompt

logger = get_logger(__name__)

MAX_RESTARTS_CIRCUIT_BREAKER = 5
MAX_BACKOFF_SEC = 16.0

# Minimal host env vars needed for Python subprocesses to run (zero secret bleed)
_SAFE_HOST_ENV_KEYS = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "PROGRAMDATA",
    "COMSPEC",
    "WINDIR",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "LOCALAPPDATA",
    "APPDATA",
    "PYTHONPATH",
)


def compute_backoff_sec(restart_count: int) -> float:
    """Exponential crash backoff: 1s, 2s, 4s, 8s, capped at 16s."""
    if restart_count <= 0:
        return 1.0
    return float(min(MAX_BACKOFF_SEC, 2 ** (restart_count - 1)))


def _is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


class PortPool:
    """Loopback port allocator over [min_port, max_port]."""

    def __init__(self, host: str = "127.0.0.1", min_port: int = 8100, max_port: int = 8199) -> None:
        self._host = host
        self._min_port = min_port
        self._max_port = max_port
        self._allocated: set[int] = set()

    def acquire(self) -> int:
        for port in range(self._min_port, self._max_port + 1):
            if port not in self._allocated and _is_port_free(self._host, port):
                self._allocated.add(port)
                return port
        raise RuntimeError(
            f"No free loopback ports available in {self._min_port}-{self._max_port}"
        )

    def release(self, port: int) -> None:
        self._allocated.discard(port)


@dataclass
class ManagedWorker:
    agent_id: str
    worker_instance_id: str
    port: int
    bearer_token: str
    hub_token: str
    proc: subprocess.Popen[bytes]
    loaded_runtime_version: int
    loaded_prompt_version: int | None
    loaded_manifest_version: int | None
    status: str = "starting"
    restart_count: int = 0
    last_error: str | None = None
    started_monotonic: float = field(default_factory=time.perf_counter)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def _terminate_tree(pid: int, grace_sec: float = 5.0) -> None:
    try:
        root = psutil.Process(pid)
    except psutil.Error:
        return
    targets = [*root.children(recursive=True), root]
    for proc in targets:
        try:
            proc.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(targets, timeout=grace_sec)
    for proc in alive:
        try:
            proc.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=2.0)


def _spawn_subprocess(cmd: list[str], env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603
        cmd,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


class WorkerLauncher:
    """Supervises isolated bot-worker subprocesses with scoped secrets and runtime_state.db."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        vault: CredentialVault | None = None,
        hub_url: str | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._vault = vault or CredentialVault.from_settings(self._settings)
        self._hub_url = hub_url or f"http://127.0.0.1:{self._settings.port}"
        self._ports = PortPool(
            host=self._settings.worker_host,
            min_port=self._settings.worker_port_min,
            max_port=self._settings.worker_port_max,
        )
        self._workers: dict[str, ManagedWorker] = {}
        self._restart_counts: dict[str, int] = {}

    def get_worker(self, agent_id: str) -> ManagedWorker | None:
        return self._workers.get(agent_id)

    def list_workers(self) -> list[ManagedWorker]:
        return list(self._workers.values())

    async def build_boot_bundle(
        self, agent_id: str, port: int
    ) -> tuple[WorkerBootBundle, int, int | None, int | None]:
        """Load agent config + scoped vault secrets and build an immutable WorkerBootBundle."""
        registry_db = self._settings.control_db_path("registry")
        async with open_sqlite(registry_db) as conn:
            async with conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)) as cur:
                agent = await cur.fetchone()
            if agent is None:
                raise KeyError(f"Agent not found in registry.db: {agent_id}")

            runtime_ver = int(agent["active_runtime_version"])
            prompt_ver = (
                int(agent["active_prompt_version"])
                if agent["active_prompt_version"] is not None
                else None
            )

            async with conn.execute(
                "SELECT * FROM agent_runtime_configs WHERE agent_id = ? AND version = ?",
                (agent_id, runtime_ver),
            ) as cur:
                rt = await cur.fetchone()
            if rt is None:
                raise KeyError(f"Runtime config v{runtime_ver} missing for {agent_id}")

            layer2 = ""
            layer3 = ""
            if prompt_ver is not None:
                async with conn.execute(
                    "SELECT layer2_specialist_text, layer3_user_text "
                    "FROM agent_prompt_versions WHERE agent_id = ? AND version = ?",
                    (agent_id, prompt_ver),
                ) as cur:
                    prow = await cur.fetchone()
                if prow is not None:
                    layer2 = str(prow["layer2_specialist_text"] or "")
                    layer3 = str(prow["layer3_user_text"] or "")

            # Resolve primary LLM endpoint
            endpoint_id = str(
                rt["llm_endpoint_id"] or self._settings.default_llm_endpoint_id
            )
            async with conn.execute(
                "SELECT * FROM llm_endpoints WHERE id = ?", (endpoint_id,)
            ) as cur:
                ep_row = await cur.fetchone()

            if ep_row is not None:
                provider_type: LLMProviderType = ep_row["provider_type"]
                base_url = ep_row["base_url"]
                model_name = str(
                    rt["model_name"]
                    or ep_row["default_model"]
                    or self._settings.default_llm_model
                )
            else:
                provider_type = "openai_compatible"
                base_url = self._settings.default_llm_base_url
                model_name = str(rt["model_name"] or self._settings.default_llm_model)

            llm_secret = await self._vault.get_secret("llm_provider", endpoint_id, "LLM_API_KEY")
            if llm_secret is None and endpoint_id == self._settings.default_llm_endpoint_id:
                llm_secret = self._settings.default_llm_api_key.get_secret_value()

            model_params = json.loads(str(rt["model_params_json"] or "{}"))
            primary_cfg = LLMEndpointConfig(
                endpoint_id=endpoint_id,
                provider_type=provider_type,
                model_name=model_name,
                base_url=base_url,
                api_key=SecretStr(llm_secret) if llm_secret else None,
                model_params=model_params,
                read_timeout_sec=float(rt["task_timeout_sec"]),
            )

            # Resolve scoped MCP server & permissions for integration-backed specialists
            mcp_servers: list[MCPServerConfig] = []
            tool_permissions: list[ToolPermission] | None = None
            manifest_ver: int | None = None
            int_id = agent["integration_instance_id"]
            if int_id is not None:
                async with conn.execute(
                    "SELECT * FROM integration_instances WHERE id = ?", (int_id,)
                ) as cur:
                    int_row = await cur.fetchone()
                if int_row is not None:
                    manifest_ver = int(int_row["active_manifest_version"])
                    if int_row["integration_type"] in ("mcp_stdio", "mcp_http"):
                        cfg_data = json.loads(str(int_row["endpoint_config_json"] or "{}"))
                        scoped_secrets = await self._vault.get_owner_secrets(
                            "integration_instance", str(int_id)
                        )
                        merged_env = {**dict(cfg_data.get("env") or {}), **scoped_secrets}
                        cfg_data["env"] = merged_env
                        mcp_servers.append(MCPServerConfig.model_validate(cfg_data))

                async with conn.execute(
                    "SELECT tool_name, enabled, requires_approval, quarantined "
                    "FROM agent_tool_permissions WHERE agent_id = ? ORDER BY tool_name",
                    (agent_id,),
                ) as cur:
                    tool_permissions = [
                        ToolPermission(
                            tool_name=str(r["tool_name"]),
                            enabled=bool(r["enabled"]),
                            requires_approval=bool(r["requires_approval"]),
                            quarantined=bool(r["quarantined"]),
                        )
                        for r in await cur.fetchall()
                    ]

        role: AgentRole = agent["role"]
        rt_type: WorkerRuntimeType = rt["runtime_type"]
        system_prompt = (
            assemble_three_layer_prompt(layer2, layer3)
            if role == "specialist"
            else layer3 or layer2
        )

        bundle = WorkerBootBundle(
            agent_id=agent_id,
            agent_name=str(agent["name"]),
            role=role,
            runtime_type=rt_type,
            summary=str(agent["summary"]),
            system_prompt=system_prompt,
            model_spec=ModelRuntimeSpec(primary=primary_cfg),
            mcp_servers=mcp_servers,
            tool_permissions=tool_permissions,
            max_parallel_delegations=self._settings.max_parallel_delegations,
            task_timeout_sec=int(rt["task_timeout_sec"]),
            max_iterations=int(rt["max_iterations"]),
            checkpoints_db_path=self._settings.bot_checkpoints_db_path(agent_id),
            sessions_db_path=self._settings.bot_sessions_db_path(agent_id),
            worker_host=self._settings.worker_host,
            worker_port=port,
            hub_url=self._hub_url,
        )
        return bundle, runtime_ver, prompt_ver, manifest_ver

    def _build_scoped_env(
        self, bundle: WorkerBootBundle, *, bearer_token: str, hub_token: str
    ) -> dict[str, str]:
        env: dict[str, str] = {}
        for key in _SAFE_HOST_ENV_KEYS:
            val = os.environ.get(key)
            if val is not None:
                env[key] = val
        # Serialize SecretStr values cleanly for child worker process via in-memory env only
        bundle_dict = bundle.model_dump(mode="json")
        primary_key = bundle.model_spec.primary.api_key
        if primary_key is not None:
            bundle_dict["model_spec"]["primary"]["api_key"] = primary_key.get_secret_value()
        env["ALBERTO_WORKER_BUNDLE_JSON"] = json.dumps(bundle_dict)
        env["ALBERTO_WORKER_BEARER_TOKEN"] = bearer_token
        env["ALBERTO_HUB_TOKEN"] = hub_token
        env["ALBERTO_LOG_LEVEL"] = self._settings.log_level
        return env

    async def _upsert_runtime_state(self, worker: ManagedWorker) -> None:
        rt_db = self._settings.control_db_path("runtime_state")
        async with open_sqlite(rt_db) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO worker_instances(
                        agent_id, worker_instance_id, pid, port,
                        loaded_runtime_version, loaded_prompt_version,
                        loaded_manifest_version, status, restart_count,
                        last_heartbeat_at, last_error
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), ?
                    )
                    ON CONFLICT(agent_id) DO UPDATE SET
                        worker_instance_id = excluded.worker_instance_id,
                        pid = excluded.pid,
                        port = excluded.port,
                        loaded_runtime_version = excluded.loaded_runtime_version,
                        loaded_prompt_version = excluded.loaded_prompt_version,
                        loaded_manifest_version = excluded.loaded_manifest_version,
                        status = excluded.status,
                        restart_count = excluded.restart_count,
                        last_heartbeat_at = excluded.last_heartbeat_at,
                        last_error = excluded.last_error
                    """,
                    (
                        worker.agent_id,
                        worker.worker_instance_id,
                        worker.proc.pid if worker.status not in ("offline", "crashed") else None,
                        worker.port if worker.status not in ("offline", "crashed") else None,
                        worker.loaded_runtime_version,
                        worker.loaded_prompt_version,
                        worker.loaded_manifest_version,
                        worker.status,
                        worker.restart_count,
                        worker.last_error,
                    ),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def _wait_for_worker_ready(
        self, worker: ManagedWorker, timeout_sec: float = 20.0
    ) -> None:
        deadline = time.perf_counter() + timeout_sec
        url = f"{worker.base_url}/health"
        async with httpx.AsyncClient() as client:
            while time.perf_counter() < deadline:
                if worker.proc.poll() is not None:
                    err = (
                        worker.proc.stderr.read().decode("utf-8", errors="replace")
                        if worker.proc.stderr
                        else ""
                    )
                    worker.status = "crashed"
                    worker.last_error = err[:500]
                    await self._upsert_runtime_state(worker)
                    raise RuntimeError(
                        f"Worker {worker.agent_id} exited during startup "
                        f"(code={worker.proc.returncode}): {err}"
                    )
                try:
                    resp = await client.get(url, timeout=1.0)
                    if resp.status_code == 200 and resp.json().get("runtime_ready") is True:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.1)
        raise TimeoutError(f"Worker {worker.agent_id} failed to become ready in {timeout_sec}s")

    async def start_worker(
        self,
        agent_id: str,
        *,
        wait_ready: bool = True,
        ready_timeout_sec: float = 20.0,
    ) -> ManagedWorker:
        """Allocate port + ephemeral 256-bit tokens and spawn an isolated worker process."""
        if agent_id in self._workers and self._workers[agent_id].proc.poll() is None:
            return self._workers[agent_id]

        port = self._ports.acquire()
        bearer_token = secrets.token_urlsafe(32)
        hub_token = secrets.token_urlsafe(32)
        register_secret_for_redaction(bearer_token)
        register_secret_for_redaction(hub_token)

        try:
            bundle, rt_ver, pr_ver, mf_ver = await self.build_boot_bundle(agent_id, port)
            env = self._build_scoped_env(
                bundle, bearer_token=bearer_token, hub_token=hub_token
            )
            proc = _spawn_subprocess([sys.executable, "-m", "alberto.worker"], env)
            worker = ManagedWorker(
                agent_id=agent_id,
                worker_instance_id=new_ulid("wrk"),
                port=port,
                bearer_token=bearer_token,
                hub_token=hub_token,
                proc=proc,
                loaded_runtime_version=rt_ver,
                loaded_prompt_version=pr_ver,
                loaded_manifest_version=mf_ver,
                status="starting",
                restart_count=self._restart_counts.get(agent_id, 0),
            )
            self._workers[agent_id] = worker
            await self._upsert_runtime_state(worker)

            if wait_ready:
                await self._wait_for_worker_ready(worker, timeout_sec=ready_timeout_sec)
                worker.status = "online"
                await self._upsert_runtime_state(worker)
            return worker
        except Exception:
            self._workers.pop(agent_id, None)
            self._ports.release(port)
            raise

    async def stop_worker(self, agent_id: str, *, grace_sec: float = 5.0) -> None:
        """Gracefully stop a single worker process without affecting siblings."""
        worker = self._workers.pop(agent_id, None)
        if worker is None:
            return
        worker.status = "stopping"
        await self._upsert_runtime_state(worker)
        await asyncio.to_thread(_terminate_tree, worker.proc.pid, grace_sec)
        self._ports.release(worker.port)
        worker.status = "offline"
        await self._upsert_runtime_state(worker)

    async def hot_reload_worker(
        self, agent_id: str, *, ready_timeout_sec: float = 20.0
    ) -> ManagedWorker:
        """Restart only agent_id with fresh config & tokens; sibling workers stay untouched."""
        await self.stop_worker(agent_id)
        return await self.start_worker(
            agent_id, wait_ready=True, ready_timeout_sec=ready_timeout_sec
        )

    async def supervise_once(self, *, sleep_backoff: bool = True) -> dict[str, str]:
        """Inspect all managed workers; restart crashed workers with exponential backoff."""
        actions: dict[str, str] = {}
        for agent_id, worker in list(self._workers.items()):
            if worker.proc.poll() is None:
                continue
            self._ports.release(worker.port)
            restarts = self._restart_counts.get(agent_id, 0) + 1
            self._restart_counts[agent_id] = restarts
            worker.restart_count = restarts
            worker.status = "crashed"
            worker.last_error = f"Exited unexpectedly with code {worker.proc.returncode}"
            await self._upsert_runtime_state(worker)
            self._workers.pop(agent_id, None)

            if restarts >= MAX_RESTARTS_CIRCUIT_BREAKER:
                worker.status = "offline"
                worker.last_error = "Circuit breaker tripped after 5 crashes"
                await self._upsert_runtime_state(worker)
                actions[agent_id] = "circuit_breaker_offline"
                continue

            delay = compute_backoff_sec(restarts)
            if sleep_backoff:
                await asyncio.sleep(delay)
            await self.start_worker(agent_id, wait_ready=True)
            actions[agent_id] = f"restarted_after_{delay}s"
        return actions

    async def stop_all(self) -> None:
        """Stop all managed worker processes cleanly."""
        for agent_id in list(self._workers.keys()):
            await self.stop_worker(agent_id)
