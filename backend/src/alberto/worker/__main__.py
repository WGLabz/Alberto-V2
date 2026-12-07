"""CLI entrypoint for spawning a single reusable bot-worker process (python -m alberto.worker)."""

from __future__ import annotations

import os
import sys

import uvicorn

from alberto.core.logging import configure_logging, register_secret_for_redaction
from alberto.models.domain.worker import WorkerBootBundle
from alberto.worker.server import create_worker_app


def main() -> int:
    configure_logging(level=os.environ.get("ALBERTO_LOG_LEVEL", "INFO"))
    bundle_json = os.environ.get("ALBERTO_WORKER_BUNDLE_JSON")
    bearer_token = os.environ.get("ALBERTO_WORKER_BEARER_TOKEN", "")
    hub_token = os.environ.get("ALBERTO_HUB_TOKEN", "")
    if not bundle_json or not bearer_token:
        print(
            "Error: ALBERTO_WORKER_BUNDLE_JSON and ALBERTO_WORKER_BEARER_TOKEN are required.",
            file=sys.stderr,
        )
        return 2

    register_secret_for_redaction(bearer_token)
    if hub_token:
        register_secret_for_redaction(hub_token)
    bundle = WorkerBootBundle.model_validate_json(bundle_json)
    app = create_worker_app(bundle, bearer_token=bearer_token, hub_token=hub_token)
    uvicorn.run(
        app,
        host=bundle.worker_host,
        port=bundle.worker_port,
        log_level="warning",
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
