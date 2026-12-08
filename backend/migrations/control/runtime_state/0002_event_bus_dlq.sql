-- Durable Dead Letter Queue (DLQ) for AgentEventBus failed/dropped deliveries.

CREATE TABLE IF NOT EXISTS event_bus_dlq (
    id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    topic TEXT NOT NULL,
    publisher_id TEXT NOT NULL,
    subscriber_id TEXT NOT NULL,
    correlation_id TEXT NOT NULL DEFAULT '',
    causation_id TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    error_type TEXT NOT NULL,
    error_message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    replayed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_event_bus_dlq_pending
    ON event_bus_dlq (replayed_at, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_event_bus_dlq_topic_sub
    ON event_bus_dlq (topic, subscriber_id);
