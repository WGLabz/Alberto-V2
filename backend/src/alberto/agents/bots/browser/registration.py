"""Built-in OOB browser-agent registration (untrusted_input, HITL-gated submits) (P2-09)."""

from __future__ import annotations

from alberto.core.config import Settings
from alberto.stores.registry import register_agent

BROWSER_AGENT_ID = "browser-agent"
BROWSER_HITL_TOOLS = frozenset({"submit_form", "upload_file", "download_file"})


async def seed_builtin_browser_agent(settings: Settings | None = None) -> str:
    """Register OOB browser-agent in registry.db with strict untrusted_input isolation."""
    return await register_agent(
        agent_id=BROWSER_AGENT_ID,
        name="Browser Agent",
        role="specialist",
        builtin=True,
        category="research",
        tags=["browser", "web", "playwright"],
        capabilities=["navigate_and_snapshot", "submit_form", "clear_browser_session"],
        summary="Headless Playwright specialist with SSRF blocking and isolated profile.",
        trust_zone="untrusted_input",
        runtime_type="langgraph_agent",
        allow_shell=False,
        allow_host_fs=False,
        settings=settings,
    )
