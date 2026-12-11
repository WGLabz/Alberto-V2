# ==============================================================================
# infra/Dockerfile — Single-Container Multi-Process Production Build (ADR-006)
# Build context: repository root (invoked via infra/docker-compose.yml)
# ==============================================================================

# --- Stage 0: Official multi-arch Deno binary for zero-permission JS Helpers ---
FROM denoland/deno:bin AS deno-bin

# --- Stage 1: Build Thin Web App Static Bundle (ui/) ---
FROM node:22-alpine AS ui-builder
WORKDIR /build/ui
COPY ui/package.json ui/package-lock.json* ./
# npm ci runs once lockfile is generated; fallback to npm install during scaffold
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY ui/ ./
RUN if [ -f index.html ]; then npm run build; else mkdir -p dist; fi

# --- Stage 2: Python 3.12 Runtime + Distinct Service UIDs (Security Threat Model §4) ---
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ALBERTO_ENV=production \
    ALBERTO_HOST=0.0.0.0 \
    ALBERTO_PORT=8000 \
    ALBERTO_DATA_DIR=/data \
    ALBERTO_BACKUP_DIR=/data/backups \
    ALBERTO_LAUNCHER_SOCKET=/run/alberto/launcher.sock

# Minimal system runtime deps + privilege drop utility (gosu) & curl for healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        gosu \
    && rm -rf /var/lib/apt/lists/*

# Enforce OS-level UID isolation inside container (ADR-006 / Security Threat Model §4.1):
#   1001 butler-control -> owns /data/control/*.db (0600) & master.key (0600)
#   1002 butler-memory  -> owns /data/memory/ (0700)
#   1003 butler-worker  -> runs isolated specialist bot-worker processes
RUN groupadd -g 1001 butler-control && useradd -u 1001 -g butler-control -M -s /usr/sbin/nologin butler-control \
 && groupadd -g 1002 butler-memory  && useradd -u 1002 -g butler-memory  -M -s /usr/sbin/nologin butler-memory \
 && groupadd -g 1003 butler-worker  && useradd -u 1003 -g butler-worker  -M -s /usr/sbin/nologin butler-worker

WORKDIR /app/backend

# Install backend dependencies first for optimal layer caching
ARG INSTALL_BROWSER=false
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir -r requirements.txt \
 && if [ "$INSTALL_BROWSER" = "true" ]; then pip install --no-cache-dir "playwright>=1.50.0" && playwright install --with-deps chromium; fi

# Copy backend package, migrations, MCP servers, Deno binary, static UI bundle & volume entrypoint
COPY --from=deno-bin /deno /usr/local/bin/deno
COPY backend/ ./
RUN pip install --no-cache-dir --no-deps -e . \
 && chown -R butler-control:butler-control /app/backend/src/alberto/agents
COPY --from=ui-builder /build/ui/dist /app/ui/dist
COPY infra/entrypoint.sh /usr/local/bin/alberto-entrypoint.sh
RUN chmod +x /usr/local/bin/alberto-entrypoint.sh

# Mounted host volume (../data:/data) holds all persistent state
VOLUME ["/data"]

# ONLY Mesh Hub (:8000) is exposed externally; workers bind strictly to 127.0.0.1:8100-8199
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

ENTRYPOINT ["/usr/local/bin/alberto-entrypoint.sh"]
CMD ["python", "-m", "alberto.hub"]
