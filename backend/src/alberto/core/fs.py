"""Cross-platform filesystem ACLs (0600/0700 on POSIX, safe dev shim on Windows)."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

IS_WINDOWS = os.name == "nt"


def ensure_secure_dir(path: Path, mode: int = 0o700) -> Path:
    """Create directory (and parents) and apply strict POSIX permissions when not on Windows."""
    existed = path.exists()
    path.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS:
        try:
            actual = stat.S_IMODE(path.stat().st_mode)
            # Preserve intentional group-shared boundaries (e.g. 2770/0770 with zero world access)
            if existed and mode == 0o700 and (actual & 0o007) == 0 and (actual & 0o070) != 0:
                return path
            os.chmod(path, mode)
        except PermissionError:
            if (stat.S_IMODE(path.stat().st_mode) & 0o007) != 0:
                raise
    return path


def enforce_secure_file(path: Path, mode: int = 0o600) -> Path:
    """Apply strict POSIX file permissions (0600 default); no-op shim on Windows dev."""
    if not path.exists():
        raise FileNotFoundError(f"Cannot set permissions on missing file: {path}")
    if not IS_WINDOWS:
        os.chmod(path, mode)
    return path


def verify_secure_mode(path: Path, expected_mode: int) -> bool:
    """Return True if path matches expected POSIX permission bits (always True on Windows)."""
    if IS_WINDOWS:
        return path.exists()
    actual = stat.S_IMODE(path.stat().st_mode)
    return actual == expected_mode


def atomic_write_bytes(path: Path, data: bytes, mode: int = 0o600) -> Path:
    """Atomically write bytes via same-directory temp file and apply secure file mode."""
    ensure_secure_dir(path.parent, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if not IS_WINDOWS:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        if not IS_WINDOWS:
            os.chmod(path, mode)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return path
