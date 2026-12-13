"""Hermetic unit & stdio discovery tests for the built-in Open-Meteo Weather MCP server."""

from __future__ import annotations

import json
import sys
from typing import Any

import httpx
import pytest

from alberto.mcps import openmeteo_mcp
from alberto.models.domain.mcp import MCPServerConfig
from alberto.provisioning.service import ProvisioningService


def _mock_openmeteo_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "geocoding-api.open-meteo.com" in url:
        name = request.url.params.get("name", "")
        if name.lower() == "nowhereville":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "name": "Zurich",
                        "admin1": "Zurich",
                        "country": "Switzerland",
                        "latitude": 47.36667,
                        "longitude": 8.55,
                        "timezone": "Europe/Zurich",
                    }
                ]
            },
        )
    if "api.open-meteo.com/v1/forecast" in url:
        unit = request.url.params.get("temperature_unit", "celsius")
        unit_sym = "°F" if unit == "fahrenheit" else "°C"
        days = int(request.url.params.get("forecast_days", "1"))
        return httpx.Response(
            200,
            json={
                "timezone": "Europe/Zurich",
                "current_units": {"temperature_2m": unit_sym},
                "daily_units": {"temperature_2m_max": unit_sym},
                "current": {
                    "time": "2026-12-13T12:00",
                    "temperature_2m": 4.5 if unit == "celsius" else 40.1,
                    "apparent_temperature": 2.0 if unit == "celsius" else 35.6,
                    "relative_humidity_2m": 78,
                    "is_day": 1,
                    "precipitation": 0.2,
                    "weather_code": 61,
                    "wind_speed_10m": 12.4,
                    "wind_direction_10m": 240,
                },
                "daily": {
                    "time": [f"2026-12-{13 + i:02d}" for i in range(days)],
                    "weather_code": [61 + (i % 3) for i in range(days)],
                    "temperature_2m_max": [7.0 + i for i in range(days)],
                    "temperature_2m_min": [1.0 + i for i in range(days)],
                    "precipitation_sum": [1.5 for _ in range(days)],
                    "precipitation_probability_max": [65 for _ in range(days)],
                    "wind_speed_10m_max": [18.0 for _ in range(days)],
                    "uv_index_max": [2.1 for _ in range(days)],
                    "sunrise": ["2026-12-13T08:04" for _ in range(days)],
                    "sunset": ["2026-12-13T16:36" for _ in range(days)],
                },
            },
        )
    if "air-quality-api.open-meteo.com" in url:
        return httpx.Response(
            200,
            json={
                "timezone": "Europe/Zurich",
                "current": {
                    "time": "2026-12-13T12:00",
                    "us_aqi": 32,
                    "european_aqi": 24,
                    "pm2_5": 6.4,
                    "pm10": 11.2,
                    "uv_index": 1.4,
                },
            },
        )
    return httpx.Response(404, json={"error": "unexpected url"})


def _patch_httpx(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(_mock_openmeteo_handler)
    real_async_client = httpx.AsyncClient

    def _client_factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(openmeteo_mcp.httpx, "AsyncClient", _client_factory)


@pytest.mark.asyncio
async def test_geocode_location_and_current_weather(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_httpx(monkeypatch)

    geo = await openmeteo_mcp.geocode_location("Zurich")
    assert geo["query"] == "Zurich"
    assert len(geo["matches"]) == 1
    assert geo["matches"][0]["country"] == "Switzerland"

    cur = await openmeteo_mcp.get_current_weather("Zurich")
    assert cur["location"] == "Zurich, Switzerland" or "Zurich" in cur["location"]
    assert cur["condition"] == "Slight rain"
    assert cur["temperature"] == 4.5
    assert cur["temperature_unit"] == "°C"
    assert cur["today"]["high"] == 7.0
    assert cur["today"]["precip_probability_pct"] == 65


@pytest.mark.asyncio
async def test_current_weather_uses_env_defaults_and_fahrenheit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_httpx(monkeypatch)
    monkeypatch.setenv("DEFAULT_LOCATION", "47.37,8.55")
    monkeypatch.setenv("TEMPERATURE_UNIT", "fahrenheit")

    cur = await openmeteo_mcp.get_current_weather()
    assert cur["coordinates"] == {"lat": 47.37, "lon": 8.55}
    assert cur["temperature_unit"] == "°F"
    assert cur["temperature"] == 40.1


@pytest.mark.asyncio
async def test_forecast_clamps_days_and_air_quality_categorizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_httpx(monkeypatch)

    fc = await openmeteo_mcp.get_weather_forecast("Zurich", days=99)
    assert fc["days"] == 14
    assert len(fc["forecast"]) == 14
    assert fc["forecast"][0]["condition"] == "Slight rain"

    fc_min = await openmeteo_mcp.get_weather_forecast("Zurich", days=0)
    assert fc_min["days"] == 1

    aq = await openmeteo_mcp.get_air_quality("Zurich")
    assert aq["us_aqi"] == 32
    assert aq["category"] == "Good"
    assert aq["pm2_5_ugm3"] == 6.4


@pytest.mark.asyncio
async def test_openmeteo_error_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_httpx(monkeypatch)
    monkeypatch.delenv("DEFAULT_LOCATION", raising=False)

    with pytest.raises(ValueError, match="Location is required"):
        await openmeteo_mcp.get_current_weather("")

    with pytest.raises(ValueError, match="Could not find location"):
        await openmeteo_mcp.get_current_weather("nowhereville")

    with pytest.raises(ValueError, match="must not be empty"):
        await openmeteo_mcp.geocode_location("   ")


def test_wmo_and_aqi_helpers() -> None:
    assert openmeteo_mcp._describe_wmo(0) == "Clear sky"
    assert openmeteo_mcp._describe_wmo(95) == "Thunderstorm"
    assert openmeteo_mcp._describe_wmo(999) == "Weather code 999"
    assert openmeteo_mcp._aqi_category(25) == "Good"
    assert openmeteo_mcp._aqi_category(75) == "Moderate"
    assert openmeteo_mcp._aqi_category(125) == "Unhealthy for Sensitive Groups"
    assert openmeteo_mcp._aqi_category(175) == "Unhealthy"
    assert openmeteo_mcp._aqi_category(250) == "Very Unhealthy"
    assert openmeteo_mcp._aqi_category(350) == "Hazardous"


@pytest.mark.asyncio
async def test_openmeteo_stdio_mcp_discovers_all_tools(tmp_path: Any) -> None:
    """Spawn the real local openmeteo_mcp stdio server and verify MCP tool discovery."""
    cfg = MCPServerConfig(
        server_id="open_meteo",
        transport="stdio",
        command=sys.executable,
        args=["-m", "alberto.mcps.openmeteo_mcp"],
    )
    svc = ProvisioningService(registry_db_path=tmp_path / "registry.db")
    tools = await svc.discover_mcp_tools(cfg)
    names = {t.tool_name for t in tools}
    assert names == {
        "geocode_location",
        "get_current_weather",
        "get_weather_forecast",
        "get_air_quality",
    }
    # Ensure all weather tools are marked read-only (no HITL approval needed) and schemas are valid
    for t in tools:
        assert t.read_only_hint is True, f"{t.tool_name} must declare readOnlyHint=True"
        assert t.destructive_hint is False
        assert isinstance(json.loads(json.dumps(t.input_schema)), dict)
