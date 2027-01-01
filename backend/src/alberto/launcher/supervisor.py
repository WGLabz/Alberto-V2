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
from pathlib import Path

import httpx
import psutil  # type: ignore[import-untyped]
from pydantic import SecretStr

from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings, get_settings
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger, register_secret_for_redaction
from alberto.core.vault import CredentialVault
from alberto.launcher.priv_broker import BrokerProcessHandle, broker_rpc
from alberto.models.domain.llm import LLMEndpointConfig, LLMProviderType, ModelRuntimeSpec
from alberto.models.domain.mcp import MCPServerConfig, ToolPermission
from alberto.models.domain.worker import AgentRole, WorkerBootBundle, WorkerRuntimeType
from alberto.provisioning.catalog import get_provider_preset, resolve_secret_placeholders
from alberto.provisioning.oauth import OAuth2PKCEService, OAuthProviderEndpoints
from alberto.provisioning.prompts import assemble_three_layer_prompt
from alberto.stores.control import upsert_worker_instance
from alberto.stores.registry import fetch_agent_boot_records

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
    "TZ",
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
    proc: subprocess.Popen[bytes] | BrokerProcessHandle
    loaded_runtime_version: int
    loaded_prompt_version: int | None
    loaded_manifest_version: int | None
    status: str = "starting"
    restart_count: int = 0
    last_error: str | None = None
    stderr_log_path: Path | None = None
    started_monotonic: float = field(default_factory=time.perf_counter)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def _builtin_browser_mcp_config(data_dir: Path) -> MCPServerConfig | None:
    mcp_script = Path(__file__).resolve().parents[3] / "mcps" / "browser-mcp" / "server.py"
    if not mcp_script.is_file():
        return None
    profile_dir = (data_dir / "bots" / "browser-agent" / "profile").resolve()
    return MCPServerConfig(
        server_id="browser-mcp",
        transport="stdio",
        command=sys.executable,
        args=[str(mcp_script), "--profile-dir", str(profile_dir)],
    )


def _builtin_memory_mcp_config(
    data_dir: Path, *, hub_url: str | None = None
) -> MCPServerConfig | None:
    mcp_script = Path(__file__).resolve().parents[3] / "mcps" / "memory-mcp" / "server.py"
    if not mcp_script.is_file():
        return None
    args = [str(mcp_script), "--data-dir", str(data_dir.resolve())]
    if hub_url:
        args.extend(["--hub-url", hub_url])
    return MCPServerConfig(
        server_id="memory-mcp",
        transport="stdio",
        command=sys.executable,
        args=args,
    )


def _builtin_admin_mcp_config(
    data_dir: Path, *, hub_url: str | None = None
) -> MCPServerConfig | None:
    mcp_script = Path(__file__).resolve().parents[3] / "mcps" / "admin-mcp" / "server.py"
    if not mcp_script.is_file():
        return None
    args = [str(mcp_script), "--data-dir", str(data_dir.resolve())]
    if hub_url:
        args.extend(["--hub-url", hub_url])
    return MCPServerConfig(
        server_id="admin-mcp",
        transport="stdio",
        command=sys.executable,
        args=args,
    )


def _builtin_clock_mcp_config(*, hub_url: str | None = None) -> MCPServerConfig | None:
    mcp_script = Path(__file__).resolve().parents[3] / "mcps" / "clock-mcp" / "server.py"
    if not mcp_script.is_file():
        return None
    args = [str(mcp_script)]
    if hub_url:
        args.extend(["--hub-url", hub_url])
    return MCPServerConfig(
        server_id="clock-mcp",
        transport="stdio",
        command=sys.executable,
        args=args,
    )


def _builtin_helpers_mcp_config(data_dir: Path) -> MCPServerConfig | None:
    mcp_script = Path(__file__).resolve().parents[3] / "mcps" / "helpers-mcp" / "server.py"
    if not mcp_script.is_file():
        return None
    return MCPServerConfig(
        server_id="helpers-mcp",
        transport="stdio",
        command=sys.executable,
        args=[str(mcp_script), "--data-dir", str(data_dir.resolve())],
    )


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


def _spawn_subprocess(
    cmd: list[str],
    env: dict[str, str],
    stderr_log_path: Path | None = None,
) -> subprocess.Popen[bytes]:
    # Never use stderr=subprocess.PIPE without a continuous reader (deadlocks at 4KB on Windows).
    if stderr_log_path is not None:
        stderr_log_path.parent.mkdir(parents=True, exist_ok=True)
        with stderr_log_path.open("wb") as err_fh:
            return subprocess.Popen(  # noqa: S603
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=err_fh,
            )
    return subprocess.Popen(  # noqa: S603
        cmd,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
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
        records = await fetch_agent_boot_records(
            registry_db, agent_id, self._settings.default_llm_endpoint_id
        )
        if records is None:
            raise KeyError(f"Agent not found in registry.db: {agent_id}")

        agent = records["agent"]
        rt = records["runtime"]
        runtime_ver: int = records["runtime_ver"]
        prompt_ver: int | None = records["prompt_ver"]
        prow = records["prompt"]
        layer2 = str(prow["layer2_specialist_text"] or "") if prow is not None else ""
        layer3 = str(prow["layer3_user_text"] or "") if prow is not None else ""

        endpoint_id: str = records["endpoint_id"]
        ep_row = records["endpoint"]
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

        mcp_servers: list[MCPServerConfig] = []
        tool_permissions: list[ToolPermission] | None = None
        manifest_ver: int | None = None
        int_id = agent["integration_instance_id"]
        int_row = records["integration"]
        if int_id is not None:
            if int_row is not None:
                manifest_ver = int(int_row["active_manifest_version"])
                if int_row["integration_type"] in ("mcp_stdio", "mcp_http"):
                    cfg_data = json.loads(str(int_row["endpoint_config_json"] or "{}"))
                    scoped_secrets = await self._vault.get_owner_secrets(
                        "integration_instance", str(int_id)
                    )
                    if scoped_secrets.get("OAUTH_REFRESH_TOKEN"):
                        pid = str(int_row.get("provider_id") or "")
                        preset = get_provider_preset(pid)
                        token_url = (
                            (preset.oauth_token_url if preset and preset.oauth_token_url else "")
                            or str(scoped_secrets.get("OAUTH_TOKEN_URL") or "").strip()
                        )
                        if token_url:
                            is_google = bool(preset and preset.oauth_token_url)
                            cid = (
                                str(cfg_data.get("env", {}).get("OAUTH_CLIENT_ID") or "").strip()
                                or str(scoped_secrets.get("OAUTH_CLIENT_ID") or "").strip()
                                or (
                                    os.environ.get("ALBERTO_GOOGLE_OAUTH_CLIENT_ID", "").strip()
                                    if is_google
                                    else ""
                                )
                            )
                            csec = str(scoped_secrets.get("OAUTH_CLIENT_SECRET") or "").strip() or (
                                os.environ.get("ALBERTO_GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
                                if is_google
                                else ""
                            )
                            if cid:
                                try:
                                    oauth_svc = OAuth2PKCEService(self._vault)
                                    fresh_token = await oauth_svc.rotate_refresh_token(
                                        provider=OAuthProviderEndpoints(
                                            provider_id=pid,
                                            authorize_url=(
                                                preset.oauth_authorize_url or "" if preset else ""
                                            ),
                                            token_url=token_url,
                                            client_id=cid,
                                            scopes=tuple(preset.oauth_scopes) if preset else (),
                                            client_secret=csec,
                                            include_offline_prompt=is_google,
                                        ),
                                        integration_instance_id=str(int_id),
                                    )
                                    scoped_secrets["OAUTH_ACCESS_TOKEN"] = fresh_token
                                except Exception as exc:
                                    logger.warning(
                                        "oauth_auto_refresh_failed",
                                        agent_id=agent_id,
                                        integration_instance_id=str(int_id),
                                        error=str(exc),
                                    )
                    base_cfg = MCPServerConfig.model_validate(cfg_data)
                    resolved_cfg = resolve_secret_placeholders(base_cfg, scoped_secrets)
                    if resolved_cfg.transport == "stdio":
                        env_with_dir = dict(resolved_cfg.env)
                        env_with_dir.setdefault(
                            "ALBERTO_BOT_DATA_DIR", str(self._settings.bot_dir(agent_id))
                        )
                        resolved_cfg = resolved_cfg.model_copy(update={"env": env_with_dir})
                    mcp_servers.append(resolved_cfg)
            if records["tool_permissions"] is not None:
                tool_permissions = [
                    ToolPermission(
                        tool_name=str(r["tool_name"]),
                        enabled=bool(r["enabled"]),
                        requires_approval=bool(r["requires_approval"]),
                        quarantined=bool(r["quarantined"]),
                        harvest_enabled=bool(r.get("harvest_enabled", 1)),
                        permission_class=(
                            str(r["permission_class"])
                            if r.get("permission_class") is not None
                            else None
                        ),
                    )
                    for r in records["tool_permissions"]
                ]

        if agent_id == "browser-agent" and not mcp_servers:
            browser_cfg = _builtin_browser_mcp_config(self._settings.data_dir)
            if browser_cfg is not None:
                mcp_servers.append(browser_cfg)
                if tool_permissions is None:
                    tool_permissions = [
                        ToolPermission(
                            tool_name="navigate_and_snapshot",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="submit_form",
                            enabled=True,
                            requires_approval=True,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="clear_browser_session",
                            enabled=True,
                            requires_approval=True,
                            quarantined=False,
                        ),
                    ]

        if agent_id == "memory-agent" and not mcp_servers:
            memory_cfg = _builtin_memory_mcp_config(
                self._settings.data_dir, hub_url=self._hub_url
            )
            if memory_cfg is not None:
                mcp_servers.append(memory_cfg)
                if tool_permissions is None:
                    tool_permissions = [
                        ToolPermission(
                            tool_name="search_memory",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="extract_to_graph",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="save_note",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="forget_fact",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                    ]

        if agent_id == "admin-agent" and not mcp_servers:
            admin_cfg = _builtin_admin_mcp_config(
                self._settings.data_dir, hub_url=self._hub_url
            )
            if admin_cfg is not None:
                mcp_servers.append(admin_cfg)
                if tool_permissions is None:
                    tool_permissions = [
                        ToolPermission(
                            tool_name="get_memory_config",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="get_system_inventory",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="list_llm_endpoints",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="check_mcp_drift",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="get_harvest_details",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="summon_harvest",
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        ),
                        ToolPermission(
                            tool_name="rebuild_harvest",
                            enabled=True,
                            requires_approval=True,
                            quarantined=False,
                        ),
                    ]

        if agent_id == "clock-agent" and not mcp_servers:
            clock_cfg = _builtin_clock_mcp_config(hub_url=self._hub_url)
            if clock_cfg is not None:
                mcp_servers.append(clock_cfg)
                if tool_permissions is None:
                    tool_permissions = [
                        ToolPermission(
                            tool_name=tname,
                            enabled=True,
                            requires_approval=False,
                            quarantined=False,
                        )
                        for tname in (
                            "set_alarm",
                            "set_timer",
                            "create_reminder",
                            "list_reminders",
                            "snooze_reminder",
                            "cancel_reminder",
                        )
                    ]

        # Attach shared zero-permission helpers-mcp to Butler & specialist bots
        helpers_cfg = _builtin_helpers_mcp_config(self._settings.data_dir)
        if helpers_cfg is not None and not any(s.server_id == "helpers-mcp" for s in mcp_servers):
            mcp_servers.append(helpers_cfg)
            if tool_permissions is not None:
                existing_names = {p.tool_name for p in tool_permissions}
                for helper_tool in ("list_helpers_tool", "run_helper"):
                    if helper_tool not in existing_names:
                        tool_permissions.append(
                            ToolPermission(
                                tool_name=helper_tool,
                                enabled=True,
                                requires_approval=False,
                                quarantined=False,
                            )
                        )

        role: AgentRole = agent["role"]
        rt_type: WorkerRuntimeType = rt["runtime_type"]
        # Guard against legacy bloated Layer 2 manifests (> 6,000 chars) on local LLMs
        if len(layer2) > 6000:
            compact_lines: list[str] = []
            for raw_line in layer2.splitlines():
                stripped = raw_line.strip()
                if stripped.startswith("- `") or not compact_lines:
                    compact_lines.append(stripped[:160])
                elif len(compact_lines) < 3 and stripped:
                    compact_lines.append(stripped[:160])
            layer2 = "\n".join(compact_lines)[:4000]
        if role == "specialist":
            base_prompt = assemble_three_layer_prompt(layer2, layer3)
        else:
            l2 = layer2.strip()
            l3 = layer3.strip()
            if l2 and l3 and l2 != l3:
                base_prompt = f"{l2}\n\n## Owner Preferences\n{l3}"
            else:
                base_prompt = l3 or l2
        md_files = read_bot_prompt_files(agent_id, settings=self._settings)
        # Keep soul.md for Soul Director / Cyber City only (never inject city lore into chat)
        prompt_parts = [
            p.strip()
            for p in (
                base_prompt,
                str(md_files["prompt_md"]),
                str(md_files["skills_md"]),
            )
            if p and p.strip()
        ]
        system_prompt = "\n\n".join(prompt_parts)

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
        env["ALBERTO_HOUSE_TIMEZONE"] = self._settings.house_timezone
        return env

    async def _upsert_runtime_state(self, worker: ManagedWorker) -> None:
        await upsert_worker_instance(
            self._settings.control_db_path("runtime_state"),
            agent_id=worker.agent_id,
            worker_instance_id=worker.worker_instance_id,
            pid=worker.proc.pid if worker.status not in ("offline", "crashed") else None,
            port=worker.port if worker.status not in ("offline", "crashed") else None,
            loaded_runtime_version=worker.loaded_runtime_version,
            loaded_prompt_version=worker.loaded_prompt_version,
            loaded_manifest_version=worker.loaded_manifest_version,
            status=worker.status,
            restart_count=worker.restart_count,
            last_error=worker.last_error,
        )

    async def _wait_for_worker_ready(
        self, worker: ManagedWorker, timeout_sec: float = 45.0
    ) -> None:
        deadline = time.perf_counter() + timeout_sec
        url = f"{worker.base_url}/health"
        async with httpx.AsyncClient() as client:
            while time.perf_counter() < deadline:
                if worker.proc.poll() is not None:
                    err = ""
                    if worker.stderr_log_path:
                        try:
                            if worker.stderr_log_path.is_file():
                                err = worker.stderr_log_path.read_text(
                                    encoding="utf-8", errors="replace"
                                )
                        except OSError as read_exc:
                            err = f"(stderr log unreadable: {read_exc})"
                    elif worker.proc.stderr:
                        err = worker.proc.stderr.read().decode("utf-8", errors="replace")
                    worker.status = "crashed"
                    worker.last_error = err[-1000:]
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
        ready_timeout_sec: float = 45.0,
    ) -> ManagedWorker:
        """Allocate port + ephemeral 256-bit tokens and spawn an isolated worker process."""
        if agent_id in self._workers and self._workers[agent_id].proc.poll() is None:
            return self._workers[agent_id]

        port = self._ports.acquire()
        bearer_token = secrets.token_urlsafe(32)
        hub_token = secrets.token_urlsafe(32)
        register_secret_for_redaction(bearer_token)
        register_secret_for_redaction(hub_token)

        proc: subprocess.Popen[bytes] | BrokerProcessHandle | None = None
        worker: ManagedWorker | None = None
        try:
            bundle, rt_ver, pr_ver, mf_ver = await self.build_boot_bundle(agent_id, port)
            env = self._build_scoped_env(
                bundle, bearer_token=bearer_token, hub_token=hub_token
            )
            stderr_log = self._settings.bot_dir(agent_id) / "worker.log"
            if self._settings.launcher_socket:
                resp = await asyncio.to_thread(
                    broker_rpc,
                    self._settings.launcher_socket,
                    {"op": "spawn", "agent_id": agent_id, "env": env},
                )
                proc = BrokerProcessHandle(self._settings.launcher_socket, int(resp["pid"]))
            else:
                proc = _spawn_subprocess(
                    [sys.executable, "-m", "alberto.worker"], env, stderr_log_path=stderr_log
                )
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
                stderr_log_path=stderr_log,
            )
            self._workers[agent_id] = worker
            await self._upsert_runtime_state(worker)

            if wait_ready:
                await self._wait_for_worker_ready(worker, timeout_sec=ready_timeout_sec)
                worker.status = "online"
                await self._upsert_runtime_state(worker)
            return worker
        except Exception as exc:
            self._workers.pop(agent_id, None)
            if proc is not None and proc.poll() is None:
                if isinstance(proc, BrokerProcessHandle):
                    await asyncio.to_thread(proc.terminate_via_broker, grace_sec=3.0)
                else:
                    await asyncio.to_thread(_terminate_tree, proc.pid, 3.0)
            if worker is not None:
                worker.status = "crashed"
                worker.last_error = str(exc)[-1000:]
                await self._upsert_runtime_state(worker)
            self._ports.release(port)
            raise

    async def stop_worker(self, agent_id: str, *, grace_sec: float = 5.0) -> None:
        """Gracefully stop a single worker process without affecting siblings."""
        worker = self._workers.pop(agent_id, None)
        if worker is None:
            return
        worker.status = "stopping"
        await self._upsert_runtime_state(worker)
        if isinstance(worker.proc, BrokerProcessHandle):
            await asyncio.to_thread(worker.proc.terminate_via_broker, grace_sec=grace_sec)
        else:
            await asyncio.to_thread(_terminate_tree, worker.proc.pid, grace_sec)
        self._ports.release(worker.port)
        worker.status = "offline"
        await self._upsert_runtime_state(worker)

    async def hot_reload_worker(
        self, agent_id: str, *, ready_timeout_sec: float = 45.0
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
