-- ============================================================================
-- FILE 1: data/control/registry.db (Read-Mostly Core Registry — 9 FK-Linked Tables)
-- ============================================================================

CREATE TABLE integration_instances (
    id                      TEXT PRIMARY KEY,
    provider_id             TEXT NOT NULL,
    display_label           TEXT NOT NULL,
    integration_type        TEXT NOT NULL CHECK (integration_type IN ('mcp_stdio', 'mcp_http', 'http_openapi', 'channel', 'event_source')),
    auth_method             TEXT NOT NULL CHECK (auth_method IN ('oauth2_pkce', 'api_key', 'bearer', 'basic_tls', 'none')),
    endpoint_config_json    TEXT NOT NULL DEFAULT '{}',
    granted_scopes_json     TEXT NOT NULL DEFAULT '[]',
    connection_status       TEXT NOT NULL DEFAULT 'connecting' CHECK (connection_status IN ('connecting', 'healthy', 'cred_expired', 'error', 'disconnected')),
    active_manifest_version INTEGER NOT NULL DEFAULT 0,
    last_verified_at        TEXT,
    last_error              TEXT,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_integrations_provider ON integration_instances(provider_id, connection_status);

CREATE TABLE llm_endpoints (
    id                      TEXT PRIMARY KEY,
    display_name            TEXT NOT NULL,
    provider_type           TEXT NOT NULL CHECK (provider_type IN ('openai_compatible', 'openai', 'anthropic', 'google_genai', 'ollama')),
    base_url                TEXT,
    default_model           TEXT,
    is_default_master       INTEGER NOT NULL DEFAULT 0 CHECK (is_default_master IN (0, 1)),
    is_default_specialist   INTEGER NOT NULL DEFAULT 0 CHECK (is_default_specialist IN (0, 1)),
    extra_config_json       TEXT NOT NULL DEFAULT '{}',
    enabled                 INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE integration_manifests (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    integration_instance_id TEXT NOT NULL REFERENCES integration_instances(id) ON DELETE CASCADE,
    manifest_version        INTEGER NOT NULL,
    schema_hash             TEXT NOT NULL,
    capabilities_json       TEXT NOT NULL DEFAULT '[]',
    raw_spec_ref            TEXT,
    discovered_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE(integration_instance_id, manifest_version)
);

CREATE TABLE integration_tools (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    manifest_id             INTEGER NOT NULL REFERENCES integration_manifests(id) ON DELETE CASCADE,
    tool_name               TEXT NOT NULL,
    description             TEXT NOT NULL DEFAULT '',
    input_schema_json       TEXT NOT NULL,
    output_schema_json      TEXT,
    http_binding_json       TEXT,
    mcp_annotations_json    TEXT,
    permission_class        TEXT NOT NULL CHECK (permission_class IN ('read', 'write', 'destructive')),
    tool_version            TEXT,
    UNIQUE(manifest_id, tool_name)
);
CREATE INDEX idx_integration_tools_manifest ON integration_tools(manifest_id, permission_class);

CREATE TABLE agents (
    id                      TEXT PRIMARY KEY,
    name                    TEXT NOT NULL,
    role                    TEXT NOT NULL CHECK (role IN ('master', 'specialist', 'helper')),
    kind                    TEXT NOT NULL CHECK (kind IN ('llm_agent', 'function', 'a2a_remote')),
    integration_instance_id TEXT REFERENCES integration_instances(id) ON DELETE SET NULL,
    builtin                 INTEGER NOT NULL DEFAULT 0 CHECK (builtin IN (0, 1)),
    shared_helper           INTEGER NOT NULL DEFAULT 0 CHECK (shared_helper IN (0, 1)),
    lifecycle_status        TEXT NOT NULL DEFAULT 'pending_review' CHECK (lifecycle_status IN ('pending_review', 'active', 'disabled', 'detached', 'archived')),
    category                TEXT NOT NULL,
    tags_json               TEXT NOT NULL DEFAULT '[]',
    capabilities_json       TEXT NOT NULL DEFAULT '[]',
    summary                 TEXT NOT NULL,
    avatar_style            TEXT NOT NULL DEFAULT 'cottage_default',
    trust_zone              TEXT NOT NULL CHECK (trust_zone IN ('orchestrator', 'trusted_local', 'untrusted_input', 'remote_untrusted')),
    allow_shell             INTEGER NOT NULL DEFAULT 0 CHECK (allow_shell IN (0, 1)),
    allow_host_fs           INTEGER NOT NULL DEFAULT 0 CHECK (allow_host_fs IN (0, 1)),
    active_prompt_version   INTEGER,
    active_runtime_version  INTEGER NOT NULL DEFAULT 1,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE UNIQUE INDEX uq_agents_one_per_integration
    ON agents(integration_instance_id)
    WHERE integration_instance_id IS NOT NULL AND lifecycle_status != 'archived';
CREATE INDEX idx_agents_routing ON agents(lifecycle_status, category);

CREATE TABLE agent_prompt_versions (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id                TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    version                 INTEGER NOT NULL,
    manifest_version        INTEGER,
    origin                  TEXT NOT NULL CHECK (origin IN ('master_generated', 'master_regenerated', 'user_edited', 'rollback')),
    status                  TEXT NOT NULL CHECK (status IN ('proposed', 'active', 'superseded', 'rejected')),
    layer2_specialist_text  TEXT NOT NULL DEFAULT '',
    layer3_user_text        TEXT NOT NULL DEFAULT '',
    is_user_modified        INTEGER NOT NULL DEFAULT 0 CHECK (is_user_modified IN (0, 1)),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE(agent_id, version)
);
CREATE INDEX idx_prompt_versions_lookup ON agent_prompt_versions(agent_id, status, version DESC);

CREATE TABLE agent_runtime_configs (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id                TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    version                 INTEGER NOT NULL,
    runtime_type            TEXT NOT NULL CHECK (runtime_type IN ('master_graph', 'memory_graph', 'langgraph_agent', 'deep_agent', 'js_sandbox', 'remote_a2a')),
    llm_endpoint_id         TEXT REFERENCES llm_endpoints(id) ON DELETE RESTRICT,
    model_name              TEXT,
    fallback_endpoint_id    TEXT REFERENCES llm_endpoints(id) ON DELETE SET NULL,
    fallback_model_name     TEXT,
    model_params_json       TEXT NOT NULL DEFAULT '{}',
    deep_agent_policy_json  TEXT NOT NULL DEFAULT '{"backend":"state","subagents_enabled":false}',
    code_source             TEXT,
    input_schema_json       TEXT,
    task_timeout_sec        INTEGER NOT NULL DEFAULT 120 CHECK (task_timeout_sec BETWEEN 5 AND 1800),
    max_iterations          INTEGER NOT NULL DEFAULT 10 CHECK (max_iterations BETWEEN 1 AND 50),
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE(agent_id, version)
);

CREATE TABLE agent_tool_permissions (
    agent_id                TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    tool_id                 INTEGER NOT NULL REFERENCES integration_tools(id) ON DELETE CASCADE,
    tool_name               TEXT NOT NULL,
    enabled                 INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    requires_approval       INTEGER NOT NULL DEFAULT 1 CHECK (requires_approval IN (0, 1)),
    quarantined             INTEGER NOT NULL DEFAULT 0 CHECK (quarantined IN (0, 1)),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (agent_id, tool_id)
);
CREATE INDEX idx_agent_tool_perms_active ON agent_tool_permissions(agent_id, enabled);

CREATE TABLE remote_agents (
    agent_id                TEXT PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
    base_url                TEXT NOT NULL,
    agent_card_json         TEXT,
    auth_scheme             TEXT NOT NULL DEFAULT 'bearer' CHECK (auth_scheme IN ('none', 'bearer', 'api_key')),
    last_card_fetch_at      TEXT,
    last_health_status      TEXT NOT NULL DEFAULT 'unknown' CHECK (last_health_status IN ('unknown', 'online', 'offline')),
    poll_interval_sec       INTEGER NOT NULL DEFAULT 60 CHECK (poll_interval_sec >= 15)
);
