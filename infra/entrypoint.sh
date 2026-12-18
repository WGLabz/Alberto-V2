#!/usr/bin/env bash
# ==============================================================================
# infra/entrypoint.sh — Initialize bind-mounted /data boundaries & multi-UID broker
# Sets strict Linux UID/GID ownership (0600/0700) on top-level ../data:/data dirs,
# then execs PrivilegeBroker (alberto.launcher.priv_broker) which drops:
#   alberto.hub -> 1001 (butler-control)
#   memory-agent -> 1002 (butler-memory)
#   specialist workers -> 1003 (butler-worker)
# Per-bot & memory subdirs are created on demand with matching UID ownership.
# ==============================================================================
set -euo pipefail

DATA_ROOT="${ALBERTO_DATA_DIR:-/data}"
RUN_DIR="/run/alberto"

if [ "$(id -u)" -ne 0 ]; then
  # Non-root override (e.g. docker run --user 1001): run directly without broker
  unset ALBERTO_LAUNCHER_SOCKET || true
  exec "$@"
fi

# Only top-level UID-boundary directories; services create their own subdirs inside
mkdir -p \
  "${RUN_DIR}" \
  "${DATA_ROOT}/control" \
  "${DATA_ROOT}/helpers" \
  "${DATA_ROOT}/files" \
  "${DATA_ROOT}/users" \
  "${DATA_ROOT}/souls_history" \
  "${DATA_ROOT}/backups" \
  "${DATA_ROOT}/memory" \
  "${DATA_ROOT}/bots"

# Runtime broker socket dir: root-owned, group-accessible only to butler-control (1001)
chown root:butler-control "${RUN_DIR}"
chmod 0750 "${RUN_DIR}"

# 1001 butler-control: Control Plane DBs & Vault (0700 dir, 0600 files)
chown -R butler-control:butler-control \
  "${DATA_ROOT}/control" \
  "${DATA_ROOT}/helpers" \
  "${DATA_ROOT}/files" \
  "${DATA_ROOT}/users" \
  "${DATA_ROOT}/souls_history" \
  "${DATA_ROOT}/backups"
chmod 0700 "${DATA_ROOT}/control" "${DATA_ROOT}/files" "${DATA_ROOT}/users" "${DATA_ROOT}/souls_history" "${DATA_ROOT}/backups"
chmod 0750 "${DATA_ROOT}/helpers"
find "${DATA_ROOT}/control" -maxdepth 1 -type f \( -name '*.db' -o -name 'master.key' \) -exec chmod 0600 {} +

# 1001:1002 Hub + Memory Agent shared boundary (2770: zero access for 1003 specialist workers)
chown -R butler-control:butler-memory "${DATA_ROOT}/memory"
chmod 2770 "${DATA_ROOT}/memory"

# Bot workspaces: Hub (1001) owns parent (0755 for traversal); each bot subdir 2770
# (owned by its worker UID/GID; Hub shares group via extra_groups; other UIDs blocked)
chown butler-control:butler-control "${DATA_ROOT}/bots"
chmod 0755 "${DATA_ROOT}/bots"
for bot_dir in "${DATA_ROOT}/bots"/*; do
  [ -d "${bot_dir}" ] || continue
  if [ "$(basename "${bot_dir}")" = "memory-agent" ]; then
    chown -R butler-memory:butler-memory "${bot_dir}"
  else
    chown -R butler-worker:butler-worker "${bot_dir}"
  fi
  chmod 2770 "${bot_dir}"
  # Keep shared Hub (group) + Worker (owner) prompt/soul/meta/sessions files group-rw (no world)
  find "${bot_dir}" -maxdepth 1 -type f \( -name '*.md' -o -name '.template_meta.json' -o -name 'sessions.db*' \) -exec chmod 0660 {} +
done

# Exec minimal root-owned PrivilegeBroker; it spawns "$@" (alberto.hub) dropped to UID 1001
exec python -m alberto.launcher.priv_broker "$@"
