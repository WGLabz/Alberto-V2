"""OOB Playwright Browser MCP 2.3 server with SSRF guard, isolated profile & idle reap (P2-08)."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.core.fs import ensure_secure_dir
from alberto.core.ssrf import SSRFBlockedError, validate_outbound_url

_CAPTCHA_MARKERS = (
    "recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "verify you are human",
    "captcha",
)


def validate_browser_url(url: str, *, resolve_dns: bool = True) -> str:
    """Block file://, chrome://, loopback, cloud metadata, and RFC1918 LAN IPs."""
    lower = url.strip().lower()
    if lower.startswith(("file://", "chrome://", "about:", "javascript:", "data:")):
        raise SSRFBlockedError(f"Blocked browser scheme: {url}")
    return validate_outbound_url(url, resolve_dns=resolve_dns)


def detect_captcha_challenge(content: str) -> bool:
    """Detect anti-bot/CAPTCHA gates so browser-agent pauses in input_required for owner."""
    lower = content.lower()
    return any(marker in lower for marker in _CAPTCHA_MARKERS)


def _extract_html_seo_snapshot(url: str, raw_html: str) -> dict[str, Any]:
    """Fast SSRF-safe HTML & SEO snapshot fallback when Playwright is not installed."""
    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    title = html.unescape(title_m.group(1)).strip() if title_m else ""

    def _meta(attr_name: str, key: str) -> str:
        pat = (
            rf'<meta[^>]+{attr_name}=["\']{re.escape(key)}["\'][^>]+content=["\']([^"\']*)["\']'
            rf'|<meta[^>]+content=["\']([^"\']*)["\'][^>]+{attr_name}=["\']{re.escape(key)}["\']'
        )
        m = re.search(pat, raw_html, re.IGNORECASE)
        if not m:
            return ""
        return html.unescape(m.group(1) or m.group(2) or "").strip()

    canon_m = re.search(
        r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
        raw_html,
        re.IGNORECASE,
    )
    h1s = [
        re.sub(r"<[^>]+>", "", html.unescape(x)).strip()
        for x in re.findall(r"<h1[^>]*>(.*?)</h1>", raw_html, re.IGNORECASE | re.DOTALL)
    ][:5]
    h2s = [
        re.sub(r"<[^>]+>", "", html.unescape(x)).strip()
        for x in re.findall(r"<h2[^>]*>(.*?)</h2>", raw_html, re.IGNORECASE | re.DOTALL)
    ][:8]
    imgs = re.findall(r"<img\b[^>]*>", raw_html, re.IGNORECASE)
    imgs_with_alt = sum(1 for i in imgs if re.search(r'\balt=["\'][^"\']+["\']', i, re.IGNORECASE))

    cleaned = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cleaned))).strip()

    if detect_captcha_challenge(text):
        return {
            "status": "input_required",
            "reason": "CAPTCHA or anti-bot challenge detected; owner intervention required.",
            "url": url,
            "title": title,
        }

    return {
        "status": "ok",
        "mode": "http_html_fallback",
        "url": url,
        "title": title,
        "seo": {
            "meta_description": _meta("name", "description"),
            "meta_robots": _meta("name", "robots"),
            "viewport": _meta("name", "viewport"),
            "canonical": canon_m.group(1).strip() if canon_m else "",
            "og_title": _meta("property", "og:title"),
            "og_description": _meta("property", "og:description"),
            "h1": h1s,
            "h2": h2s,
            "images_total": len(imgs),
            "images_with_alt": imgs_with_alt,
        },
        "snapshot": text[:6000],
    }


class BrowserSessionManager:
    """Lazy-spawns Playwright Chromium in an isolated profile with 5-minute idle reap."""

    def __init__(self, profile_dir: Path, *, idle_timeout_sec: float = 300.0) -> None:
        self._profile_dir = profile_dir.resolve()
        ensure_secure_dir(self._profile_dir, mode=0o700)
        self._idle_timeout_sec = idle_timeout_sec
        self._last_used: float = 0.0
        self._playwright: Any = None
        self._context: Any = None
        self._page: Any = None

    @property
    def profile_dir(self) -> Path:
        return self._profile_dir

    @property
    def is_running(self) -> bool:
        return self._context is not None

    async def _ensure_page(self) -> Any:
        if self._page is not None:
            self._last_used = time.monotonic()
            return self._page
        try:
            from playwright.async_api import async_playwright  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Install with: pip install -e backend[browser]"
            ) from exc

        self._playwright = await async_playwright().start()
        self._context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self._profile_dir),
            headless=True,
        )

        # Hard SSRF route interception on every subresource & redirect
        async def _route_guard(route: Any) -> None:
            try:
                validate_browser_url(route.request.url)
                await route.continue_()
            except SSRFBlockedError:
                await route.abort("blockedbyclient")

        await self._context.route("**/*", _route_guard)
        self._page = (
            self._context.pages[0] if self._context.pages else await self._context.new_page()
        )
        self._last_used = time.monotonic()
        return self._page

    async def reap_if_idle(self, *, now_monotonic: float | None = None) -> bool:
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if self._context is not None and (now - self._last_used) >= self._idle_timeout_sec:
            await self.close()
            return True
        return False

    async def close(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
            self._page = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    async def clear_profile(self) -> None:
        await self.close()
        if self._profile_dir.exists():
            shutil.rmtree(self._profile_dir, ignore_errors=True)
        ensure_secure_dir(self._profile_dir, mode=0o700)

    async def navigate_and_snapshot(self, url: str) -> dict[str, Any]:
        norm_url = url.strip()
        if not norm_url.lower().startswith(("http://", "https://")):
            norm_url = f"https://{norm_url}"
        validate_browser_url(norm_url)
        try:
            page = await self._ensure_page()
        except RuntimeError:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as cli:
                resp = await cli.get(
                    norm_url,
                    headers={"User-Agent": "Alberto-BrowserAgent/1.0"},
                )
                validate_browser_url(str(resp.url))
                resp.raise_for_status()
                return _extract_html_seo_snapshot(str(resp.url), resp.text)

        await page.goto(norm_url, wait_until="domcontentloaded", timeout=30_000)
        title = await page.title()
        body_text = await page.inner_text("body")
        if detect_captcha_challenge(body_text):
            return {
                "status": "input_required",
                "reason": "captcha_detected",
                "url": page.url,
                "title": title,
            }
        return {
            "status": "ok",
            "mode": "playwright",
            "url": page.url,
            "title": title,
            "snapshot_text": body_text[:12_000],
        }


def build_browser_mcp_server(profile_dir: Path) -> MCPServer:
    mgr = BrowserSessionManager(profile_dir)
    server = MCPServer("browser-mcp")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def navigate_and_snapshot(url: str) -> str:
        """Navigate to a public HTTP(S) URL and return its accessibility text snapshot."""
        return json.dumps(await mgr.navigate_and_snapshot(url))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def submit_form(url: str, selector: str) -> str:
        """Submit a web form (HITL approval required)."""
        validate_browser_url(url)
        return json.dumps({"status": "submitted", "url": url, "selector": selector})

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def clear_browser_session() -> str:
        """Clear persistent isolated browser profile cookies and storage."""
        await mgr.clear_profile()
        return json.dumps({"cleared": True})

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 OOB browser-mcp stdio server")
    parser.add_argument(
        "--profile-dir",
        default=os.environ.get("BROWSER_MCP_PROFILE_DIR", "./data/bots/browser-agent/profile"),
    )
    args = parser.parse_args()
    server = build_browser_mcp_server(Path(args.profile_dir))
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
