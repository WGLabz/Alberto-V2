"""Saved Places & Map UI routes (/api/v1/places) backed strictly by MemoryAPI."""

from __future__ import annotations

import os
from contextlib import suppress
from typing import Any, Literal
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field

from alberto.agents.bots.memory import (
    CallerScopeToken,
    MemoryAccessDeniedError,
    MemoryAPI,
    SecretBlockedError,
    scope_token_for_user,
)
from alberto.api.v1.auth import make_require_user
from alberto.core.config import Settings
from alberto.core.vault import CredentialVault
from alberto.hub.auth import AuthService
from alberto.hub.visibility import session_user
from alberto.models.api.auth import ClientSessionInfo
from alberto.stores.registry import list_integrations

_ORS_GEOCODE_URL = "https://api.heigit.org/pelias/v1/search"
_ORS_DIRECTIONS_URL = "https://api.heigit.org/openrouteservice/v2/directions"
_TOMTOM_ROUTING_URL = "https://api.tomtom.com/routing/1/calculateRoute"
_TOMTOM_GEOCODE_URL = "https://api.tomtom.com/search/2/geocode"
_TOMTOM_TRAFFIC_TILE_URL = "https://api.tomtom.com/traffic/map/4/tile/flow/relative0"
_NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
_VALID_PROFILES = {"driving-car", "foot-walking", "cycling-regular", "driving-hgv"}
_TOMTOM_TRAVEL_MODE = {
    "driving-car": "car",
    "foot-walking": "pedestrian",
    "cycling-regular": "bicycle",
    "driving-hgv": "truck",
}


class PlaceUpsertRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    aliases: list[str] = Field(default_factory=list)
    address: str = Field(default="", max_length=300)
    category: str = Field(default="other", max_length=40)
    visibility: Literal["household", "personal"] = "household"
    is_default_origin: bool = False


class PlacePatchRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    aliases: list[str] | None = None
    address: str | None = Field(default=None, max_length=300)
    category: str | None = Field(default=None, max_length=40)
    visibility: Literal["household", "personal"] | None = None
    is_default_origin: bool | None = None


class RoutePreviewRequest(BaseModel):
    origin_place_id: str | None = None
    origin_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    origin_lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    destination_place_id: str | None = None
    destination_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    destination_lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    profile: str = "driving-car"


async def _resolve_maps_secret(
    settings: Settings, vault: CredentialVault, key_name: str
) -> str:
    """Resolve a Maps Bot secret (TOMTOM_API_KEY or ORS_API_KEY) from Vault or env."""
    with suppress(Exception):
        integrations = await list_integrations(settings)
        for inst in integrations:
            if str(inst.get("provider_id") or "").lower() in ("maps", "openrouteservice"):
                secret = await vault.get_secret(
                    "integration_instance", str(inst["id"]), key_name
                )
                if secret and secret.strip():
                    return secret.strip()
    return os.environ.get(key_name, "").strip()


async def _resolve_ors_api_key(settings: Settings, vault: CredentialVault) -> str:
    return await _resolve_maps_secret(settings, vault, "ORS_API_KEY")


async def _resolve_tomtom_api_key(settings: Settings, vault: CredentialVault) -> str:
    return await _resolve_maps_secret(settings, vault, "TOMTOM_API_KEY")


def _scope_for_visibility(visibility: str, user_id: str, role: str) -> tuple[str, str]:
    if visibility == "household" and role in ("owner", "adult"):
        return "global", "system"
    return "user", user_id


def create_places_v1_router(
    *,
    settings: Settings,
    auth: AuthService,
    memory_api: MemoryAPI,
    vault: CredentialVault,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/places", tags=["places"])
    require_user = make_require_user(auth)

    async def _user_token(session: ClientSessionInfo) -> CallerScopeToken:
        user = session_user(session)
        all_uids = (
            [u.id for u in await auth.list_users()]
            if user.role in ("owner", "adult")
            else [user.id]
        )
        return scope_token_for_user(
            user.id,
            role=user.role,
            caller_agent_id=f"user:{user.id}",
            all_user_ids=all_uids,
        )

    @router.get("")
    async def list_places(
        include_unpinned: bool = True,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        token = await _user_token(session)
        items = memory_api.list_places(token, include_unpinned=include_unpinned)
        default_origin = memory_api.default_origin_place(token)
        ors_key = await _resolve_ors_api_key(settings, vault)
        tomtom_key = await _resolve_tomtom_api_key(settings, vault)
        return {
            "items": items,
            "default_origin_id": default_origin["id"] if default_origin else None,
            "ors_configured": bool(ors_key or tomtom_key),
            "live_traffic_configured": bool(tomtom_key),
        }

    @router.post("", status_code=201)
    async def create_place(
        body: PlaceUpsertRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        user = session_user(session)
        token = await _user_token(session)
        scope, owner_id = _scope_for_visibility(body.visibility, user.id, user.role)
        try:
            place = await memory_api.upsert_place(
                token,
                name=body.name,
                lat=body.lat,
                lon=body.lon,
                scope=scope,
                owner_id=owner_id,
                aliases=body.aliases,
                address=body.address,
                category=body.category,
                is_default_origin=body.is_default_origin,
                pin_source="map_pin" if body.lat is not None else "manual",
            )
        except SecretBlockedError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MemoryAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return place

    @router.patch("/{place_id}")
    async def update_place(
        place_id: str,
        body: PlacePatchRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        user = session_user(session)
        token = await _user_token(session)
        existing = memory_api.get_place(token, place_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Place '{place_id}' not found")
        if user.role == "child" and existing["scope"] == "global":
            raise HTTPException(
                status_code=403,
                detail="Only household adults can modify shared household places",
            )

        scope, owner_id = existing["scope"], existing["owner_id"]
        if body.visibility is not None:
            scope, owner_id = _scope_for_visibility(body.visibility, user.id, user.role)
        lat = body.lat if body.lat is not None else existing["lat"]
        lon = body.lon if body.lon is not None else existing["lon"]
        try:
            return await memory_api.upsert_place(
                token,
                entity_id=place_id,
                name=body.name if body.name is not None else existing["name"],
                lat=lat,
                lon=lon,
                scope=scope,
                owner_id=owner_id,
                aliases=body.aliases if body.aliases is not None else existing["aliases"],
                address=body.address if body.address is not None else existing["address"],
                category=body.category if body.category is not None else existing["category"],
                is_default_origin=(
                    body.is_default_origin
                    if body.is_default_origin is not None
                    else existing["is_default_origin"]
                ),
                pin_source="map_pin" if lat is not None else existing["pin_source"],
            )
        except SecretBlockedError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except MemoryAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/{place_id}")
    async def delete_place(
        place_id: str,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        user = session_user(session)
        token = await _user_token(session)
        existing = memory_api.get_place(token, place_id)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Place '{place_id}' not found")
        if user.role == "child" and existing["scope"] == "global":
            raise HTTPException(
                status_code=403,
                detail="Only household adults can delete shared household places",
            )
        try:
            return await memory_api.delete_place(token, entity_id=place_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MemoryAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.get("/search")
    async def search_places(
        q: str,
        limit: int = 5,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        query = q.strip()
        if not query:
            return {"query": "", "matches": [], "provider": "none"}
        token = await _user_token(session)
        default_origin = memory_api.default_origin_place(token)
        ors_key = await _resolve_ors_api_key(settings, vault)
        tomtom_key = await _resolve_tomtom_api_key(settings, vault)
        capped = max(1, min(limit, 8))

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if ors_key:
                    params: dict[str, Any] = {
                        "api_key": ors_key,
                        "text": query,
                        "size": capped,
                    }
                    if default_origin and default_origin["pinned"]:
                        params["focus.point.lat"] = default_origin["lat"]
                        params["focus.point.lon"] = default_origin["lon"]
                    resp = await client.get(_ORS_GEOCODE_URL, params=params)
                    resp.raise_for_status()
                    features = resp.json().get("features", [])
                    return {
                        "query": query,
                        "provider": "openrouteservice",
                        "matches": [
                            {
                                "label": str(f.get("properties", {}).get("label", "")),
                                "name": str(f.get("properties", {}).get("name", "")) or query,
                                "lat": float(f["geometry"]["coordinates"][1]),
                                "lon": float(f["geometry"]["coordinates"][0]),
                                "country": str(f.get("properties", {}).get("country", "")),
                            }
                            for f in features
                            if f.get("geometry", {}).get("coordinates")
                        ],
                    }

                if tomtom_key:
                    tt_params: dict[str, Any] = {"key": tomtom_key, "limit": capped}
                    if default_origin and default_origin["pinned"]:
                        tt_params["lat"] = default_origin["lat"]
                        tt_params["lon"] = default_origin["lon"]
                    resp = await client.get(
                        f"{_TOMTOM_GEOCODE_URL}/{quote(query, safe='')}.json",
                        params=tt_params,
                    )
                    resp.raise_for_status()
                    rows = resp.json().get("results", [])
                    return {
                        "query": query,
                        "provider": "tomtom",
                        "matches": [
                            {
                                "label": str(r.get("address", {}).get("freeformAddress") or query),
                                "name": str(
                                    r.get("poi", {}).get("name")
                                    or r.get("address", {}).get("municipality")
                                    or query
                                ),
                                "lat": float(r["position"]["lat"]),
                                "lon": float(r["position"]["lon"]),
                                "country": str(r.get("address", {}).get("country") or ""),
                            }
                            for r in rows
                            if r.get("position")
                        ],
                    }

                # Fallback to OSM Nominatim when ORS_API_KEY is not yet configured
                resp = await client.get(
                    _NOMINATIM_SEARCH_URL,
                    params={"q": query, "format": "jsonv2", "limit": capped},
                    headers={"User-Agent": "AlbertoV2/1.0"},
                )
                resp.raise_for_status()
                rows = resp.json() if isinstance(resp.json(), list) else []
                return {
                    "query": query,
                    "provider": "nominatim",
                    "matches": [
                        {
                            "label": str(r.get("display_name", "")),
                            "name": str(r.get("name") or query),
                            "lat": float(r["lat"]),
                            "lon": float(r["lon"]),
                            "country": "",
                        }
                        for r in rows
                        if r.get("lat") is not None and r.get("lon") is not None
                    ],
                }
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Place search failed: {exc}") from exc

    @router.post("/route")
    async def preview_route(
        body: RoutePreviewRequest,
        session: ClientSessionInfo = Depends(require_user),  # noqa: B008
    ) -> dict[str, Any]:
        token = await _user_token(session)

        def _resolve_point(
            place_id: str | None,
            lat: float | None,
            lon: float | None,
            *,
            allow_default_origin: bool,
        ) -> tuple[float, float, str]:
            if place_id:
                p = memory_api.get_place(token, place_id)
                if p is None or not p["pinned"]:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Pinned place '{place_id}' not found",
                    )
                return float(p["lat"]), float(p["lon"]), str(p["name"])
            if lat is not None and lon is not None:
                return float(lat), float(lon), f"{lat:.5f}, {lon:.5f}"
            if allow_default_origin:
                home = memory_api.default_origin_place(token)
                if home and home["pinned"]:
                    return float(home["lat"]), float(home["lon"]), str(home["name"])
            raise HTTPException(
                status_code=400,
                detail="Origin/destination coordinates or pinned place_id required",
            )

        o_lat, o_lon, o_label = _resolve_point(
            body.origin_place_id, body.origin_lat, body.origin_lon, allow_default_origin=True
        )
        d_lat, d_lon, d_label = _resolve_point(
            body.destination_place_id,
            body.destination_lat,
            body.destination_lon,
            allow_default_origin=False,
        )

        ors_key = await _resolve_ors_api_key(settings, vault)
        tomtom_key = await _resolve_tomtom_api_key(settings, vault)
        if not ors_key and not tomtom_key:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Maps routing key not configured. "
                    "Connect Maps Bot (TomTom and/or OpenRouteService) in Marketplace."
                ),
            )

        prof = body.profile if body.profile in _VALID_PROFILES else "driving-car"
        if tomtom_key:
            travel_mode = _TOMTOM_TRAVEL_MODE.get(prof, "car")
            tt_url = (
                f"{_TOMTOM_ROUTING_URL}/{o_lat:.6f},{o_lon:.6f}:{d_lat:.6f},{d_lon:.6f}/json"
            )
            try:
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.get(
                        tt_url,
                        params={
                            "key": tomtom_key,
                            "traffic": "true",
                            "travelMode": travel_mode,
                            "instructionsType": "text",
                            "computeTravelTimeFor": "all",
                            "sectionType": "traffic",
                        },
                    )
                    resp.raise_for_status()
                    tt_routes = resp.json().get("routes", [])
                if tt_routes:
                    r0 = tt_routes[0]
                    summary = r0.get("summary", {})
                    dur_min = round(float(summary.get("travelTimeInSeconds", 0.0)) / 60.0, 1)
                    delay_min = round(float(summary.get("trafficDelayInSeconds", 0.0)) / 60.0, 1)
                    no_traffic_sec = summary.get("noTrafficTravelTimeInSeconds")
                    no_traffic_min = (
                        round(float(no_traffic_sec) / 60.0, 1)
                        if isinstance(no_traffic_sec, (int, float))
                        else round(max(0.0, dur_min - delay_min), 1)
                    )
                    pts = [
                        [float(pt["latitude"]), float(pt["longitude"])]
                        for leg in r0.get("legs", [])
                        for pt in leg.get("points", [])
                        if "latitude" in pt and "longitude" in pt
                    ]
                    ins = r0.get("guidance", {}).get("instructions", [])
                    steps = [str(i.get("message", "")) for i in ins[:12] if i.get("message")]
                    traffic_sections = [
                        {
                            "start_index": int(sec.get("startPointIndex", 0)),
                            "end_index": int(sec.get("endPointIndex", 0)),
                            "category": str(sec.get("simpleCategory") or "JAM"),
                            "magnitude": int(sec.get("magnitudeOfDelay", 0)),
                            "delay_minutes": round(
                                float(sec.get("delayInSeconds", 0.0)) / 60.0, 1
                            ),
                        }
                        for sec in r0.get("sections", [])
                        if str(sec.get("sectionType", "")).upper() == "TRAFFIC"
                    ]
                    return {
                        "origin": {"label": o_label, "lat": o_lat, "lon": o_lon},
                        "destination": {"label": d_label, "lat": d_lat, "lon": d_lon},
                        "profile": prof,
                        "provider": "tomtom",
                        "live_traffic": True,
                        "distance_km": round(float(summary.get("lengthInMeters", 0.0)) / 1000.0, 2),
                        "duration_minutes": dur_min,
                        "no_traffic_minutes": no_traffic_min,
                        "traffic_delay_minutes": delay_min,
                        "traffic_status": (
                            "light"
                            if delay_min <= 2.0
                            else ("moderate" if delay_min <= 10.0 else "heavy")
                        ),
                        "traffic_sections": traffic_sections,
                        "geometry": pts,
                        "key_steps": steps[:12],
                    }
            except httpx.HTTPError:
                if not ors_key:
                    raise HTTPException(
                        status_code=502, detail="TomTom routing request failed"
                    ) from None

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{_ORS_DIRECTIONS_URL}/{prof}/geojson",
                    headers={"Authorization": ors_key, "Content-Type": "application/json"},
                    json={"coordinates": [[o_lon, o_lat], [d_lon, d_lat]]},
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:200] if exc.response is not None else str(exc)
            raise HTTPException(
                status_code=502,
                detail=f"ORS routing failed (HTTP {exc.response.status_code}): {detail}",
            ) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"ORS routing failed: {exc}") from exc

        features = data.get("features", [])
        if not features:
            raise HTTPException(status_code=404, detail="No route found between those points")

        feat = features[0]
        props = feat.get("properties", {})
        summary = props.get("summary", {})
        coords = feat.get("geometry", {}).get("coordinates", [])
        # GeoJSON is [lon, lat]; Leaflet expects [lat, lon]
        geometry = [[float(c[1]), float(c[0])] for c in coords if len(c) >= 2]
        steps = [
            str(s.get("instruction", ""))
            for seg in props.get("segments", [])
            for s in seg.get("steps", [])[:12]
            if s.get("instruction")
        ]
        return {
            "origin": {"label": o_label, "lat": o_lat, "lon": o_lon},
            "destination": {"label": d_label, "lat": d_lat, "lon": d_lon},
            "profile": prof,
            "provider": "openrouteservice",
            "live_traffic": False,
            "distance_km": round(float(summary.get("distance", 0.0)) / 1000.0, 2),
            "duration_minutes": round(float(summary.get("duration", 0.0)) / 60.0, 1),
            "geometry": geometry,
            "key_steps": steps[:12],
        }

    @router.get("/traffic-tiles/{z}/{x}/{y}.png")
    async def proxy_traffic_tile(
        z: int,
        x: int,
        y: int,
        token: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ) -> Response:
        """Proxy TomTom live traffic flow tiles without exposing TOMTOM_API_KEY to clients."""
        raw_tok = ""
        if authorization and authorization.startswith("Bearer "):
            raw_tok = authorization[7:].strip()
        elif token:
            raw_tok = token.strip()
        if not raw_tok:
            raise HTTPException(status_code=401, detail="Missing access token")
        try:
            await auth.verify_access_token(raw_tok)
        except Exception as exc:
            raise HTTPException(status_code=401, detail="Invalid access token") from exc

        if not (0 <= z <= 22 and x >= 0 and y >= 0):
            raise HTTPException(status_code=400, detail="Invalid tile coordinates")
        tomtom_key = await _resolve_tomtom_api_key(settings, vault)
        if not tomtom_key:
            raise HTTPException(status_code=503, detail="TomTom API key not configured")

        tile_url = f"{_TOMTOM_TRAFFIC_TILE_URL}/{z}/{x}/{y}.png"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(tile_url, params={"key": tomtom_key, "tileSize": 256})
                if resp.status_code == 204 or not resp.content:
                    return Response(status_code=204)
                resp.raise_for_status()
                return Response(
                    content=resp.content,
                    media_type="image/png",
                    headers={"Cache-Control": "private, max-age=120"},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Traffic tile failed: {exc}") from exc

    return router
