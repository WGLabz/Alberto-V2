"""Built-in stdio MCP server for fast Web Search, News, and SSRF-guarded page text extraction.

Supports zero-auth DuckDuckGo HTML / Google News RSS out of the box, with optional upgrade
to self-hosted SearXNG (`SEARXNG_URL`), Tavily (`TAVILY_API_KEY`), or Brave (`BRAVE_API_KEY`).
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.core.ssrf import validate_outbound_url

mcp = MCPServer("web_search")
_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)

_USER_AGENT = "Mozilla/5.0 (compatible; AlbertoButler/2.0; +https://github.com/alberto)"
_DDG_HTML_URL = "https://html.duckduckgo.com/html/"
_GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search"
_BRAVE_WEB_URL = "https://api.search.brave.com/res/v1/web/search"
_BRAVE_NEWS_URL = "https://api.search.brave.com/res/v1/news/search"
_TAVILY_URL = "https://api.tavily.com/search"
_MAX_REDIRECTS = 3
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MB cap to prevent memory DoS


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _decode_ddg_url(raw_href: str) -> str:
    if not raw_href:
        return ""
    if raw_href.startswith("//"):
        raw_href = "https:" + raw_href
    parsed = urlparse(raw_href)
    if "duckduckgo.com" in (parsed.hostname or "") and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            return unquote(uddg[0])
    return raw_href


class _DDGParser(HTMLParser):
    """Lightweight parser for DuckDuckGo HTML search results."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._cur_title: list[str] = []
        self._cur_url = ""
        self._cur_snippet: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._flush_current()
            self._in_title = True
            self._cur_title = []
            self._cur_url = _decode_ddg_url(attr_map.get("href") or "")
            self._cur_snippet = []
        elif "result__snippet" in cls:
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
        elif tag in ("a", "div", "span") and self._in_snippet:
            self._in_snippet = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._cur_title.append(data)
        elif self._in_snippet:
            self._cur_snippet.append(data)

    def _flush_current(self) -> None:
        title = _clean_whitespace("".join(self._cur_title))
        if title and self._cur_url:
            self.results.append(
                {
                    "title": title,
                    "url": self._cur_url,
                    "snippet": _clean_whitespace("".join(self._cur_snippet)),
                }
            )
        self._cur_title = []
        self._cur_url = ""
        self._cur_snippet = []

    def close(self) -> None:
        super().close()
        self._flush_current()


class _PageTextParser(HTMLParser):
    """Extract page title and readable body text while skipping scripts/styles."""

    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "template"})
    _BLOCK_TAGS = frozenset({"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"})

    def __init__(self) -> None:
        super().__init__()
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
        elif t == "title" and self._skip_depth == 0:
            self._in_title = True
        elif t in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t == "title":
            self._in_title = False
        elif t in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self.text_parts.append(data)


async def _ssrf_safe_get(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str] | None = None,
) -> tuple[str, str, str]:
    """Fetch a public URL while validating every redirect hop and capping body at 2 MB."""
    current = url.strip()
    for _ in range(_MAX_REDIRECTS + 1):
        validate_outbound_url(current)
        async with client.stream(
            "GET", current, headers=headers, follow_redirects=False
        ) as resp:
            if resp.is_redirect and resp.headers.get("location"):
                current = urljoin(current, resp.headers["location"])
                continue
            resp.raise_for_status()
            cl_raw = resp.headers.get("content-length")
            if cl_raw and cl_raw.isdigit() and int(cl_raw) > _MAX_RESPONSE_BYTES:
                raise ValueError(f"Response exceeds {_MAX_RESPONSE_BYTES} byte limit.")
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > _MAX_RESPONSE_BYTES:
                    raise ValueError(f"Response exceeds {_MAX_RESPONSE_BYTES} byte limit.")
                chunks.append(chunk)
            content_type = (resp.headers.get("content-type") or "").lower()
            encoding = resp.encoding or "utf-8"
            return current, content_type, b"".join(chunks).decode(encoding, errors="replace")
    raise ValueError(f"Too many redirects fetching '{url}'")


async def _search_searxng(
    client: httpx.AsyncClient,
    base_url: str,
    query: str,
    *,
    count: int,
    categories: str = "general",
    time_range: str = "",
) -> list[dict[str, str]]:
    parsed = urlparse(base_url.strip())
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("SEARXNG_URL must be a valid http(s) URL.")
    endpoint = base_url.rstrip("/") + "/search"
    params: dict[str, Any] = {"q": query, "format": "json", "categories": categories}
    if time_range in ("day", "week", "month", "year"):
        params["time_range"] = time_range
    resp = await client.get(endpoint, params=params, headers={"User-Agent": _USER_AGENT})
    resp.raise_for_status()
    data = resp.json()
    out: list[dict[str, str]] = []
    for item in (data.get("results") or [])[:count]:
        out.append(
            {
                "title": _clean_whitespace(str(item.get("title", ""))),
                "url": str(item.get("url", "")),
                "snippet": _clean_whitespace(str(item.get("content", ""))),
            }
        )
    return out


async def _search_tavily(
    client: httpx.AsyncClient,
    api_key: str,
    query: str,
    *,
    count: int,
    topic: str = "general",
) -> list[dict[str, str]]:
    resp = await client.post(
        _TAVILY_URL,
        json={
            "api_key": api_key,
            "query": query,
            "max_results": count,
            "topic": topic,
            "search_depth": "basic",
        },
        headers={"User-Agent": _USER_AGENT},
    )
    resp.raise_for_status()
    data = resp.json()
    return [
        {
            "title": _clean_whitespace(str(item.get("title", ""))),
            "url": str(item.get("url", "")),
            "snippet": _clean_whitespace(str(item.get("content", ""))),
        }
        for item in (data.get("results") or [])[:count]
    ]


async def _search_brave(
    client: httpx.AsyncClient,
    api_key: str,
    query: str,
    *,
    count: int,
    news: bool = False,
    freshness: str = "",
) -> list[dict[str, str]]:
    endpoint = _BRAVE_NEWS_URL if news else _BRAVE_WEB_URL
    params: dict[str, Any] = {"q": query, "count": count}
    fresh_map = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}
    if freshness in fresh_map:
        params["freshness"] = fresh_map[freshness]
    resp = await client.get(
        endpoint,
        params=params,
        headers={
            "Accept": "application/json",
            "X-Subscription-Token": api_key,
            "User-Agent": _USER_AGENT,
        },
    )
    resp.raise_for_status()
    data = resp.json()
    raw = data.get("results") if news else (data.get("web") or {}).get("results")
    return [
        {
            "title": _clean_whitespace(str(item.get("title", ""))),
            "url": str(item.get("url", "")),
            "snippet": _clean_whitespace(str(item.get("description", ""))),
        }
        for item in (raw or [])[:count]
    ]


async def _search_ddg_html(
    client: httpx.AsyncClient,
    query: str,
    *,
    count: int,
) -> tuple[list[dict[str, str]], str | None]:
    resp = await client.post(
        _DDG_HTML_URL,
        data={"q": query},
        headers={"User-Agent": _USER_AGENT},
    )
    if resp.status_code == 202:
        return (
            [],
            "DuckDuckGo rate-limited this request (HTTP 202). Retry shortly or configure "
            "SEARXNG_URL, TAVILY_API_KEY, or BRAVE_API_KEY.",
        )
    resp.raise_for_status()
    body = resp.text
    parser = _DDGParser()
    parser.feed(body)
    parser.close()
    results = parser.results[:count]
    if not results and any(
        marker in body.lower()
        for marker in ("anomaly-modal", "unfortunately, bots", "select all squares")
    ):
        return (
            [],
            "DuckDuckGo returned an anti-bot challenge. Retry shortly or configure "
            "SEARXNG_URL, TAVILY_API_KEY, or BRAVE_API_KEY.",
        )
    return results, None


async def _search_google_news_rss(
    client: httpx.AsyncClient,
    query: str,
    *,
    count: int,
) -> list[dict[str, str]]:
    resp = await client.get(
        _GOOGLE_NEWS_RSS_URL,
        params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
        headers={"User-Agent": _USER_AGENT},
    )
    resp.raise_for_status()
    if "<!ENTITY" in resp.text.upper():
        raise ValueError("Refusing XML news feed containing entity declarations.")
    root = ET.fromstring(resp.text)  # noqa: S314 (ENTITY rejected above; Py3.12+ expat)
    items: list[dict[str, str]] = []
    for item in root.findall("./channel/item")[:count]:
        title = _clean_whitespace(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        pub_date = _clean_whitespace(item.findtext("pubDate") or "")
        source = _clean_whitespace(item.findtext("source") or "")
        snippet = f"{source} — {pub_date}".strip(" —")
        if title and link:
            items.append({"title": title, "url": link, "snippet": snippet})
    return items


@mcp.tool(annotations=_READ_ONLY)
async def search_web(query: str, count: int = 5, freshness: str = "") -> dict[str, Any]:
    """Search the public web and return compact titles, URLs, and snippets.

    Optional `freshness` filter: 'day', 'week', 'month', or 'year' (used when supported).
    """
    q = query.strip()
    if not q:
        raise ValueError("Search query must not be empty.")
    clamped = max(1, min(int(count), 10))
    fresh = freshness.strip().lower()

    searxng_url = os.environ.get("SEARXNG_URL", "").strip()
    tavily_key = os.environ.get("TAVILY_API_KEY", "").strip()
    brave_key = os.environ.get("BRAVE_API_KEY", "").strip()

    warning: str | None = None
    async with httpx.AsyncClient(timeout=15.0) as client:
        if searxng_url:
            backend = "searxng"
            results = await _search_searxng(
                client, searxng_url, q, count=clamped, time_range=fresh
            )
        elif tavily_key:
            backend = "tavily"
            results = await _search_tavily(client, tavily_key, q, count=clamped)
        elif brave_key:
            backend = "brave"
            results = await _search_brave(
                client, brave_key, q, count=clamped, freshness=fresh
            )
        else:
            backend = "duckduckgo"
            results, warning = await _search_ddg_html(client, q, count=clamped)

    payload: dict[str, Any] = {
        "query": q,
        "backend": backend,
        "count": len(results),
        "results": results,
    }
    if warning:
        payload["warning"] = warning
    return payload


@mcp.tool(annotations=_READ_ONLY)
async def search_news(query: str, count: int = 5) -> dict[str, Any]:
    """Search recent news articles for a topic and return headlines, URLs, and dates."""
    q = query.strip()
    if not q:
        raise ValueError("News query must not be empty.")
    clamped = max(1, min(int(count), 10))

    searxng_url = os.environ.get("SEARXNG_URL", "").strip()
    tavily_key = os.environ.get("TAVILY_API_KEY", "").strip()
    brave_key = os.environ.get("BRAVE_API_KEY", "").strip()

    async with httpx.AsyncClient(timeout=15.0) as client:
        if searxng_url:
            backend = "searxng"
            results = await _search_searxng(
                client, searxng_url, q, count=clamped, categories="news"
            )
        elif tavily_key:
            backend = "tavily"
            results = await _search_tavily(client, tavily_key, q, count=clamped, topic="news")
        elif brave_key:
            backend = "brave"
            results = await _search_brave(client, brave_key, q, count=clamped, news=True)
        else:
            backend = "google_news_rss"
            results = await _search_google_news_rss(client, q, count=clamped)

    return {"query": q, "backend": backend, "count": len(results), "results": results}


@mcp.tool(annotations=_READ_ONLY)
async def fetch_page_text(url: str, max_chars: int = 8000) -> dict[str, Any]:
    """Fetch a public web page and extract readable plain text (SSRF-guarded, no browser needed)."""
    target = url.strip()
    if not target:
        raise ValueError("URL must not be empty.")
    limit = max(500, min(int(max_chars), 16000))

    async with httpx.AsyncClient(timeout=15.0) as client:
        final_url, content_type, raw_text = await _ssrf_safe_get(
            client, target, headers={"User-Agent": _USER_AGENT}
        )

    if "html" in content_type or "<html" in raw_text[:500].lower():
        parser = _PageTextParser()
        parser.feed(raw_text)
        parser.close()
        title = _clean_whitespace("".join(parser.title_parts))
        lines = [_clean_whitespace(line) for line in "".join(parser.text_parts).splitlines()]
        text = "\n".join(line for line in lines if line)
    else:
        title = ""
        text = raw_text.strip()

    truncated = len(text) > limit
    if truncated:
        text = text[:limit].rstrip() + "..."

    return {
        "url": final_url,
        "title": title,
        "char_count": len(text),
        "truncated": truncated,
        "content": text,
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
