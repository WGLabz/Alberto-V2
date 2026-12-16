"""OpenRouteService (OpenStreetMap) stdio MCP server for routing, distances, and geocoding."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote_plus

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("openrouteservice")
_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)

_DIRECTIONS_BASE_URL = "https://api.heigit.org/openrouteservice/v2/directions"
_GEOCODE_URL = "https://api.heigit.org/pelias/v1/search"


def _api_key() -> str:
    key = os.environ.get("ORS_API_KEY", "").strip()
    if not key:
        raise ValueError("ORS_API_KEY is not configured in Alberto Vault.")
    return key


def _parse_lat_lon(query: str) -> tuple[float, float, str] | None:
    """Parse 'lat,lon' or 'Place Name, lat, lon' into (lon, lat, label) for ORS."""
    parts = [p.strip() for p in query.split(",") if p.strip()]
    if len(parts) < 2:
        return None
    try:
        a, b = float(parts[-2]), float(parts[-1])
    except ValueError:
        return None
    # Standard GPS/Google Maps order is lat,lon; auto-swap if first value exceeds latitude bounds
    if abs(a) > 90.0 and abs(b) <= 90.0 and abs(a) <= 180.0:
        lon, lat = a, b
    elif -90.0 <= a <= 90.0 and -180.0 <= b <= 180.0:
        lat, lon = a, b
    else:
        return None
    label = ", ".join(parts[:-2]) if len(parts) > 2 else f"{lat:.5f}, {lon:.5f}"
    return lon, lat, label


async def _geocode_one(
    client: httpx.AsyncClient,
    query: str,
    *,
    focus_lat: float | None = None,
    focus_lon: float | None = None,
) -> tuple[float, float, str]:
    """Resolve 'lat,lon' (or 'Place, lat, lon') or a place name into (lon, lat, label)."""
    parsed = _parse_lat_lon(query)
    if parsed is not None:
        return parsed

    params: dict[str, Any] = {"api_key": _api_key(), "text": query, "size": 1}
    if focus_lat is not None and focus_lon is not None:
        params["focus.point.lat"] = float(focus_lat)
        params["focus.point.lon"] = float(focus_lon)
    resp = await client.get(_GEOCODE_URL, params=params)
    resp.raise_for_status()
    features = resp.json().get("features", [])
    if not features:
        raise ValueError(f"Could not find location: '{query}'")
    coords = features[0]["geometry"]["coordinates"]
    label = features[0].get("properties", {}).get("label", query)
    return float(coords[0]), float(coords[1]), str(label)


@mcp.tool(annotations=_READ_ONLY)
async def geocode_place(
    query: str,
    limit: int = 3,
    focus_lat: float | None = None,
    focus_lon: float | None = None,
) -> dict[str, Any]:
    """Search for a place or address and return matching coordinates (lat, lon) and labels.

    Optional focus_lat/focus_lon biases results near a reference point (e.g. Home).
    """
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            params: dict[str, Any] = {
                "api_key": _api_key(),
                "text": query,
                "size": max(1, min(limit, 5)),
            }
            if focus_lat is not None and focus_lon is not None:
                params["focus.point.lat"] = float(focus_lat)
                params["focus.point.lon"] = float(focus_lon)
            resp = await client.get(_GEOCODE_URL, params=params)
            resp.raise_for_status()
            features = resp.json().get("features", [])
            return {
                "query": query,
                "matches": [
                    {
                        "label": f.get("properties", {}).get("label", ""),
                        "lat": f["geometry"]["coordinates"][1],
                        "lon": f["geometry"]["coordinates"][0],
                        "country": f.get("properties", {}).get("country", ""),
                        "map_url": (
                            f"/map?lat={float(f['geometry']['coordinates'][1]):.6f}"
                            f"&lon={float(f['geometry']['coordinates'][0]):.6f}"
                            f"&label={quote_plus(str(f.get('properties', {}).get('label', query)))}"
                        ),
                    }
                    for f in features
                ],
            }
    except httpx.HTTPStatusError as exc:
        return {"error": f"Geocoding request failed (HTTP {exc.response.status_code})."}
    except Exception as exc:
        return {"error": str(exc)}


@mcp.tool(annotations=_READ_ONLY)
async def get_route(
    origin: str,
    destination: str,
    profile: str = "driving-car",
    focus_lat: float | None = None,
    focus_lon: float | None = None,
) -> dict[str, Any]:
    """Get route distance (km), estimated travel time (minutes), and top steps between two places.

    origin/destination: Place name/address OR 'lat,lon' / 'Place Name, lat, lon'.
    profile: driving-car | foot-walking | cycling-regular | driving-hgv
    focus_lat/focus_lon: Optional reference coords (e.g. Home) to bias free-text geocoding locally.
    """
    valid_profiles = {"driving-car", "foot-walking", "cycling-regular", "driving-hgv"}
    prof = profile if profile in valid_profiles else "driving-car"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            o_lon, o_lat, o_label = await _geocode_one(
                client, origin, focus_lat=focus_lat, focus_lon=focus_lon
            )
            d_lon, d_lat, d_label = await _geocode_one(
                client,
                destination,
                focus_lat=focus_lat if focus_lat is not None else o_lat,
                focus_lon=focus_lon if focus_lon is not None else o_lon,
            )
            resp = await client.post(
                f"{_DIRECTIONS_BASE_URL}/{prof}",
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
                "map_url": (
                    f"/map?o_lat={o_lat:.6f}&o_lon={o_lon:.6f}"
                    f"&d_lat={d_lat:.6f}&d_lon={d_lon:.6f}&profile={prof}"
                ),
            }
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:200] if exc.response is not None else str(exc)
        return {"error": f"Routing request failed (HTTP {exc.response.status_code}): {detail}"}
    except Exception as exc:
        return {"error": str(exc)}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
