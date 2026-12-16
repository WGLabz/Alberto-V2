"""Hermetic unit & stdio discovery tests for built-in Web Search, RSS, and Markets MCP servers."""

from __future__ import annotations

import json
import sys
from typing import Any

import httpx
import pytest

from alberto.agents.templates.loader import render_provider_templates
from alberto.core.ssrf import SSRFBlockedError
from alberto.mcps import markets_mcp, rss_mcp, web_search_mcp
from alberto.models.domain.mcp import MCPServerConfig
from alberto.provisioning.catalog import get_provider_preset
from alberto.provisioning.service import ProvisioningService


def _patch_module_httpx(
    monkeypatch: pytest.MonkeyPatch,
    module: Any,
    handler: Any,
) -> None:
    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def _client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(module.httpx, "AsyncClient", _client_factory)


# ---------------------------------------------------------------------------
# 1. Web Search MCP
# ---------------------------------------------------------------------------


def _mock_web_search_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "html.duckduckgo.com" in url:
        body_text = request.content.decode("utf-8", errors="ignore")
        if "rate-limit-test" in body_text:
            return httpx.Response(202, text="<html>challenge</html>")
        html = """
        <html><body>
          <div class="result">
            <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa">Example Alpha</a>
            <a class="result__snippet">First snippet text.</a>
          </div>
          <div class="result">
            <a class="result__a" href="https://example.org/b">Example Beta</a>
            <div class="result__snippet">Second snippet text.</div>
          </div>
        </body></html>
        """
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})
    if "news.google.com/rss/search" in url:
        rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>News</title>
          <item>
            <title>AI Butler Launches</title>
            <link>https://news.example.com/1</link>
            <pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate>
            <source>Tech Daily</source>
          </item>
        </channel></rss>"""
        return httpx.Response(200, text=rss, headers={"content-type": "application/xml"})
    if "searx.local" in url:
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "SearX Hit", "url": "https://searx.example/1", "content": "Clean hit"}
                ]
            },
        )
    if "example.com/huge" in url:
        return httpx.Response(
            200,
            text="x",
            headers={"content-type": "text/html", "content-length": str(5 * 1024 * 1024)},
        )
    if "example.com/article" in url:
        html = (
            "<html><head><title>Test Article</title><style>body{color:red}</style></head>"
            "<body><script>alert(1)</script><h1>Headline</h1><p>Body paragraph text.</p></body></html>"
        )
        return httpx.Response(200, text=html, headers={"content-type": "text/html; charset=utf-8"})
    return httpx.Response(404)


@pytest.mark.asyncio
async def test_web_search_ddg_news_searxng_and_ssrf(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_module_httpx(monkeypatch, web_search_mcp, _mock_web_search_handler)
    for var in ("SEARXNG_URL", "TAVILY_API_KEY", "BRAVE_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    res = await web_search_mcp.search_web("alberto butler", count=5)
    assert res["backend"] == "duckduckgo"
    assert res["count"] == 2
    assert res["results"][0]["url"] == "https://example.com/a"
    assert res["results"][0]["title"] == "Example Alpha"

    news = await web_search_mcp.search_news("alberto", count=3)
    assert news["backend"] == "google_news_rss"
    assert news["count"] == 1
    assert news["results"][0]["title"] == "AI Butler Launches"

    monkeypatch.setenv("SEARXNG_URL", "http://searx.local:8080")
    sx = await web_search_mcp.search_web("local search")
    assert sx["backend"] == "searxng"
    assert sx["results"][0]["title"] == "SearX Hit"

    # SSRF guard blocks private/loopback URLs
    with pytest.raises(SSRFBlockedError):
        await web_search_mcp.fetch_page_text("http://127.0.0.1:8000/secret")

    # Public page extraction strips script/style and enforces 2 MB cap
    monkeypatch.setattr(web_search_mcp, "validate_outbound_url", lambda u: u)
    page = await web_search_mcp.fetch_page_text("https://example.com/article")
    assert page["title"] == "Test Article"
    assert "Headline" in page["content"]
    assert "Body paragraph text." in page["content"]
    assert "alert(1)" not in page["content"]
    assert "color:red" not in page["content"]

    with pytest.raises(ValueError, match="byte limit"):
        await web_search_mcp.fetch_page_text("https://example.com/huge")

    # DDG HTTP 202 surfaces explicit rate-limit warning
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    limited = await web_search_mcp.search_web("rate-limit-test")
    assert limited["count"] == 0
    assert "rate-limited" in limited.get("warning", "").lower()


# ---------------------------------------------------------------------------
# 2. RSS / Atom Feeds MCP
# ---------------------------------------------------------------------------


def _mock_rss_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url.endswith("/rss.xml"):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <title>Sample Blog</title>
          <link>https://blog.example.com</link>
          <item>
            <title>Post One</title>
            <link>https://blog.example.com/1</link>
            <pubDate>Wed, 16 Dec 2026 12:00:00 GMT</pubDate>
            <description><![CDATA[<p>Hello <b>world</b></p>]]></description>
          </item>
        </channel></rss>"""
        return httpx.Response(200, text=xml, headers={"content-type": "application/rss+xml"})
    if url.endswith("/atom.xml"):
        xml = """<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <title>Atom Feed</title>
          <link href="https://atom.example.com" rel="alternate"/>
          <entry>
            <title>Atom Entry</title>
            <link href="https://atom.example.com/e1" rel="alternate"/>
            <updated>2026-12-16T15:00:00Z</updated>
            <summary>Summary from Atom.</summary>
          </entry>
        </feed>"""
        return httpx.Response(200, text=xml, headers={"content-type": "application/atom+xml"})
    if url == "https://blog.example.com":
        html = (
            '<html><head><link rel="alternate" type="application/rss+xml" '
            'title="Main RSS" href="/rss.xml"></head><body>Hi</body></html>'
        )
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})
    return httpx.Response(404)


@pytest.mark.asyncio
async def test_rss_fetch_digest_discover_and_ssrf(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_module_httpx(monkeypatch, rss_mcp, _mock_rss_handler)
    monkeypatch.setenv("ALBERTO_BOT_DATA_DIR", str(tmp_path))

    with pytest.raises(SSRFBlockedError):
        await rss_mcp.fetch_feed("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(SSRFBlockedError):
        await rss_mcp.add_feed("http://127.0.0.1:8080/private.xml")

    monkeypatch.setattr(rss_mcp, "validate_outbound_url", lambda u: u)

    rss_out = await rss_mcp.fetch_feed("https://blog.example.com/rss.xml")
    assert rss_out["title"] == "Sample Blog"
    assert rss_out["items"][0]["summary"] == "Hello world"

    # Seed via DEFAULT_FEEDS, then persist via add_feed / remove_feed
    monkeypatch.setenv("DEFAULT_FEEDS", "https://blog.example.com/rss.xml")
    listed_seed = await rss_mcp.list_feeds()
    assert listed_seed["count"] == 1

    added = await rss_mcp.add_feed("https://atom.example.com/atom.xml", tags="tech,news")
    assert added["status"] == "added"
    assert added["feed"]["title"] == "Atom Feed"
    assert added["feed"]["tags"] == ["news", "tech"]
    assert (tmp_path / "feeds.json").is_file()

    digest = await rss_mcp.fetch_digest(since_hours=0)
    assert digest["feeds_checked"] == 2
    assert digest["total_items"] == 2
    # Atom entry (15:00) sorts ahead of RSS entry (12:00)
    assert digest["items"][0]["title"] == "Atom Entry"
    assert digest["items"][1]["title"] == "Post One"

    # Tag-filtered digest pulls only matching saved feeds
    tech_digest = await rss_mcp.fetch_digest(since_hours=0, tag="tech")
    assert tech_digest["feeds_checked"] == 1
    assert tech_digest["tag"] == "tech"
    assert tech_digest["items"][0]["title"] == "Atom Entry"

    removed = await rss_mcp.remove_feed("Atom Feed")
    assert removed["status"] == "removed"
    assert removed["total_feeds"] == 1

    disc = await rss_mcp.discover_feed("https://blog.example.com")
    assert disc["count"] == 1
    assert disc["feeds"][0]["url"] == "https://blog.example.com/rss.xml"


# ---------------------------------------------------------------------------
# 3. Markets & FX MCP
# ---------------------------------------------------------------------------


def _mock_markets_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "api.frankfurter.dev" in url:
        return httpx.Response(
            200,
            json={"base": "USD", "date": "2026-12-16", "rates": {"INR": 84.5, "EUR": 0.92}},
        )
    if "api.coingecko.com" in url:
        return httpx.Response(
            200,
            json={
                "bitcoin": {
                    "usd": 98500.0,
                    "usd_24h_change": 2.345,
                    "usd_market_cap": 1_940_000_000_000,
                }
            },
        )
    if "query1.finance.yahoo.com/v8/finance/chart/BTC-USD" in url:
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {"symbol": "BTC-USD", "currency": "USD"},
                            "timestamp": [1734220800, 1734307200],
                            "indicators": {"quote": [{"close": [90000.0, 99000.0]}]},
                        }
                    ]
                }
            },
        )
    if "query1.finance.yahoo.com/v8/finance/chart/AAPL" in url:
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "symbol": "AAPL",
                                "shortName": "Apple Inc.",
                                "exchangeName": "NMS",
                                "currency": "USD",
                                "regularMarketPrice": 240.0,
                                "chartPreviousClose": 235.0,
                                "regularMarketDayHigh": 241.5,
                                "regularMarketDayLow": 236.0,
                            },
                            "timestamp": [1734220800, 1734307200],
                            "indicators": {"quote": [{"close": [200.0, 240.0]}]},
                        }
                    ]
                }
            },
        )
    return httpx.Response(404)


@pytest.mark.asyncio
async def test_markets_fx_crypto_and_equities(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_module_httpx(monkeypatch, markets_mcp, _mock_markets_handler)
    monkeypatch.setenv("DEFAULT_CURRENCY", "USD")

    fx = await markets_mcp.convert_currency(100, "USD", "INR")
    assert fx["rate"] == 84.5
    assert fx["converted"] == 8450.0

    rates = await markets_mcp.list_fx_rates("USD", "INR,EUR")
    assert rates["rates"]["EUR"] == 0.92

    btc = await markets_mcp.get_quote("BTC")
    assert btc["asset_type"] == "crypto"
    assert btc["price"] == 98500.0
    assert btc["change_24h_pct"] == 2.35

    aapl = await markets_mcp.get_quote("AAPL")
    assert aapl["asset_type"] == "equity"
    assert aapl["price"] == 240.0
    assert aapl["change"] == 5.0
    assert aapl["change_pct"] == 2.13

    hist = await markets_mcp.get_market_history("AAPL", range="1mo", interval="1d")
    assert hist["points_count"] == 2
    assert hist["period_return_pct"] == 20.0

    btc_hist = await markets_mcp.get_market_history("BTC", range="1mo", interval="1d")
    assert btc_hist["symbol"] == "BTC-USD"
    assert btc_hist["period_return_pct"] == 10.0


# ---------------------------------------------------------------------------
# 4. Catalog Presets, Shipped Templates & Real Stdio Discovery
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider_id", "module_name", "expected_tools", "write_tools"),
    [
        (
            "web_search",
            "alberto.mcps.web_search_mcp",
            {"search_web", "search_news", "fetch_page_text"},
            set(),
        ),
        (
            "rss_feeds",
            "alberto.mcps.rss_mcp",
            {"fetch_feed", "fetch_digest", "discover_feed", "list_feeds", "add_feed", "remove_feed"},
            {"add_feed", "remove_feed"},
        ),
        (
            "markets",
            "alberto.mcps.markets_mcp",
            {"convert_currency", "list_fx_rates", "get_quote", "get_market_history"},
            set(),
        ),
    ],
)
@pytest.mark.asyncio
async def test_builtin_stdio_presets_templates_and_discovery(
    tmp_path: Any,
    provider_id: str,
    module_name: str,
    expected_tools: set[str],
    write_tools: set[str],
) -> None:
    preset = get_provider_preset(provider_id)
    assert preset is not None
    assert preset.auth_method == "none"
    assert preset.default_transport == "stdio"

    rendered = render_provider_templates(provider_id, display_label=preset.default_display_label)
    assert rendered is not None
    files, hashes = rendered
    assert set(files.keys()) == {"prompt.md", "skills.md", "soul.md"}
    assert set(hashes.keys()) == {"prompt.md", "skills.md", "soul.md"}

    cfg = MCPServerConfig(
        server_id=provider_id,
        transport="stdio",
        command=sys.executable,
        args=["-m", module_name],
    )
    svc = ProvisioningService(registry_db_path=tmp_path / "registry.db")
    tools = await svc.discover_mcp_tools(cfg)
    assert {t.tool_name for t in tools} == expected_tools
    for t in tools:
        if t.tool_name in write_tools:
            assert t.read_only_hint is False
        else:
            assert t.read_only_hint is True, f"{t.tool_name} must declare readOnlyHint=True"
        assert t.destructive_hint is False
        assert isinstance(json.loads(json.dumps(t.input_schema)), dict)
