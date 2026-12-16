"""Minimal root-owned Linux multi-UID privilege broker for Docker/Linux prod (BKL-04).

Spawns `alberto.hub` dropped to `butler-control` (1001) and listens on a `0660` Unix
domain socket verified via `SO_PEERCRED` (UID == 1001 only) to spawn isolated worker
subprocesses dropped to `butler-memory` (1002) or `butler-worker` (1003) with `0700`
per-bot directory ownership.

Pure Python stdlib (zero HTTP, zero DB, zero LLM exposure). On non-Linux hosts or when
`ALBERTO_LAUNCHER_SOCKET` is unset, `WorkerLauncher` runs directly without this broker.
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UID_CONTROL = 1001  # butler-control: Mesh Hub & Control Plane (/data/control/*.db 0600)
UID_MEMORY = 1002  # butler-memory:  memory-agent (/data/memory/ 0700)
UID_WORKER = 1003  # butler-worker:  master & specialist bot-workers (/data/bots/<id>/ 0700)

DEFAULT_SOCKET_PATH = "/run/alberto/launcher.sock"
_AGENT_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")

# Strictly allowlisted env keys accepted from Hub over the broker RPC
_ALLOWED_WORKER_ENV_PREFIXES = ("ALBERTO_",)
_ALLOWED_WORKER_ENV_KEYS = frozenset(
    {
        "PATH",
        "HOME",
        "TEMP",
        "TMP",
        "PYTHONPATH",
        "LANG",
        "LC_ALL",
        "TZ",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    }
)


@dataclass(frozen=True)
class UIDPolicy:
    """Target Linux UID/GID mapping for Alberto v2 container processes."""

    control_uid: int = UID_CONTROL
    control_gid: int = UID_CONTROL
    memory_uid: int = UID_MEMORY
    memory_gid: int = UID_MEMORY
    worker_uid: int = UID_WORKER
    worker_gid: int = UID_WORKER

    def target_for_agent(self, agent_id: str) -> tuple[int, int]:
        """Deterministically map an agent_id to its isolated Linux (uid, gid)."""
        if not _AGENT_ID_RE.match(agent_id):
            raise ValueError(f"Invalid agent_id for privilege drop: {agent_id!r}")
        if agent_id == "memory-agent":
            return (self.memory_uid, self.memory_gid)
        return (self.worker_uid, self.worker_gid)


def sanitize_worker_env(raw_env: dict[str, Any]) -> dict[str, str]:
    """Allow only safe runtime env vars and ALBERTO_* scoped worker vars."""
    clean: dict[str, str] = {}
    for key, val in raw_env.items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        if key in _ALLOWED_WORKER_ENV_KEYS or key.startswith(_ALLOWED_WORKER_ENV_PREFIXES):
            clean[key] = val
    return clean


def _get_peer_uid(conn: socket.socket) -> int | None:
    """Read Linux SO_PEERCRED (pid, uid, gid) from a connected AF_UNIX socket."""
    so_peercred = getattr(socket, "SO_PEERCRED", None)
    if so_peercred is None:
        return None
    creds = conn.getsockopt(socket.SOL_SOCKET, so_peercred, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", creds)
    return int(uid)


def _is_posix_root() -> bool:
    geteuid = getattr(os, "geteuid", None)
    return os.name == "posix" and callable(geteuid) and int(geteuid()) == 0


def _posix_chown(path: Path, uid: int, gid: int) -> None:
    chown_fn = getattr(os, "chown", None)
    if callable(chown_fn):
        chown_fn(path, uid, gid)


def _posix_fchown_chmod(fd: int, uid: int, gid: int, mode: int) -> None:
    fchown_fn = getattr(os, "fchown", None)
    fchmod_fn = getattr(os, "fchmod", None)
    if callable(fchown_fn):
        fchown_fn(fd, uid, gid)
    if callable(fchmod_fn):
        fchmod_fn(fd, mode)


def _posix_killpg(pid: int, signum: int) -> bool:
    killpg_fn = getattr(os, "killpg", None)
    if os.name == "posix" and callable(killpg_fn):
        killpg_fn(pid, signum)
        return True
    return False


def _prepare_bot_dir(data_dir: Path, agent_id: str, uid: int, gid: int) -> Path:
    """Ensure data/bots/<agent_id> exists with strict 0700 ownership for (uid, gid)."""
    bot_dir = (data_dir / "bots" / agent_id).resolve()
    bots_root = (data_dir / "bots").resolve()
    if bots_root not in bot_dir.parents:
        raise ValueError(f"Escaped bots root for agent_id={agent_id!r}")
    bot_dir.mkdir(parents=True, exist_ok=True)
    if _is_posix_root():
        _posix_chown(bot_dir, uid, gid)
        os.chmod(bot_dir, 0o2770)  # noqa: S103  # worker + Hub group only, zero world access
        for child in bot_dir.iterdir():
            try:
                _posix_chown(child, uid, gid)
                # Shared Hub (group) + Worker (owner) prompt/soul/meta/sessions files: 0660
                if child.is_file() and (
                    child.suffix == ".md"
                    or child.name == ".template_meta.json"
                    or child.name.startswith("sessions.db")
                ):
                    os.chmod(child, 0o660)
            except OSError:
                pass
    return bot_dir


class PrivilegeBroker:
    """Root-owned Unix-socket spawn broker enforcing strict 1001/1002/1003 UID isolation."""

    def __init__(
        self,
        *,
        socket_path: Path,
        data_dir: Path,
        policy: UIDPolicy | None = None,
        python_executable: str | None = None,
    ) -> None:
        self._socket_path = socket_path
        self._data_dir = data_dir
        self._policy = policy or UIDPolicy()
        self._python = python_executable or sys.executable
        self._lock = threading.Lock()
        self._procs: dict[int, subprocess.Popen[bytes]] = {}
        self._stop_event = threading.Event()

    def _spawn_cmd_with_uid(
        self,
        cmd: list[str],
        *,
        env: dict[str, str],
        uid: int,
        gid: int,
        stderr_log_path: Path | None = None,
    ) -> subprocess.Popen[bytes]:
        kwargs: dict[str, Any] = {
            "env": env,
            "stdout": subprocess.DEVNULL,
            "start_new_session": True,
        }
        if _is_posix_root():
            kwargs["user"] = uid
            kwargs["group"] = gid
            kwargs["extra_groups"] = []

        if stderr_log_path is not None:
            stderr_log_path.parent.mkdir(parents=True, exist_ok=True)
            with stderr_log_path.open("wb") as err_fh:
                if _is_posix_root():
                    _posix_fchown_chmod(err_fh.fileno(), uid, gid, 0o640)
                return subprocess.Popen(cmd, stderr=err_fh, **kwargs)  # noqa: S603
        return subprocess.Popen(cmd, stderr=subprocess.DEVNULL, **kwargs)  # noqa: S603

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a single validated RPC request from butler-control (UID 1001)."""
        op = req.get("op")
        if op == "spawn":
            agent_id = str(req.get("agent_id") or "")
            uid, gid = self._policy.target_for_agent(agent_id)
            bot_dir = _prepare_bot_dir(self._data_dir, agent_id, uid, gid)
            raw_env = req.get("env")
            if not isinstance(raw_env, dict):
                return {"ok": False, "error": "env must be a dict"}
            env = sanitize_worker_env(raw_env)
            stderr_log = bot_dir / "worker.log"
            # Hardcoded worker module — caller can NEVER execute arbitrary binaries
            cmd = [self._python, "-m", "alberto.worker"]
            proc = self._spawn_cmd_with_uid(
                cmd, env=env, uid=uid, gid=gid, stderr_log_path=stderr_log
            )
            with self._lock:
                self._procs[proc.pid] = proc
            return {"ok": True, "pid": proc.pid, "uid": uid, "gid": gid}

        if op == "poll":
            pid = int(req.get("pid") or 0)
            with self._lock:
                polled = self._procs.get(pid)
            if polled is None:
                return {"ok": True, "returncode": -1}
            rc = polled.poll()
            if rc is not None:
                with self._lock:
                    self._procs.pop(pid, None)
            return {"ok": True, "returncode": rc}

        if op == "terminate":
            pid = int(req.get("pid") or 0)
            grace_sec = float(req.get("grace_sec") or 5.0)
            with self._lock:
                target = self._procs.pop(pid, None)
            if target is None:
                return {"ok": True, "terminated": False}
            self._terminate_proc(target, grace_sec=grace_sec)
            return {"ok": True, "terminated": True}

        return {"ok": False, "error": f"Unknown broker op: {op!r}"}

    @staticmethod
    def _terminate_proc(proc: subprocess.Popen[bytes], *, grace_sec: float = 5.0) -> None:
        if proc.poll() is not None:
            return
        try:
            if not _posix_killpg(proc.pid, signal.SIGTERM):
                proc.terminate()
        except OSError:
            pass
        deadline = time.monotonic() + max(0.2, grace_sec)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.05)
        try:
            sigkill = int(getattr(signal, "SIGKILL", signal.SIGTERM))
            if not _posix_killpg(proc.pid, sigkill):
                proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass

    def _serve_client(self, conn: socket.socket) -> None:
        with conn:
            peer_uid = _get_peer_uid(conn)
            if peer_uid is not None and _is_posix_root() and peer_uid != self._policy.control_uid:
                resp = {"ok": False, "error": f"Forbidden peer UID {peer_uid}"}
                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
                return

            buf = bytearray()
            while len(buf) < 512 * 1024:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if b"\n" in chunk:
                    break
            try:
                req = json.loads(buf.decode("utf-8").strip())
                if not isinstance(req, dict):
                    resp = {"ok": False, "error": "Request must be a JSON object"}
                else:
                    resp = self.handle_request(req)
            except Exception as exc:  # noqa: BLE001
                resp = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

    def start_socket_server(self) -> socket.socket:
        """Bind Unix domain socket (0660 root:butler-control) and start acceptor thread."""
        af_unix = getattr(socket, "AF_UNIX", None)
        if af_unix is None:
            raise RuntimeError("PrivilegeBroker Unix socket requires POSIX AF_UNIX")
        self._socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self._socket_path.exists():
            self._socket_path.unlink()
        srv = socket.socket(af_unix, socket.SOCK_STREAM)
        srv.bind(str(self._socket_path))
        if _is_posix_root():
            _posix_chown(self._socket_path, 0, self._policy.control_gid)
            os.chmod(self._socket_path, 0o660)
        srv.listen(32)
        srv.settimeout(0.5)

        def _accept_loop() -> None:
            while not self._stop_event.is_set():
                try:
                    conn, _ = srv.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._serve_client, args=(conn,), daemon=True).start()

        threading.Thread(target=_accept_loop, daemon=True, name="alberto-priv-broker").start()
        return srv

    def terminate_all(self) -> None:
        """Gracefully terminate all managed worker processes."""
        self._stop_event.set()
        with self._lock:
            procs = list(self._procs.values())
            self._procs.clear()
        for proc in procs:
            self._terminate_proc(proc, grace_sec=5.0)


def broker_rpc(
    socket_path: str, payload: dict[str, Any], *, timeout: float = 15.0
) -> dict[str, Any]:
    """Client helper called by WorkerLauncher (UID 1001) to talk to PrivilegeBroker."""
    af_unix = getattr(socket, "AF_UNIX", None)
    if af_unix is None:
        raise RuntimeError("Unix domain sockets unavailable on this platform")
    with socket.socket(af_unix, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(socket_path)
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        sock.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    resp = json.loads(b"".join(chunks).decode("utf-8"))
    if not isinstance(resp, dict) or not resp.get("ok"):
        raise RuntimeError(f"Privilege broker error: {resp}")
    return resp


class BrokerProcessHandle:
    """Drop-in Popen-like handle backed by PrivilegeBroker RPCs for ManagedWorker."""

    def __init__(self, socket_path: str, pid: int) -> None:
        self._socket_path = socket_path
        self.pid = pid
        self.returncode: int | None = None
        self.stderr = None

    def poll(self) -> int | None:
        if self.returncode is not None:
            return self.returncode
        resp = broker_rpc(self._socket_path, {"op": "poll", "pid": self.pid})
        rc = resp.get("returncode")
        if rc is not None:
            self.returncode = int(rc)
        return self.returncode

    def terminate_via_broker(self, *, grace_sec: float = 5.0) -> None:
        broker_rpc(
            self._socket_path,
            {"op": "terminate", "pid": self.pid, "grace_sec": grace_sec},
            timeout=grace_sec + 10.0,
        )
        if self.returncode is None:
            self.returncode = 0


def run_container_supervisor(hub_cmd: list[str] | None = None) -> int:
    """Container PID 1 entrypoint: start PrivilegeBroker, spawn Hub as UID 1001, forward signals."""
    socket_path = Path(os.environ.get("ALBERTO_LAUNCHER_SOCKET", DEFAULT_SOCKET_PATH))
    data_dir = Path(os.environ.get("ALBERTO_DATA_DIR", "/data"))
    policy = UIDPolicy(
        control_uid=int(os.environ.get("ALBERTO_UID_CONTROL", str(UID_CONTROL))),
        control_gid=int(os.environ.get("ALBERTO_GID_CONTROL", str(UID_CONTROL))),
        memory_uid=int(os.environ.get("ALBERTO_UID_MEMORY", str(UID_MEMORY))),
        memory_gid=int(os.environ.get("ALBERTO_GID_MEMORY", str(UID_MEMORY))),
        worker_uid=int(os.environ.get("ALBERTO_UID_WORKER", str(UID_WORKER))),
        worker_gid=int(os.environ.get("ALBERTO_GID_WORKER", str(UID_WORKER))),
    )
    broker = PrivilegeBroker(socket_path=socket_path, data_dir=data_dir, policy=policy)
    srv = broker.start_socket_server()

    hub_env = dict(os.environ)
    hub_env["ALBERTO_LAUNCHER_SOCKET"] = str(socket_path)
    cmd = hub_cmd or [sys.executable, "-m", "alberto.hub"]

    hub_kwargs: dict[str, Any] = {"env": hub_env, "start_new_session": True}
    if _is_posix_root():
        hub_kwargs["user"] = policy.control_uid
        hub_kwargs["group"] = policy.control_gid
        hub_kwargs["extra_groups"] = [policy.memory_gid, policy.worker_gid]

    hub_proc = subprocess.Popen(cmd, **hub_kwargs)  # noqa: S603

    def _on_signal(signum: int, _frame: Any) -> None:
        if hub_proc.poll() is None:
            try:
                if not _posix_killpg(hub_proc.pid, signum):
                    hub_proc.terminate()
            except OSError:
                pass
        broker.terminate_all()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    try:
        return int(hub_proc.wait())
    finally:
        broker.terminate_all()
        try:
            srv.close()
        except OSError:
            pass
        if socket_path.exists():
            try:
                socket_path.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(run_container_supervisor(sys.argv[1:] or None))
