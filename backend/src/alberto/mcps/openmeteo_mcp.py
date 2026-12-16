"""Open-Meteo stdio MCP server for current weather, forecasts, geocoding, and air quality."""

from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("open_meteo")
_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)

_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

_WMO_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _describe_wmo(code: Any) -> str:
    try:
        return _WMO_CODES.get(int(code), f"Weather code {code}")
    except (TypeError, ValueError):
        return "Unknown"


def _resolve_unit(unit: str) -> str:
    raw = (unit or os.environ.get("TEMPERATURE_UNIT", "celsius")).strip().lower()
    if raw in ("f", "fahrenheit"):
        return "fahrenheit"
    return "celsius"


def _aqi_category(us_aqi: Any) -> str:
    try:
        val = float(us_aqi)
    except (TypeError, ValueError):
        return "Unknown"
    if val <= 50:
        return "Good"
    if val <= 100:
        return "Moderate"
    if val <= 150:
        return "Unhealthy for Sensitive Groups"
    if val <= 200:
        return "Unhealthy"
    if val <= 300:
        return "Very Unhealthy"
    return "Hazardous"


async def _resolve_location(
    client: httpx.AsyncClient,
    location: str,
) -> tuple[float, float, str, str]:
    """Resolve 'lat,lon' or a place name (or DEFAULT_LOCATION) into (lat, lon, label, timezone)."""
    query = (location or os.environ.get("DEFAULT_LOCATION", "")).strip()
    if not query:
        raise ValueError(
            "Location is required (provide a city name, 'lat,lon', or configure DEFAULT_LOCATION)."
        )

    parts = [p.strip() for p in query.split(",") if p.strip()]
    if len(parts) >= 2:
        try:
            lat, lon = float(parts[-2]), float(parts[-1])
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                label = ", ".join(parts[:-2]) if len(parts) > 2 else f"{lat:.4f}, {lon:.4f}"
                return lat, lon, label, "auto"
        except ValueError:
            pass

    resp = await client.get(
        _GEOCODE_URL,
        params={"name": query, "count": 1, "language": "en", "format": "json"},
    )
    resp.raise_for_status()
    results = resp.json().get("results") or []
    if not results:
        raise ValueError(f"Could not find location: '{query}'")
    top = results[0]
    label_parts = [p for p in (top.get("name"), top.get("admin1"), top.get("country")) if p]
    label = ", ".join(str(p) for p in label_parts) or query
    tz = str(top.get("timezone") or "auto")
    return float(top["latitude"]), float(top["longitude"]), label, tz


@mcp.tool(annotations=_READ_ONLY)
async def geocode_location(query: str, limit: int = 3) -> dict[str, Any]:
    """Search for a city or place name and return matching coordinates, country, and timezone."""
    clean = query.strip()
    if not clean:
        raise ValueError("query must not be empty.")
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            _GEOCODE_URL,
            params={
                "name": clean,
                "count": max(1, min(limit, 5)),
                "language": "en",
                "format": "json",
            },
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        return {
            "query": clean,
            "matches": [
                {
                    "name": r.get("name", ""),
                    "region": r.get("admin1", ""),
                    "country": r.get("country", ""),
                    "lat": r.get("latitude"),
                    "lon": r.get("longitude"),
                    "timezone": r.get("timezone", ""),
                }
                for r in results
            ],
        }


@mcp.tool(annotations=_READ_ONLY)
async def get_current_weather(location: str = "", unit: str = "") -> dict[str, Any]:
    """Get current weather and today's high/low.

    Leave `location` empty ("") to use the user's configured default home city.
    NEVER guess or invent a city name (like New York or London) if none was mentioned.
    """
    temp_unit = _resolve_unit(unit)
    async with httpx.AsyncClient(timeout=15.0) as client:
        lat, lon, label, tz = await _resolve_location(client, location)
        resp = await client.get(
            _FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "timezone": tz,
                "temperature_unit": temp_unit,
                "forecast_days": 1,
                "current": ",".join(
                    [
                        "temperature_2m",
                        "relative_humidity_2m",
                        "apparent_temperature",
                        "is_day",
                        "precipitation",
                        "weather_code",
                        "wind_speed_10m",
                        "wind_direction_10m",
                    ]
                ),
                "daily": (
                    "temperature_2m_max,temperature_2m_min,"
                    "sunrise,sunset,precipitation_probability_max"
                ),
            },
        )
        resp.raise_for_status()
        data = resp.json()
        cur = data.get("current") or {}
        daily = data.get("daily") or {}
        units = data.get("current_units") or {}
        return {
            "location": label,
            "coordinates": {"lat": lat, "lon": lon},
            "timezone": data.get("timezone", tz),
            "observed_at": cur.get("time", ""),
            "condition": _describe_wmo(cur.get("weather_code")),
            "temperature": cur.get("temperature_2m"),
            "feels_like": cur.get("apparent_temperature"),
            "temperature_unit": units.get(
                "temperature_2m", "°C" if temp_unit == "celsius" else "°F"
            ),
            "humidity_pct": cur.get("relative_humidity_2m"),
            "precipitation_mm": cur.get("precipitation"),
            "wind_speed_kmh": cur.get("wind_speed_10m"),
            "wind_direction_deg": cur.get("wind_direction_10m"),
            "is_day": bool(cur.get("is_day", 1)),
            "today": {
                "high": (daily.get("temperature_2m_max") or [None])[0],
                "low": (daily.get("temperature_2m_min") or [None])[0],
                "precip_probability_pct": (daily.get("precipitation_probability_max") or [None])[0],
                "sunrise": (daily.get("sunrise") or [None])[0],
                "sunset": (daily.get("sunset") or [None])[0],
            },
        }


@mcp.tool(annotations=_READ_ONLY)
async def get_weather_forecast(
    location: str = "",
    days: int = 5,
    unit: str = "",
) -> dict[str, Any]:
    """Get a daily weather forecast (1 to 14 days).

    Leave `location` empty ("") to use the user's configured default home city.
    NEVER guess or invent a city name if none was mentioned.
    """
    temp_unit = _resolve_unit(unit)
    clamped_days = max(1, min(int(days), 14))
    async with httpx.AsyncClient(timeout=15.0) as client:
        lat, lon, label, tz = await _resolve_location(client, location)
        resp = await client.get(
            _FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "timezone": tz,
                "temperature_unit": temp_unit,
                "forecast_days": clamped_days,
                "daily": ",".join(
                    [
                        "weather_code",
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_sum",
                        "precipitation_probability_max",
                        "wind_speed_10m_max",
                        "uv_index_max",
                    ]
                ),
            },
        )
        resp.raise_for_status()
        data = resp.json()
        daily = data.get("daily") or {}
        units = data.get("daily_units") or {}
        dates = daily.get("time") or []
        forecast = []
        for idx, date_str in enumerate(dates):
            codes = daily.get("weather_code") or []
            highs = daily.get("temperature_2m_max") or []
            lows = daily.get("temperature_2m_min") or []
            precip_sum = daily.get("precipitation_sum") or []
            precip_prob = daily.get("precipitation_probability_max") or []
            wind_max = daily.get("wind_speed_10m_max") or []
            uv_max = daily.get("uv_index_max") or []
            forecast.append(
                {
                    "date": date_str,
                    "condition": _describe_wmo(codes[idx] if idx < len(codes) else None),
                    "high": highs[idx] if idx < len(highs) else None,
                    "low": lows[idx] if idx < len(lows) else None,
                    "precip_probability_pct": precip_prob[idx] if idx < len(precip_prob) else None,
                    "precip_mm": precip_sum[idx] if idx < len(precip_sum) else None,
                    "wind_max_kmh": wind_max[idx] if idx < len(wind_max) else None,
                    "uv_index_max": uv_max[idx] if idx < len(uv_max) else None,
                }
            )
        return {
            "location": label,
            "timezone": data.get("timezone", tz),
            "temperature_unit": units.get(
                "temperature_2m_max", "°C" if temp_unit == "celsius" else "°F"
            ),
            "days": len(forecast),
            "forecast": forecast,
        }


@mcp.tool(annotations=_READ_ONLY)
async def get_air_quality(location: str = "") -> dict[str, Any]:
    """Get current Air Quality Index (US & EU AQI), PM2.5, PM10, and UV index.

    Leave `location` empty ("") to use the user's configured default home city.
    NEVER guess or invent a city name if none was mentioned.
    """
    async with httpx.AsyncClient(timeout=15.0) as client:
        lat, lon, label, tz = await _resolve_location(client, location)
        resp = await client.get(
            _AIR_QUALITY_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "timezone": tz,
                "current": "us_aqi,european_aqi,pm2_5,pm10,uv_index",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        cur = data.get("current") or {}
        us_aqi = cur.get("us_aqi")
        return {
            "location": label,
            "timezone": data.get("timezone", tz),
            "observed_at": cur.get("time", ""),
            "us_aqi": us_aqi,
            "category": _aqi_category(us_aqi),
            "european_aqi": cur.get("european_aqi"),
            "pm2_5_ugm3": cur.get("pm2_5"),
            "pm10_ugm3": cur.get("pm10"),
            "uv_index": cur.get("uv_index"),
        }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
