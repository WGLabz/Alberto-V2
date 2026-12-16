# {{display_label}} Skills

## RSS & Atom Curation Playbook
- `list_feeds()`: List all saved feed subscriptions in this bot's `feeds.json`.
- `add_feed(url, title, tags)`: Subscribe to a new RSS/Atom feed URL (SSRF-guarded, auto-detects title).
- `remove_feed(url_or_title)`: Unsubscribe from a saved feed by URL or title.
- `fetch_feed(url, limit, since_hours)`: Parse any RSS 2.0, RDF, or Atom feed URL with optional recency filter.
- `fetch_digest(urls, since_hours, limit_per_feed, tag)`: Build a newest-first multi-feed digest from saved feeds (optionally filtered by `tag`) or explicit URLs.
- `discover_feed(site_url)`: Discover RSS/Atom feed links from a website homepage.
