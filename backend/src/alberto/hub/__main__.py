"""CLI entrypoint for Alberto v2 Control Plane & Mesh Hub (python -m alberto.hub)."""

from __future__ import annotations

import uvicorn

from alberto.core.config import get_settings
from alberto.core.logging import configure_logging
from alberto.hub.app import create_hub_app
from alberto.launcher.supervisor import WorkerLauncher


def main() -> int:
    settings = get_settings()
    configure_logging(level=settings.log_level)
    launcher = WorkerLauncher(settings)
    app = create_hub_app(settings, launcher=launcher)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
