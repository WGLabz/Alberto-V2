#!/usr/bin/env bash
# ==============================================================================
# infra/entrypoint.sh — Initialize bind-mounted /data volume & drop privileges
# Ensures host-mounted ../data:/data has required subdirectories and Linux UID
# isolation before exec-ing the Control Plane strictly as butler-control (1001).
# ==============================================================================
set -euo pipefail

DATA_ROOT="${ALBERTO_DATA_DIR:-/data}"

mkdir -p \
  "${DATA_ROOT}/control" \
  "${DATA_ROOT}/bots/browser-agent/profile" \
  "${DATA_ROOT}/helpers" \
  "${DATA_ROOT}/files" \
  "${DATA_ROOT}/backups" \
  "${DATA_ROOT}/memory/markdown/global" \
  "${DATA_ROOT}/memory/markdown/users" \
  "${DATA_ROOT}/memory/markdown/projects" \
  "${DATA_ROOT}/memory/markdown/agents" \
  "${DATA_ROOT}/memory/markdown/knowledge" \
  "${DATA_ROOT}/memory/markdown/decisions" \
  "${DATA_ROOT}/memory/markdown/archive" \
  "${DATA_ROOT}/memory/graph" \
  "${DATA_ROOT}/memory/ops" \
  "${DATA_ROOT}/memory/journal" \
  "${DATA_ROOT}/memory/index/chroma" \
  "${DATA_ROOT}/memory/staging/uploads" \
  "${DATA_ROOT}/memory/staging/tmp_writes" \
  "${DATA_ROOT}/memory/backups"

# Apply strict UID ownership & directory permissions on mounted volume
chown -R butler-control:butler-control "${DATA_ROOT}/control" "${DATA_ROOT}/helpers" "${DATA_ROOT}/files" "${DATA_ROOT}/backups"
chown -R butler-memory:butler-memory "${DATA_ROOT}/memory"
chown -R butler-worker:butler-worker "${DATA_ROOT}/bots"

chmod 0700 "${DATA_ROOT}/control" "${DATA_ROOT}/memory" "${DATA_ROOT}/bots/browser-agent/profile"

exec gosu butler-control "$@"
