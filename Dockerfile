# ==========================================
# Stage 1: Build Frontend SPA (Node.js 22 Alpine)
# ==========================================
FROM node:22-alpine AS frontend-builder
WORKDIR /build

COPY ui/frontend/package.json ui/frontend/package-lock.json* ./
RUN npm ci --prefer-offline --no-audit

COPY ui/frontend/ ./
RUN npm run build

# ==========================================
# Stage 2: Python Virtual Environment (uv)
# ==========================================
FROM python:3.12-slim AS python-builder
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --extra gatekeeper && uv cache clean

# ==========================================
# Stage 3: Lean Runtime Environment (Python 3.12 Slim)
# Pure API Runtime - Zero External CLI Binaries
# ==========================================
FROM python:3.12-slim AS runner

ARG APP_UID=1000
ARG APP_GID=1000

# Pre-create non-root appuser matching host UID/GID and data/secrets/models directories BEFORE copying app files
RUN mkdir -p /app/data /app/secrets /app/models && \
    groupadd -g ${APP_GID} appuser && \
    useradd -u ${APP_UID} -g ${APP_GID} -m -s /bin/bash appuser && \
    chown -R appuser:appuser /app /home/appuser

WORKDIR /app

# Copy Python virtual environment from python-builder with correct ownership directly (no chown -R layer bloat)
COPY --from=python-builder --chown=appuser:appuser /app/.venv /app/.venv

# Copy compiled frontend assets from Stage 1
COPY --from=frontend-builder --chown=appuser:appuser /build/dist ./ui/frontend/dist

# Copy application source code with correct ownership directly
COPY --chown=appuser:appuser mbi/ ./mbi/
COPY --chown=appuser:appuser api/ ./api/
COPY --chown=appuser:appuser sdk/__init__.py ./sdk/
COPY --chown=appuser:appuser sdk/python/ ./sdk/python/
COPY --chown=appuser:appuser ui/__init__.py ./ui/
COPY --chown=appuser:appuser ui/_lib/ ./ui/_lib/
COPY --chown=appuser:appuser config/ ./config/
COPY --chown=appuser:appuser templates/ ./templates/
COPY --chown=appuser:appuser scripts/ ./scripts/
COPY --chown=appuser:appuser start.py ./

RUN chmod -R a+rX /app/mbi /app/api /app/sdk /app/ui /app/config /app/templates /app/scripts /app/start.py

USER appuser

# Configure environment defaults
ENV PYTHONUNBUFFERED=1 \
    MBI_HOST=0.0.0.0 \
    MBI_PORT=8501 \
    MBI_SESSION_REALTIME=1 \
    MBI_REALTIME_PROFILES=mti \
    PATH="/app/.venv/bin:$PATH"

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD /app/.venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/health')" || exit 1

ENTRYPOINT ["/app/.venv/bin/python", "start.py"]
