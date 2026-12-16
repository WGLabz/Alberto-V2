"""Built-in stdio MCP server for zero-auth FX rates, Crypto, and Stock/ETF quotes.

Sources:
- FX: Frankfurter (ECB reference rates, https://api.frankfurter.dev/v1)
- Crypto: CoinGecko public API (https://api.coingecko.com/api/v3)
- Stocks / ETFs / Indices: Yahoo Finance chart JSON endpoint
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("markets")
_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)

_USER_AGENT = "Mozilla/5.0 (compatible; AlbertoButler/2.0; +https://github.com/alberto)"
_FRANKFURTER_BASE = "https://api.frankfurter.dev/v1"
_COINGECKO_PRICE_URL = "https://api.coingecko.com/api/v3/simple/price"
_YAHOO_CHART_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VALID_RANGES = frozenset({"5d", "1mo", "3mo", "6mo", "1y", "5y"})
_VALID_INTERVALS = frozenset({"1d", "1wk", "1mo"})

_CRYPTO_ALIASES: dict[str, str] = {
    "BTC": "bitcoin",
    "BITCOIN": "bitcoin",
    "ETH": "ethereum",
    "ETHEREUM": "ethereum",
    "SOL": "solana",
    "SOLANA": "solana",
    "DOGE": "dogecoin",
    "DOGECOIN": "dogecoin",
    "XRP": "ripple",
    "ADA": "cardano",
    "BNB": "binancecoin",
    "AVAX": "avalanche-2",
    "DOT": "polkadot",
    "MATIC": "matic-network",
    "POL": "matic-network",
    "LTC": "litecoin",
    "USDT": "tether",
    "USDC": "usd-coin",
}


_CRYPTO_ID_TO_TICKER: dict[str, str] = {
    "bitcoin": "BTC",
    "ethereum": "ETH",
    "solana": "SOL",
    "dogecoin": "DOGE",
    "ripple": "XRP",
    "cardano": "ADA",
    "binancecoin": "BNB",
    "avalanche-2": "AVAX",
    "polkadot": "DOT",
    "matic-network": "POL",
    "litecoin": "LTC",
    "tether": "USDT",
    "usd-coin": "USDC",
}


def _default_currency() -> str:
    raw = os.environ.get("DEFAULT_CURRENCY", "USD").strip().upper()
    return raw if len(raw) == 3 and raw.isalpha() else "USD"


def _resolve_crypto_id(symbol: str) -> str | None:
    s = symbol.strip()
    if s.lower().startswith("crypto:"):
        return s.split(":", 1)[1].strip().lower() or None
    return _CRYPTO_ALIASES.get(s.upper())


@mcp.tool(annotations=_READ_ONLY)
async def convert_currency(
    amount: float,
    from_currency: str,
    to_currency: str = "",
    date: str = "",
) -> dict[str, Any]:
    """Convert an amount between fiat currencies using ECB rates (Frankfurter).

    Leave `to_currency` empty to use `DEFAULT_CURRENCY`. Optional `date` as 'YYYY-MM-DD'.
    """
    src = from_currency.strip().upper()
    dst = (to_currency.strip().upper() or _default_currency())
    if len(src) != 3 or not src.isalpha() or len(dst) != 3 or not dst.isalpha():
        raise ValueError("Currency codes must be 3-letter ISO codes (e.g. USD, EUR, INR).")
    if amount < 0:
        raise ValueError("Amount must be non-negative.")

    date_part = "latest"
    if date.strip():
        if not _DATE_RE.match(date.strip()):
            raise ValueError("Date must use YYYY-MM-DD format.")
        date_part = date.strip()

    if src == dst:
        return {
            "amount": amount,
            "from": src,
            "to": dst,
            "rate": 1.0,
            "converted": round(amount, 4),
            "date": date_part,
        }

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{_FRANKFURTER_BASE}/{date_part}",
            params={"base": src, "symbols": dst},
            headers={"User-Agent": _USER_AGENT},
        )
        resp.raise_for_status()
        data = resp.json()

    rates = data.get("rates") or {}
    if dst not in rates:
        raise ValueError(f"Exchange rate not available for {src} -> {dst}.")
    rate = float(rates[dst])
    return {
        "amount": amount,
        "from": src,
        "to": dst,
        "rate": rate,
        "converted": round(amount * rate, 4),
        "date": data.get("date", date_part),
    }


@mcp.tool(annotations=_READ_ONLY)
async def list_fx_rates(base_currency: str = "", targets: str = "") -> dict[str, Any]:
    """List latest foreign exchange rates for a base currency (optional comma-separated targets)."""
    base = base_currency.strip().upper() or _default_currency()
    if len(base) != 3 or not base.isalpha():
        raise ValueError("Base currency must be a 3-letter ISO code (e.g. USD, EUR, INR).")

    params: dict[str, str] = {"base": base}
    cleaned_targets = [
        t.strip().upper()
        for t in (targets or "").split(",")
        if len(t.strip()) == 3 and t.strip().isalpha()
    ]
    if cleaned_targets:
        params["symbols"] = ",".join(cleaned_targets)

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{_FRANKFURTER_BASE}/latest",
            params=params,
            headers={"User-Agent": _USER_AGENT},
        )
        resp.raise_for_status()
        data = resp.json()

    return {
        "base": data.get("base", base),
        "date": data.get("date", ""),
        "rates": data.get("rates") or {},
    }


@mcp.tool(annotations=_READ_ONLY)
async def get_quote(symbol: str, currency: str = "") -> dict[str, Any]:
    """Get a live quote for a stock/ETF/index (AAPL, ^GSPC, RELIANCE.NS) or crypto (BTC, ETH)."""
    sym = symbol.strip()
    if not sym:
        raise ValueError("Symbol must not be empty.")

    crypto_id = _resolve_crypto_id(sym)
    if crypto_id:
        vs = (currency.strip() or _default_currency()).lower()
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                _COINGECKO_PRICE_URL,
                params={
                    "ids": crypto_id,
                    "vs_currencies": vs,
                    "include_24hr_change": "true",
                    "include_market_cap": "true",
                },
                headers={"User-Agent": _USER_AGENT},
            )
            resp.raise_for_status()
            data = resp.json()
        coin = data.get(crypto_id) or {}
        if vs not in coin:
            raise ValueError(f"Crypto quote not found for '{sym}' in {vs.upper()}.")
        change_pct = coin.get(f"{vs}_24h_change")
        return {
            "asset_type": "crypto",
            "symbol": _CRYPTO_ID_TO_TICKER.get(crypto_id, crypto_id.upper()),
            "coin_id": crypto_id,
            "currency": vs.upper(),
            "price": coin[vs],
            "change_24h_pct": round(float(change_pct), 2) if change_pct is not None else None,
            "market_cap": coin.get(f"{vs}_market_cap"),
        }

    ticker = sym.upper()
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{_YAHOO_CHART_BASE}/{ticker}",
            params={"range": "1d", "interval": "1d"},
            headers={"User-Agent": _USER_AGENT},
        )
        resp.raise_for_status()
        data = resp.json()

    results = (data.get("chart") or {}).get("result") or []
    if not results:
        raise ValueError(f"No market quote found for symbol '{ticker}'.")
    meta = results[0].get("meta") or {}
    price = meta.get("regularMarketPrice")
    prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
    change = None
    change_pct = None
    if price is not None and prev_close:
        change = round(float(price) - float(prev_close), 4)
        change_pct = round((change / float(prev_close)) * 100.0, 2)

    return {
        "asset_type": "equity",
        "symbol": meta.get("symbol", ticker),
        "name": meta.get("shortName") or meta.get("longName") or ticker,
        "exchange": meta.get("exchangeName", ""),
        "currency": meta.get("currency", ""),
        "price": price,
        "previous_close": prev_close,
        "change": change,
        "change_pct": change_pct,
        "day_high": meta.get("regularMarketDayHigh"),
        "day_low": meta.get("regularMarketDayLow"),
        "fifty_two_week_high": meta.get("fiftyTwoWeekHigh"),
        "fifty_two_week_low": meta.get("fiftyTwoWeekLow"),
    }


@mcp.tool(annotations=_READ_ONLY)
async def get_market_history(
    symbol: str,
    range: str = "1mo",
    interval: str = "1d",
) -> dict[str, Any]:
    """Fetch compact historical closing prices and period return for a stock/ETF/index ticker.

    `range`: '5d', '1mo', '3mo', '6mo', '1y', or '5y'. `interval`: '1d', '1wk', or '1mo'.
    """
    ticker = symbol.strip().upper()
    if not ticker:
        raise ValueError("Symbol must not be empty.")
    crypto_id = _resolve_crypto_id(symbol)
    if crypto_id:
        base_ticker = _CRYPTO_ID_TO_TICKER.get(crypto_id, crypto_id.upper())
        ticker = f"{base_ticker}-{_default_currency()}"
    rng = range.strip().lower()
    if rng not in _VALID_RANGES:
        raise ValueError(f"Unsupported range '{range}'. Choose from {sorted(_VALID_RANGES)}.")
    iv = interval.strip().lower()
    if iv not in _VALID_INTERVALS:
        raise ValueError(
            f"Unsupported interval '{interval}'. Choose from {sorted(_VALID_INTERVALS)}."
        )

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{_YAHOO_CHART_BASE}/{ticker}",
            params={"range": rng, "interval": iv},
            headers={"User-Agent": _USER_AGENT},
        )
        resp.raise_for_status()
        data = resp.json()

    results = (data.get("chart") or {}).get("result") or []
    if not results:
        raise ValueError(f"No history found for symbol '{ticker}'.")
    first = results[0]
    meta = first.get("meta") or {}
    timestamps = first.get("timestamp") or []
    quotes = ((first.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quotes.get("close") or []

    points: list[dict[str, Any]] = []
    for ts, close in zip(timestamps, closes, strict=False):
        if close is None:
            continue
        dt_str = datetime.fromtimestamp(int(ts), tz=UTC).strftime("%Y-%m-%d")
        points.append({"date": dt_str, "close": round(float(close), 4)})

    period_return_pct = None
    if len(points) >= 2 and points[0]["close"]:
        start_val = float(points[0]["close"])
        end_val = float(points[-1]["close"])
        period_return_pct = round(((end_val - start_val) / start_val) * 100.0, 2)

    return {
        "symbol": meta.get("symbol", ticker),
        "currency": meta.get("currency", ""),
        "range": rng,
        "interval": iv,
        "points_count": len(points),
        "period_return_pct": period_return_pct,
        "points": points[-60:],
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
