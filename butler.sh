#!/usr/bin/env bash
# ==============================================================================
# butler.sh — Unified Root CLI & Interactive Menu for Alberto v2
#
# Self-contained layout:
#   backend/   Python 3.12+ Control Plane, Workers, Memory Agent, MCPs, Migrations
#   ui/        Vite + Vue 3 + TypeScript Web App (Global CSS Variables & 2D SVG Bot Village)
#   mobile/    Flutter iOS/Android Mobile App (shared /api/v1)
#   data/      Domain-split SQLite WAL DBs, LadybugDB, Markdown, Chroma, Backups
#   docs/      Architecture, ADRs & management trackers
#   scripts/   POC, DB & operational helper scripts invoked by ./butler.sh
#
# Usage:
#   ./butler.sh              -> Launch interactive menu
#   ./butler.sh <command>    -> Run command directly (e.g. ./butler.sh dev)
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_DIR="${ROOT_DIR}/scripts"
BACKEND_DIR="${ROOT_DIR}/backend"
UI_DIR="${ROOT_DIR}/ui"
MOBILE_DIR="${ROOT_DIR}/mobile"
DATA_DIR="${ROOT_DIR}/data"
TESTS_DIR="${ROOT_DIR}/tests"
INFRA_DIR="${ROOT_DIR}/infra"

# Load shared root .env if present
if [[ -f "${ROOT_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
  set +a
fi

# Resolve host Python executable (no virtualenv)
resolve_python() {
  if command -v python >/dev/null 2>&1; then
    echo "python"
  elif command -v python3 >/dev/null 2>&1; then
    echo "python3"
  else
    echo "Error: python 3.12+ not found on PATH." >&2
    exit 1
  fi
}

cmd_setup() {
  local py
  py="$(resolve_python)"
  echo "[setup] Bootstrapping Alberto v2 (system Python, no venv)..."
  if [[ ! -f "${ROOT_DIR}/.env" && -f "${ROOT_DIR}/.env.example" ]]; then
    cp "${ROOT_DIR}/.env.example" "${ROOT_DIR}/.env"
    echo "[setup] Created ${ROOT_DIR}/.env from .env.example (update oMLX IP/key & auth password)."
  fi

  echo "[setup] Installing backend editable package + dev dependencies into user/system Python..."
  "${py}" -m pip install --user -e "${BACKEND_DIR}" -r "${BACKEND_DIR}/requirements-dev.txt"
  echo "[setup] Done."
}

cmd_dev() {
  local py backend_pid="" ui_pid=""
  py="$(resolve_python)"
  echo "[dev] Starting Alberto v2 Mesh Hub (:${ALBERTO_PORT:-8000}) + Web UI (:5173)..."
  echo "[dev] Open http://localhost:5173  (Ctrl+C stops both)"

  _stop_dev() {
    echo ""
    echo "[dev] Stopping backend and UI..."
    if [[ "${OSTYPE:-}" == msys* || "${OSTYPE:-}" == cygwin* ]]; then
      local p winpid port_pid
      for p in "${ui_pid}" "${backend_pid}"; do
        [[ -z "${p}" ]] && continue
        winpid="$(cat "/proc/${p}/winpid" 2>/dev/null || echo "${p}")"
        taskkill //PID "${winpid}" //T //F >/dev/null 2>&1 || true
      done
      # Catch re-parented WindowsApps python3.x stub children still holding Hub port
      port_pid="$(netstat -ano 2>/dev/null | awk -v port=":${ALBERTO_PORT:-8000}" '$2 ~ port"$" && $4 == "LISTENING" {print $5; exit}' || true)"
      [[ -n "${port_pid}" && "${port_pid}" != "0" ]] && taskkill //PID "${port_pid}" //T //F >/dev/null 2>&1 || true
    else
      [[ -n "${ui_pid}" ]] && kill -TERM "${ui_pid}" 2>/dev/null || true
      [[ -n "${backend_pid}" ]] && kill -TERM "${backend_pid}" 2>/dev/null || true
    fi
    exit 0
  }
  trap _stop_dev INT TERM EXIT

  "${py}" -m alberto.hub &
  backend_pid=$!
  (cd "${UI_DIR}" && npm run dev) &
  ui_pid=$!
  wait
}
cmd_backend() {
  local py
  py="$(resolve_python)"
  echo "[backend] Starting Alberto v2 Mesh Hub & Control Plane on :${ALBERTO_PORT:-8000}..."
  "${py}" -m alberto.hub
}
cmd_ui() {
  echo "[ui] Starting Vite + Vue 3 Web App in ${UI_DIR} on :5173..."
  (cd "${UI_DIR}" && npm run dev)
}
cmd_mobile()  { echo "[mobile]  Run Flutter Mobile App in ${MOBILE_DIR} (pending Phase 6)"; }

cmd_pocs() {
  local py
  py="$(resolve_python)"
  echo "[pocs] Running validation POCs in ${SCRIPTS_DIR}/pocs/..."
  shopt -s nullglob
  local pocs=("${SCRIPTS_DIR}/pocs"/poc*.py)
  shopt -u nullglob
  if [[ ${#pocs[@]} -eq 0 ]]; then
    echo "[pocs] No POC scripts found."
    return 0
  fi
  for poc in "${pocs[@]}"; do
    echo "[pocs] -> $(basename "${poc}")"
    "${py}" "${poc}"
  done
}

cmd_migrate() {
  local py
  py="$(resolve_python)"
  echo "[migrate] Applying forward-only SQL migrations in ${BACKEND_DIR}/migrations/ -> ${DATA_DIR}/..."
  "${py}" -m alberto.core.db
}

cmd_test() {
  local py
  py="$(resolve_python)"
  echo "[test] Running backend test suite..."
  (cd "${BACKEND_DIR}" && "${py}" -m pytest)
  if [[ -d "${UI_DIR}/node_modules" ]]; then
    echo "[test] Running Web UI unit tests..."
    (cd "${UI_DIR}" && npm run test)
  fi
}

cmd_lint() {
  local py
  py="$(resolve_python)"
  echo "[lint] Running ruff & mypy on backend/..."
  (cd "${BACKEND_DIR}" && "${py}" -m ruff check src ../tests/backend ../tests/integration && "${py}" -m mypy src)
  if [[ -d "${UI_DIR}/node_modules" ]]; then
    echo "[lint] Running ESLint & vue-tsc on ui/..."
    (cd "${UI_DIR}" && npm run lint && npm run typecheck)
  fi
}
cmd_backup()    { echo "[backup]    Create passphrase-encrypted whole-system snapshot in ${DATA_DIR}/backups/"; }
cmd_restore()   { echo "[restore]   Restore verified encrypted snapshot (with tombstone replay)"; }
cmd_status()    { echo "[status]    Inspect Mesh Hub (:8000), active worker ports & Mac mini oMLX connectivity"; }
cmd_docker_up() { docker compose -f "${INFRA_DIR}/docker-compose.yml" --env-file "${ROOT_DIR}/.env" up -d --build; }
cmd_docker_dn() { docker compose -f "${INFRA_DIR}/docker-compose.yml" down; }

cmd_help() {
  cat <<'EOF'
Usage: ./butler.sh [command]

Commands:
  (none)    Launch interactive menu
  setup     Install backend (system/user Python), web (ui/node_modules) & .env files
  dev       Run full local stack (backend/ + ui/)
  backend   Run Control Plane (Mesh Hub + Launcher + Workers) only
  ui        Run Web App (ui/ Vite + Vue 3) dev server
  mobile    Run Flutter Mobile App (mobile/)
  pocs      Run Phase 0 & Memory M0 validation POCs (scripts/pocs/)
  migrate   Apply numbered SQLite migrations across data/control/ & data/memory/ops/
  test      Run backend, ui & mobile test suites
  lint      Run static analysis & type checks across backend/, ui/ & mobile/
  backup      Trigger encrypted whole-system backup
  restore     Restore from encrypted whole-system backup
  docker-up   Build & start production container via infra/docker-compose.yml
  docker-down Stop container via infra/docker-compose.yml
  status      Show running workers, DB health & remote Mac mini oMLX status
  help      Show this help message
EOF
}

dispatch() {
  case "${1:-}" in
    setup)   cmd_setup ;;
    dev)     cmd_dev ;;
    backend) cmd_backend ;;
    ui)      cmd_ui ;;
    mobile)  cmd_mobile ;;
    pocs)    cmd_pocs ;;
    migrate) cmd_migrate ;;
    test)    cmd_test ;;
    lint)    cmd_lint ;;
    backup)      cmd_backup ;;
    restore)     cmd_restore ;;
    docker-up)   cmd_docker_up ;;
    docker-down) cmd_docker_dn ;;
    status)      cmd_status ;;
    help|-h|--help) cmd_help ;;
    *) echo "Unknown command: $1" >&2; cmd_help; exit 1 ;;
  esac
}

interactive_menu() {
  while true; do
    cat <<'EOF'

========================================================
  Alberto v2 — Personal AI Butler Control Menu
========================================================
  1) dev       Start full dev stack (backend/ + ui/)
  2) backend   Start Control Plane & Workers (backend/)
  3) ui        Start Vite Web App (ui/ :5173)
  4) mobile    Run Flutter Mobile App (mobile/)
  5) setup     Bootstrap environments & dependencies
  6) pocs      Run Phase 0 & Memory M0 validation POCs
  7) migrate   Run SQLite schema migrations
  8) test      Run test suites
  9) lint      Run linters & type checks
 10) status    Check Mesh Hub, Workers & oMLX health
 11) backup      Create encrypted whole-system backup
 12) restore     Restore encrypted backup
 13) docker-up   Build & start Docker stack (infra/)
 14) docker-down Stop Docker stack (infra/)
  0) exit        Quit menu
--------------------------------------------------------
EOF
    read -r -p "Select option [0-14]: " choice
    case "${choice}" in
      1)  cmd_dev ;;
      2)  cmd_backend ;;
      3)  cmd_ui ;;
      4)  cmd_mobile ;;
      5)  cmd_setup ;;
      6)  cmd_pocs ;;
      7)  cmd_migrate ;;
      8)  cmd_test ;;
      9)  cmd_lint ;;
      10) cmd_status ;;
      11) cmd_backup ;;
      12) cmd_restore ;;
      13) cmd_docker_up ;;
      14) cmd_docker_dn ;;
      0|q|quit|exit) echo "Bye."; exit 0 ;;
      *)  echo "Invalid choice: ${choice}" ;;
    esac
  done
}

if [[ $# -eq 0 ]]; then
  interactive_menu
else
  dispatch "$@"
fi
