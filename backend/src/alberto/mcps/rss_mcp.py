"""Built-in stdio MCP server for RSS & Atom feed fetching, digests, and discovery.

Zero-auth, zero extra dependencies (`httpx` + stdlib XML/HTML parsers), SSRF-guarded.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import xml.etree.ElementTree as ET
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.core.ssrf import validate_outbound_url

mcp = MCPServer("rss_feeds")
_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)
_WRITE_SAFE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True)

_USER_AGENT = "Mozilla/5.0 (compatible; AlbertoButler/2.0; +https://github.com/alberto)"
_MAX_REDIRECTS = 3
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MB cap to prevent memory DoS
_DIGEST_CONCURRENCY = 5
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str, max_len: int = 400) -> str:
    clean = re.sub(r"\s+", " ", _TAG_RE.sub(" ", text or "")).strip()
    if len(clean) > max_len:
        return clean[:max_len].rstrip() + "..."
    return clean


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1].lower()
    return tag.lower()


def _child_text(elem: ET.Element, *names: str) -> str:
    wanted = set(names)
    for child in elem:
        if _local_name(child.tag) in wanted and child.text:
            return child.text.strip()
    return ""


def _parse_datetime(raw: str) -> datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    with suppress(TypeError, ValueError):
        dt = parsedate_to_datetime(s)
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    with suppress(TypeError, ValueError):
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        dt = datetime.fromisoformat(iso)
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    return None


def _parse_feed_xml(xml_text: str, feed_url: str) -> dict[str, Any]:
    if "<!ENTITY" in xml_text.upper():
        raise ValueError("Refusing XML feed containing entity declarations.")
    root = ET.fromstring(xml_text)  # noqa: S314 (DOCTYPE/ENTITY rejected above; Py3.12+ expat)
    root_name = _local_name(root.tag)
    items: list[dict[str, Any]] = []

    if root_name == "feed":
        # Atom feed
        feed_title = _strip_html(_child_text(root, "title"), 160)
        feed_link = feed_url
        for child in root:
            if _local_name(child.tag) == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").strip()
                if href and rel == "alternate":
                    feed_link = href
                    break
        for child in root:
            if _local_name(child.tag) != "entry":
                continue
            title = _strip_html(_child_text(child, "title"), 240)
            link = ""
            for sub in child:
                if _local_name(sub.tag) == "link":
                    href = (sub.attrib.get("href") or "").strip()
                    rel = (sub.attrib.get("rel") or "alternate").strip()
                    if href and (rel == "alternate" or not link):
                        link = href
            published_raw = _child_text(child, "published", "updated")
            dt = _parse_datetime(published_raw)
            summary = _strip_html(_child_text(child, "summary", "content"))
            items.append(
                {
                    "title": title,
                    "link": link,
                    "published": dt.isoformat() if dt else published_raw,
                    "_ts": dt.timestamp() if dt else 0.0,
                    "summary": summary,
                }
            )
        return {"title": feed_title, "link": feed_link, "items": items}

    # RSS 2.0 or RSS 1.0 (RDF)
    channel = None
    for child in root:
        if _local_name(child.tag) == "channel":
            channel = child
            break
    container = channel if channel is not None else root
    feed_title = _strip_html(_child_text(container, "title"), 160)
    feed_link = _child_text(container, "link") or feed_url

    raw_items = [c for c in container if _local_name(c.tag) == "item"]
    if not raw_items and container is not root:
        raw_items = [c for c in root if _local_name(c.tag) == "item"]

    for item in raw_items:
        title = _strip_html(_child_text(item, "title"), 240)
        link = _child_text(item, "link", "guid")
        published_raw = _child_text(item, "pubdate", "date", "published", "updated")
        dt = _parse_datetime(published_raw)
        summary = _strip_html(_child_text(item, "description", "encoded", "summary", "content"))
        items.append(
            {
                "title": title,
                "link": link,
                "published": dt.isoformat() if dt else published_raw,
                "_ts": dt.timestamp() if dt else 0.0,
                "summary": summary,
            }
        )

    return {"title": feed_title, "link": feed_link, "items": items}


class _FeedDiscoveryParser(HTMLParser):
    """Find <link rel="alternate" type="application/rss+xml|atom+xml"> tags in HTML."""

    _FEED_TYPES = frozenset(
        {"application/rss+xml", "application/atom+xml", "application/feed+json", "text/xml"}
    )

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self._base_url = base_url
        self.feeds: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "link":
            return
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}
        rel = attr_map.get("rel", "").lower()
        ftype = attr_map.get("type", "").lower().split(";")[0].strip()
        href = attr_map.get("href", "")
        if "alternate" in rel and ftype in self._FEED_TYPES and href:
            self.feeds.append(
                {
                    "title": attr_map.get("title", ""),
                    "url": urljoin(self._base_url, href),
                    "type": ftype,
                }
            )


async def _ssrf_safe_get(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    current = url.strip()
    for _ in range(_MAX_REDIRECTS + 1):
        validate_outbound_url(current)
        async with client.stream(
            "GET",
            current,
            headers={"User-Agent": _USER_AGENT},
            follow_redirects=False,
        ) as resp:
            if resp.is_redirect and resp.headers.get("location"):
                current = urljoin(current, resp.headers["location"])
                continue
            resp.raise_for_status()
            cl_raw = resp.headers.get("content-length")
            if cl_raw and cl_raw.isdigit() and int(cl_raw) > _MAX_RESPONSE_BYTES:
                raise ValueError(f"Feed exceeds {_MAX_RESPONSE_BYTES} byte limit.")
            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > _MAX_RESPONSE_BYTES:
                    raise ValueError(f"Feed exceeds {_MAX_RESPONSE_BYTES} byte limit.")
                chunks.append(chunk)
            encoding = resp.encoding or "utf-8"
            return current, b"".join(chunks).decode(encoding, errors="replace")
    raise ValueError(f"Too many redirects fetching '{url}'")


def _split_urls(raw: str) -> list[str]:
    parts = re.split(r"[\n,]+", raw or "")
    return [p.strip() for p in parts if p.strip()]


def _feeds_file_path() -> Path | None:
    explicit = os.environ.get("FEEDS_FILE", "").strip()
    if explicit:
        return Path(explicit)
    bot_dir = os.environ.get("ALBERTO_BOT_DATA_DIR", "").strip()
    if bot_dir:
        return Path(bot_dir) / "feeds.json"
    return None


def _load_saved_feeds() -> list[dict[str, Any]]:
    fpath = _feeds_file_path()
    if fpath is not None and fpath.is_file():
        with suppress(OSError, ValueError, TypeError):
            data = json.loads(fpath.read_text(encoding="utf-8"))
            feeds = data.get("feeds") if isinstance(data, dict) else None
            if isinstance(feeds, list):
                return [f for f in feeds if isinstance(f, dict) and f.get("url")]

    # Seed from DEFAULT_FEEDS if no saved file exists yet
    seeded: list[dict[str, Any]] = []
    for url in _split_urls(os.environ.get("DEFAULT_FEEDS", "")):
        seeded.append(
            {
                "url": url,
                "title": urlparse(url).hostname or url,
                "tags": [],
                "added_at": "",
            }
        )
    return seeded


def _save_feeds(feeds: list[dict[str, Any]]) -> Path:
    fpath = _feeds_file_path()
    if fpath is None:
        raise RuntimeError(
            "Feed storage path is not configured (set ALBERTO_BOT_DATA_DIR or FEEDS_FILE)."
        )
    fpath.parent.mkdir(parents=True, exist_ok=True)
    tmp = fpath.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"feeds": feeds}, indent=2), encoding="utf-8")
    os.replace(tmp, fpath)
    return fpath


@mcp.tool(annotations=_READ_ONLY)
async def list_feeds() -> dict[str, Any]:
    """List all saved RSS/Atom feed subscriptions for this bot."""
    feeds = _load_saved_feeds()
    fpath = _feeds_file_path()
    return {
        "storage_file": str(fpath) if fpath else None,
        "count": len(feeds),
        "feeds": feeds,
    }


@mcp.tool(annotations=_WRITE_SAFE)
async def add_feed(url: str, title: str = "", tags: str = "") -> dict[str, Any]:
    """Subscribe to an RSS/Atom feed URL and persist it in this bot's feeds.json.

    Validates the URL against SSRF and auto-detects the feed title when `title` is omitted.
    """
    target = url.strip()
    if not target:
        raise ValueError("Feed URL must not be empty.")
    validate_outbound_url(target)

    resolved_title = title.strip()
    if not resolved_title:
        with suppress(Exception):
            async with httpx.AsyncClient(timeout=10.0) as client:
                _, xml_text = await _ssrf_safe_get(client, target)
                parsed = _parse_feed_xml(xml_text, target)
                resolved_title = parsed.get("title", "").strip()
    if not resolved_title:
        resolved_title = urlparse(target).hostname or target

    tag_list = [t.strip().lower() for t in re.split(r"[,]+", tags or "") if t.strip()]
    feeds = _load_saved_feeds()

    for existing in feeds:
        if str(existing.get("url", "")).strip() == target:
            existing["title"] = resolved_title
            if tag_list:
                existing["tags"] = sorted(set(existing.get("tags") or []) | set(tag_list))
            _save_feeds(feeds)
            return {"status": "updated", "feed": existing, "total_feeds": len(feeds)}

    entry: dict[str, Any] = {
        "url": target,
        "title": resolved_title,
        "tags": sorted(set(tag_list)),
        "added_at": datetime.now(UTC).isoformat(),
    }
    feeds.append(entry)
    _save_feeds(feeds)
    return {"status": "added", "feed": entry, "total_feeds": len(feeds)}


@mcp.tool(annotations=_WRITE_SAFE)
async def remove_feed(url_or_title: str) -> dict[str, Any]:
    """Remove a saved RSS/Atom feed subscription by exact URL or title."""
    needle = url_or_title.strip()
    if not needle:
        raise ValueError("Provide a feed URL or title to remove.")
    needle_low = needle.lower()

    feeds = _load_saved_feeds()
    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    for entry in feeds:
        url_val = str(entry.get("url", "")).strip()
        title_val = str(entry.get("title", "")).strip()
        if url_val == needle or title_val.lower() == needle_low:
            removed.append(entry)
        else:
            kept.append(entry)

    if not removed:
        return {"status": "not_found", "query": needle, "total_feeds": len(feeds)}

    _save_feeds(kept)
    return {"status": "removed", "removed": removed, "total_feeds": len(kept)}


@mcp.tool(annotations=_READ_ONLY)
async def fetch_feed(url: str, limit: int = 10, since_hours: int = 0) -> dict[str, Any]:
    """Fetch and parse an RSS or Atom feed URL (SSRF-guarded).

    Set `since_hours > 0` to keep only items published within the last N hours.
    """
    target = url.strip()
    if not target:
        raise ValueError("Feed URL must not be empty.")
    clamped_limit = max(1, min(int(limit), 30))
    cutoff_ts = (
        (datetime.now(UTC) - timedelta(hours=int(since_hours))).timestamp()
        if int(since_hours) > 0
        else 0.0
    )

    async with httpx.AsyncClient(timeout=15.0) as client:
        final_url, xml_text = await _ssrf_safe_get(client, target)
        parsed = _parse_feed_xml(xml_text, final_url)

    filtered: list[dict[str, str]] = []
    for entry in parsed["items"]:
        ts = float(entry.get("_ts", 0.0))
        if cutoff_ts and ts and ts < cutoff_ts:
            continue
        filtered.append(
            {
                "title": entry["title"],
                "link": entry["link"],
                "published": entry["published"],
                "summary": entry["summary"],
            }
        )
        if len(filtered) >= clamped_limit:
            break

    return {
        "url": final_url,
        "title": parsed["title"],
        "link": parsed["link"],
        "count": len(filtered),
        "items": filtered,
    }


@mcp.tool(annotations=_READ_ONLY)
async def fetch_digest(
    urls: str = "",
    since_hours: int = 24,
    limit_per_feed: int = 5,
    tag: str = "",
) -> dict[str, Any]:
    """Fetch a combined newest-first digest across multiple RSS/Atom feed URLs.

    Pass comma- or newline-separated `urls`, or leave empty to use saved feeds / `DEFAULT_FEEDS`.
    Optional `tag` filters saved feeds by tag (e.g. 'tech', 'news').
    """
    explicit_urls = _split_urls(urls)
    tag_filter = tag.strip().lower()
    if explicit_urls:
        feed_urls = explicit_urls
    else:
        saved = _load_saved_feeds()
        if tag_filter:
            saved = [
                f
                for f in saved
                if tag_filter in [str(t).lower() for t in (f.get("tags") or [])]
            ]
        feed_urls = [str(f["url"]) for f in saved]

    if not feed_urls:
        if tag_filter:
            raise ValueError(f"No saved feeds matched tag '{tag_filter}'.")
        raise ValueError("No feed URLs provided and no saved feeds are configured.")

    per_feed = max(1, min(int(limit_per_feed), 15))
    cutoff_ts = (
        (datetime.now(UTC) - timedelta(hours=int(since_hours))).timestamp()
        if int(since_hours) > 0
        else 0.0
    )

    combined: list[tuple[float, dict[str, str]]] = []
    errors: list[dict[str, str]] = []
    target_urls = feed_urls[:15]
    sem = asyncio.Semaphore(_DIGEST_CONCURRENCY)

    async def _fetch_one(client: httpx.AsyncClient, feed_url: str) -> None:
        async with sem:
            try:
                final_url, xml_text = await _ssrf_safe_get(client, feed_url)
                parsed = _parse_feed_xml(xml_text, final_url)
                feed_title = parsed["title"] or final_url
                added = 0
                for entry in parsed["items"]:
                    ts = float(entry.get("_ts", 0.0))
                    if cutoff_ts and ts and ts < cutoff_ts:
                        continue
                    combined.append(
                        (
                            ts,
                            {
                                "feed": feed_title,
                                "title": entry["title"],
                                "link": entry["link"],
                                "published": entry["published"],
                                "summary": entry["summary"],
                            },
                        )
                    )
                    added += 1
                    if added >= per_feed:
                        break
            except Exception as exc:
                errors.append({"url": feed_url, "error": str(exc)})

    async with httpx.AsyncClient(timeout=15.0) as client:
        await asyncio.gather(*(_fetch_one(client, u) for u in target_urls))

    combined.sort(key=lambda pair: pair[0], reverse=True)
    items = [item for _, item in combined]
    return {
        "feeds_checked": len(target_urls),
        "tag": tag_filter or None,
        "total_items": len(items),
        "errors": errors,
        "items": items,
    }


@mcp.tool(annotations=_READ_ONLY)
async def discover_feed(site_url: str) -> dict[str, Any]:
    """Discover RSS/Atom feed URLs advertised in a website's HTML <head>."""
    target = site_url.strip()
    if not target:
        raise ValueError("Site URL must not be empty.")

    async with httpx.AsyncClient(timeout=15.0) as client:
        final_url, html_text = await _ssrf_safe_get(client, target)
        parser = _FeedDiscoveryParser(final_url)
        parser.feed(html_text)
        parser.close()

    return {"site_url": final_url, "count": len(parser.feeds), "feeds": parser.feeds}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
