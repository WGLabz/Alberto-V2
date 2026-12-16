"""Backward-compatible shim for legacy integrations referencing openrouteservice_mcp."""

from __future__ import annotations

from alberto.mcps.maps_mcp import geocode_place, get_route, main, mcp

__all__ = ["geocode_place", "get_route", "main", "mcp"]

if __name__ == "__main__":
    main()
