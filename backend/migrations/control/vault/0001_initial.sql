-- ============================================================================
-- FILE 2: data/control/vault.db (chmod 0600 — Isolated Encrypted Secret Vault)
-- ============================================================================

CREATE TABLE integration_credentials (
    owner_type              TEXT NOT NULL CHECK (owner_type IN ('integration_instance', 'llm_provider')),
    owner_id                TEXT NOT NULL,
    secret_key              TEXT NOT NULL,
    encrypted_value         BLOB NOT NULL,
    key_id                  TEXT NOT NULL,
    expires_at              TEXT,
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (owner_type, owner_id, secret_key)
);
