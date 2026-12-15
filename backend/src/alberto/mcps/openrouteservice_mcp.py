"""OpenRouteService (OpenStreetMap) stdio MCP server for routing, distances, and geocoding."""

from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("openrouteservice")
_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)

_BASE_URL = "https://api.openrouteservice.org"


def _api_key() -> str:
    key = os.environ.get("ORS_API_KEY", "").strip()
    if not key:
        raise ValueError("ORS_API_KEY is not configured in Alberto Vault.")
    return key


async def _geocode_one(client: httpx.AsyncClient, query: str) -> tuple[float, float, str]:
    """Resolve 'lon,lat' or a place name into (lon, lat, label)."""
    parts = [p.strip() for p in query.split(",")]
    if len(parts) == 2:
        try:
            return float(parts[0]), float(parts[1]), query
        except ValueError:
            pass

    resp = await client.get(
        f"{_BASE_URL}/geocode/search",
        params={"api_key": _api_key(), "text": query, "size": 1},
    )
    resp.raise_for_status()
    features = resp.json().get("features", [])
    if not features:
        raise ValueError(f"Could not find location: '{query}'")
    coords = features[0]["geometry"]["coordinates"]
    label = features[0].get("properties", {}).get("label", query)
    return float(coords[0]), float(coords[1]), str(label)


@mcp.tool(annotations=_READ_ONLY)
async def geocode_place(query: str, limit: int = 3) -> dict[str, Any]:
    """Search for a place or address and return matching coordinates (lon, lat) and labels."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            f"{_BASE_URL}/geocode/search",
            params={"api_key": _api_key(), "text": query, "size": max(1, min(limit, 5))},
        )
        resp.raise_for_status()
        features = resp.json().get("features", [])
        return {
            "query": query,
            "matches": [
                {
                    "label": f.get("properties", {}).get("label", ""),
                    "lon": f["geometry"]["coordinates"][0],
                    "lat": f["geometry"]["coordinates"][1],
                    "country": f.get("properties", {}).get("country", ""),
                }
                for f in features
            ],
        }


@mcp.tool(annotations=_READ_ONLY)
async def get_route(
    origin: str,
    destination: str,
    profile: str = "driving-car",
) -> dict[str, Any]:
    """Get route distance (km), estimated travel time (minutes), and top steps between two places.

    profile: driving-car | foot-walking | cycling-regular | driving-hgv
    """
    valid_profiles = {"driving-car", "foot-walking", "cycling-regular", "driving-hgv"}
    prof = profile if profile in valid_profiles else "driving-car"
    async with httpx.AsyncClient(timeout=20.0) as client:
        o_lon, o_lat, o_label = await _geocode_one(client, origin)
        d_lon, d_lat, d_label = await _geocode_one(client, destination)
        resp = await client.post(
            f"{_BASE_URL}/v2/directions/{prof}",
            headers={"Authorization": _api_key(), "Content-Type": "application/json"},
            json={"coordinates": [[o_lon, o_lat], [d_lon, d_lat]]},
        )
        resp.raise_for_status()
        routes = resp.json().get("routes", [])
        if not routes:
            return {"error": "No route found between those locations."}
        summary = routes[0].get("summary", {})
        dist_km = round(float(summary.get("distance", 0.0)) / 1000.0, 2)
        dur_min = round(float(summary.get("duration", 0.0)) / 60.0, 1)
        steps = [
            s.get("instruction", "")
            for seg in routes[0].get("segments", [])
            for s in seg.get("steps", [])[:8]
            if s.get("instruction")
        ]
        return {
            "origin": o_label,
            "destination": d_label,
            "profile": prof,
            "distance_km": dist_km,
            "duration_minutes": dur_min,
            "key_steps": steps[:8],
        }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
