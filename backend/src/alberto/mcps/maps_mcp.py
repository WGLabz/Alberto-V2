"""Fused Maps Bot stdio MCP server: TomTom Live Traffic + OpenRouteService (OpenStreetMap)."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote, quote_plus

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("maps")
_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)

_ORS_DIRECTIONS_BASE_URL = "https://api.heigit.org/openrouteservice/v2/directions"
_ORS_GEOCODE_URL = "https://api.heigit.org/pelias/v1/search"
_TOMTOM_ROUTING_BASE_URL = "https://api.tomtom.com/routing/1/calculateRoute"
_TOMTOM_GEOCODE_BASE_URL = "https://api.tomtom.com/search/2/geocode"

_TOMTOM_TRAVEL_MODE: dict[str, str] = {
    "driving-car": "car",
    "foot-walking": "pedestrian",
    "cycling-regular": "bicycle",
    "driving-hgv": "truck",
}


def _ors_key() -> str:
    return os.environ.get("ORS_API_KEY", "").strip()


def _tomtom_key() -> str:
    return os.environ.get("TOMTOM_API_KEY", "").strip()


def _traffic_status(delay_min: float) -> str:
    if delay_min <= 2.0:
        return "light"
    if delay_min <= 10.0:
        return "moderate"
    return "heavy"


def _parse_lat_lon(query: str) -> tuple[float, float, str] | None:
    """Parse 'lat,lon' or 'Place Name, lat, lon' into (lon, lat, label)."""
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

    ors = _ors_key()
    if ors:
        params: dict[str, Any] = {"api_key": ors, "text": query, "size": 1}
        if focus_lat is not None and focus_lon is not None:
            params["focus.point.lat"] = float(focus_lat)
            params["focus.point.lon"] = float(focus_lon)
        resp = await client.get(_ORS_GEOCODE_URL, params=params)
        resp.raise_for_status()
        features = resp.json().get("features", [])
        if features:
            coords = features[0]["geometry"]["coordinates"]
            label = features[0].get("properties", {}).get("label", query)
            return float(coords[0]), float(coords[1]), str(label)

    tt = _tomtom_key()
    if tt:
        tt_params: dict[str, Any] = {"key": tt, "limit": 1}
        if focus_lat is not None and focus_lon is not None:
            tt_params["lat"] = float(focus_lat)
            tt_params["lon"] = float(focus_lon)
        resp = await client.get(
            f"{_TOMTOM_GEOCODE_BASE_URL}/{quote(query, safe='')}.json",
            params=tt_params,
        )
        resp.raise_for_status()
        results = resp.json().get("results", [])
        if results:
            pos = results[0].get("position", {})
            addr = results[0].get("address", {})
            label = str(addr.get("freeformAddress") or query)
            return float(pos["lon"]), float(pos["lat"]), label

    if not ors and not tt:
        raise ValueError("Configure TOMTOM_API_KEY and/or ORS_API_KEY in Alberto Vault.")
    raise ValueError(f"Could not find location: '{query}'")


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
    ors = _ors_key()
    tt = _tomtom_key()
    if not ors and not tt:
        return {"error": "Configure TOMTOM_API_KEY and/or ORS_API_KEY in Alberto Vault."}

    capped = max(1, min(limit, 5))
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            if ors:
                params: dict[str, Any] = {"api_key": ors, "text": query, "size": capped}
                if focus_lat is not None and focus_lon is not None:
                    params["focus.point.lat"] = float(focus_lat)
                    params["focus.point.lon"] = float(focus_lon)
                resp = await client.get(_ORS_GEOCODE_URL, params=params)
                resp.raise_for_status()
                features = resp.json().get("features", [])
                return {
                    "query": query,
                    "provider": "openrouteservice",
                    "matches": [
                        {
                            "label": f.get("properties", {}).get("label", ""),
                            "lat": f["geometry"]["coordinates"][1],
                            "lon": f["geometry"]["coordinates"][0],
                            "country": f.get("properties", {}).get("country", ""),
                            "map_url": (
                                f"/map?lat={float(f['geometry']['coordinates'][1]):.6f}"
                                f"&lon={float(f['geometry']['coordinates'][0]):.6f}"
                                "&label="
                                + quote_plus(str(f.get("properties", {}).get("label", query)))
                            ),
                        }
                        for f in features
                    ],
                }

            tt_params: dict[str, Any] = {"key": tt, "limit": capped}
            if focus_lat is not None and focus_lon is not None:
                tt_params["lat"] = float(focus_lat)
                tt_params["lon"] = float(focus_lon)
            resp = await client.get(
                f"{_TOMTOM_GEOCODE_BASE_URL}/{quote(query, safe='')}.json",
                params=tt_params,
            )
            resp.raise_for_status()
            results = resp.json().get("results", [])
            return {
                "query": query,
                "provider": "tomtom",
                "matches": [
                    {
                        "label": str(r.get("address", {}).get("freeformAddress") or query),
                        "lat": float(r["position"]["lat"]),
                        "lon": float(r["position"]["lon"]),
                        "country": str(r.get("address", {}).get("country") or ""),
                        "map_url": (
                            f"/map?lat={float(r['position']['lat']):.6f}"
                            f"&lon={float(r['position']['lon']):.6f}"
                            "&label="
                            + quote_plus(str(r.get("address", {}).get("freeformAddress") or query))
                        ),
                    }
                    for r in results
                    if r.get("position")
                ],
            }
    except httpx.HTTPStatusError as exc:
        return {"error": f"Geocoding request failed (HTTP {exc.response.status_code})."}
    except Exception as exc:
        return {"error": str(exc)}


async def _route_tomtom(
    client: httpx.AsyncClient,
    *,
    tomtom_key: str,
    o_lat: float,
    o_lon: float,
    o_label: str,
    d_lat: float,
    d_lon: float,
    d_label: str,
    prof: str,
) -> dict[str, Any]:
    travel_mode = _TOMTOM_TRAVEL_MODE.get(prof, "car")
    url = f"{_TOMTOM_ROUTING_BASE_URL}/{o_lat:.6f},{o_lon:.6f}:{d_lat:.6f},{d_lon:.6f}/json"
    resp = await client.get(
        url,
        params={
            "key": tomtom_key,
            "traffic": "true",
            "travelMode": travel_mode,
            "instructionsType": "text",
            "computeTravelTimeFor": "all",
        },
    )
    resp.raise_for_status()
    routes = resp.json().get("routes", [])
    if not routes:
        return {"error": "No route found between those locations."}

    route0 = routes[0]
    summary = route0.get("summary", {})
    dist_km = round(float(summary.get("lengthInMeters", 0.0)) / 1000.0, 2)
    dur_min = round(float(summary.get("travelTimeInSeconds", 0.0)) / 60.0, 1)
    delay_min = round(float(summary.get("trafficDelayInSeconds", 0.0)) / 60.0, 1)
    no_traffic_sec = summary.get("noTrafficTravelTimeInSeconds")
    no_traffic_min = (
        round(float(no_traffic_sec) / 60.0, 1)
        if isinstance(no_traffic_sec, (int, float))
        else round(max(0.0, dur_min - delay_min), 1)
    )
    instructions = route0.get("guidance", {}).get("instructions", [])
    steps = [str(ins.get("message", "")) for ins in instructions[:8] if ins.get("message")]
    return {
        "origin": o_label,
        "destination": d_label,
        "profile": prof,
        "provider": "tomtom",
        "live_traffic": True,
        "distance_km": dist_km,
        "duration_minutes": dur_min,
        "no_traffic_minutes": no_traffic_min,
        "traffic_delay_minutes": delay_min,
        "traffic_status": _traffic_status(delay_min),
        "key_steps": steps[:8],
        "map_url": (
            f"/map?o_lat={o_lat:.6f}&o_lon={o_lon:.6f}"
            f"&d_lat={d_lat:.6f}&d_lon={d_lon:.6f}&profile={prof}"
        ),
    }


async def _route_ors(
    client: httpx.AsyncClient,
    *,
    ors_key: str,
    o_lat: float,
    o_lon: float,
    o_label: str,
    d_lat: float,
    d_lon: float,
    d_label: str,
    prof: str,
) -> dict[str, Any]:
    resp = await client.post(
        f"{_ORS_DIRECTIONS_BASE_URL}/{prof}",
        headers={"Authorization": ors_key, "Content-Type": "application/json"},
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
        "provider": "openrouteservice",
        "live_traffic": False,
        "distance_km": dist_km,
        "duration_minutes": dur_min,
        "key_steps": steps[:8],
        "map_url": (
            f"/map?o_lat={o_lat:.6f}&o_lon={o_lon:.6f}"
            f"&d_lat={d_lat:.6f}&d_lon={d_lon:.6f}&profile={prof}"
        ),
    }


@mcp.tool(annotations=_READ_ONLY)
async def get_route(
    origin: str,
    destination: str,
    profile: str = "driving-car",
    focus_lat: float | None = None,
    focus_lon: float | None = None,
) -> dict[str, Any]:
    """Get route distance (km), travel time (with live traffic if TomTom configured), and key steps.

    origin/destination: Place name/address OR 'lat,lon' / 'Place Name, lat, lon'.
    profile: driving-car | foot-walking | cycling-regular | driving-hgv
    focus_lat/focus_lon: Optional reference coords (e.g. Home) to bias free-text geocoding locally.
    """
    ors = _ors_key()
    tt = _tomtom_key()
    if not ors and not tt:
        return {"error": "Configure TOMTOM_API_KEY and/or ORS_API_KEY in Alberto Vault."}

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

            # Prefer TomTom live traffic when configured; fall back to ORS if TomTom errors
            if tt:
                try:
                    return await _route_tomtom(
                        client,
                        tomtom_key=tt,
                        o_lat=o_lat,
                        o_lon=o_lon,
                        o_label=o_label,
                        d_lat=d_lat,
                        d_lon=d_lon,
                        d_label=d_label,
                        prof=prof,
                    )
                except Exception:
                    if not ors:
                        raise
            return await _route_ors(
                client,
                ors_key=ors,
                o_lat=o_lat,
                o_lon=o_lon,
                o_label=o_label,
                d_lat=d_lat,
                d_lon=d_lon,
                d_label=d_label,
                prof=prof,
            )
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:200] if exc.response is not None else str(exc)
        return {"error": f"Routing request failed (HTTP {exc.response.status_code}): {detail}"}
    except Exception as exc:
        return {"error": str(exc)}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
