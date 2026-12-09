"""Security & unit tests for BKL-04 Linux multi-UID PrivilegeBroker and infra/ isolation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from alberto.core.config import Settings
from alberto.launcher.priv_broker import (
    UID_CONTROL,
    UID_MEMORY,
    UID_WORKER,
    BrokerProcessHandle,
    PrivilegeBroker,
    UIDPolicy,
    sanitize_worker_env,
)
from alberto.launcher.supervisor import WorkerLauncher


def test_uid_policy_maps_agents_and_blocks_traversal() -> None:
    policy = UIDPolicy()
    assert policy.control_uid == UID_CONTROL == 1001
    assert policy.target_for_agent("memory-agent") == (UID_MEMORY, UID_MEMORY)
    assert policy.target_for_agent("master") == (UID_WORKER, UID_WORKER)
    assert policy.target_for_agent("browser-agent") == (UID_WORKER, UID_WORKER)
    assert policy.target_for_agent("agt_01M9CGM5ZGHN6JSEXYYZENF9NQ") == (UID_WORKER, UID_WORKER)

    for bad in ("", "../control", "a/b", ";id", ".hidden"):
        with pytest.raises(ValueError, match="Invalid agent_id"):
            policy.target_for_agent(bad)


def test_sanitize_worker_env_strips_dangerous_and_unrelated_vars() -> None:
    cleaned = sanitize_worker_env(
        {
            "PATH": "/usr/bin",
            "PYTHONPATH": "/app/backend/src",
            "ALBERTO_WORKER_BUNDLE_JSON": "{}",
            "ALBERTO_WORKER_BEARER_TOKEN": "tok",
            "LD_PRELOAD": "/var/evil.so",
            "PYTHONSTARTUP": "/var/evil.py",
            "AWS_SECRET_ACCESS_KEY": "nope",
        }
    )
    assert cleaned["PATH"] == "/usr/bin"
    assert cleaned["PYTHONPATH"] == "/app/backend/src"
    assert cleaned["ALBERTO_WORKER_BUNDLE_JSON"] == "{}"
    assert "LD_PRELOAD" not in cleaned
    assert "PYTHONSTARTUP" not in cleaned
    assert "AWS_SECRET_ACCESS_KEY" not in cleaned


def test_privilege_broker_hardcodes_worker_cmd_and_enforces_uid_mapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[dict[str, Any]] = []

    class _FakeProc:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self._rc: int | None = None

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            self._rc = 0

        def kill(self) -> None:
            self._rc = -9

        def wait(self, timeout: float | None = None) -> int:
            self._rc = 0
            return 0

    next_pid = 4000

    def _fake_spawn(
        self: PrivilegeBroker,
        cmd: list[str],
        *,
        env: dict[str, str],
        uid: int,
        gid: int,
        stderr_log_path: Path | None = None,
    ) -> _FakeProc:
        nonlocal next_pid
        next_pid += 1
        spawned.append(
            {"cmd": cmd, "env": env, "uid": uid, "gid": gid, "stderr_log_path": stderr_log_path}
        )
        return _FakeProc(next_pid)

    monkeypatch.setattr(PrivilegeBroker, "_spawn_cmd_with_uid", _fake_spawn)

    broker = PrivilegeBroker(
        socket_path=tmp_path / "launcher.sock",
        data_dir=tmp_path / "data",
    )

    # 1. memory-agent -> UID 1002
    r_mem = broker.handle_request(
        {
            "op": "spawn",
            "agent_id": "memory-agent",
            "env": {"ALBERTO_LOG_LEVEL": "INFO", "LD_PRELOAD": "/evil.so"},
            "cmd": ["/bin/sh", "-c", "id"],  # MUST be ignored
        }
    )
    assert r_mem["ok"] is True
    assert r_mem["uid"] == UID_MEMORY
    assert r_mem["gid"] == UID_MEMORY
    assert spawned[0]["cmd"][-2:] == ["-m", "alberto.worker"]
    assert "LD_PRELOAD" not in spawned[0]["env"]
    assert (tmp_path / "data" / "bots" / "memory-agent").is_dir()

    # 2. specialist -> UID 1003
    r_spec = broker.handle_request(
        {"op": "spawn", "agent_id": "agt_github_1", "env": {"ALBERTO_LOG_LEVEL": "INFO"}}
    )
    assert r_spec["ok"] is True
    assert r_spec["uid"] == UID_WORKER
    assert r_spec["gid"] == UID_WORKER

    # 3. poll & terminate only work for broker-owned PIDs
    assert broker.handle_request({"op": "poll", "pid": r_spec["pid"]}) == {
        "ok": True,
        "returncode": None,
    }
    assert broker.handle_request({"op": "poll", "pid": 999999}) == {
        "ok": True,
        "returncode": -1,
    }
    assert broker.handle_request({"op": "terminate", "pid": 999999}) == {
        "ok": True,
        "terminated": False,
    }
    assert broker.handle_request({"op": "terminate", "pid": r_spec["pid"], "grace_sec": 0.2}) == {
        "ok": True,
        "terminated": True,
    }

    # 4. unknown op rejected
    bad = broker.handle_request({"op": "exec_shell"})
    assert bad["ok"] is False


@pytest.mark.asyncio
async def test_worker_launcher_uses_broker_rpc_when_socket_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        backup_dir=tmp_path / "backups",
        auth_username="admin",
        auth_password=SecretStr("secret-pass-123"),
        launcher_socket="/run/alberto/launcher.sock",
    )
    calls: list[dict[str, Any]] = []

    def _fake_rpc(
        socket_path: str, payload: dict[str, Any], *, timeout: float = 15.0
    ) -> dict[str, Any]:
        calls.append({"socket_path": socket_path, "payload": payload})
        if payload["op"] == "spawn":
            return {"ok": True, "pid": 7777, "uid": UID_WORKER, "gid": UID_WORKER}
        if payload["op"] == "poll":
            return {"ok": True, "returncode": None}
        if payload["op"] == "terminate":
            return {"ok": True, "terminated": True}
        return {"ok": False}

    monkeypatch.setattr("alberto.launcher.supervisor.broker_rpc", _fake_rpc)
    monkeypatch.setattr("alberto.launcher.priv_broker.broker_rpc", _fake_rpc)

    handle = BrokerProcessHandle("/run/alberto/launcher.sock", 7777)
    assert handle.poll() is None
    handle.terminate_via_broker(grace_sec=1.0)
    assert handle.returncode == 0
    assert [c["payload"]["op"] for c in calls] == ["poll", "terminate"]
    # Verify Settings exposes launcher_socket cleanly to WorkerLauncher
    launcher = WorkerLauncher(settings)
    assert launcher._settings.launcher_socket == "/run/alberto/launcher.sock"


def test_infra_entrypoint_and_compose_enforce_multi_uid_broker() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    entrypoint = (repo_root / "infra" / "entrypoint.sh").read_text(encoding="utf-8")
    compose = (repo_root / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
    dockerfile = (repo_root / "infra" / "Dockerfile").read_text(encoding="utf-8")

    assert "exec python -m alberto.launcher.priv_broker" in entrypoint
    assert "exec gosu butler-control" not in entrypoint
    assert "chmod 0700" in entrypoint
    assert "chmod 0600" in entrypoint
    assert "butler-memory:butler-memory" in entrypoint
    assert "butler-worker:butler-worker" in entrypoint

    assert "no-new-privileges:true" in compose
    assert "ALBERTO_LAUNCHER_SOCKET" in compose
    for cap in ("SETUID", "SETGID", "CHOWN", "FOWNER", "DAC_OVERRIDE", "KILL"):
        assert cap in compose

    assert "ALBERTO_LAUNCHER_SOCKET=/run/alberto/launcher.sock" in dockerfile
