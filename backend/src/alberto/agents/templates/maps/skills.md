# {{display_label}} Skills

## Routing & Live Traffic Playbook
- `geocode_place(query, limit=3, focus_lat=None, focus_lon=None)`: Resolve an address or landmark to coordinates (returns `map_url`); pass `focus_lat`/`focus_lon` from `Home` to bias local searches.
- `get_route(origin, destination, profile="driving-car", focus_lat=None, focus_lon=None)`: Compute distance, ETA (with live traffic delay & status when TomTom is configured, or OpenStreetMap baseline fallback), key steps, and `map_url` (`driving-car`, `foot-walking`, `cycling-regular`, `driving-hgv`). Accepts addresses or `'Place Name, lat, lon'` from `[Saved Places]`. Default omitted origin to `Current GPS` or `(default origin)` (`Home`).
