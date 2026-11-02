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
# Stage 2: Install Command Code CLI (Node.js 22 Slim)
# ==========================================
FROM node:22-slim AS cli-builder
RUN npm install -g command-code \
    && rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx /root/.npm

# ==========================================
# Stage 3: Python Virtual Environment (uv)
# ==========================================
FROM python:3.12-slim AS python-builder
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && uv cache clean

# ==========================================
# Stage 4: Lean Runtime Environment (Python 3.12 Slim)
# ==========================================
FROM python:3.12-slim AS runner

# Copy Node runtime binary and Command Code package from cli-builder
COPY --from=cli-builder /usr/local/bin/node /usr/local/bin/node
COPY --from=cli-builder /usr/local/lib/node_modules/command-code /usr/local/lib/node_modules/command-code
RUN ln -s /usr/local/bin/node /usr/bin/node \
    && ln -s /usr/local/lib/node_modules/command-code/dist/index.mjs /usr/local/bin/cmdc \
    && ln -s /usr/local/lib/node_modules/command-code/dist/index.mjs /usr/local/bin/cmd \
    && ln -s /usr/local/lib/node_modules/command-code/dist/index.mjs /usr/local/bin/command-code \
    && ln -s /usr/local/lib/node_modules/command-code/dist/index.mjs /usr/local/bin/commandcode

# Pre-create non-root appuser and home directory BEFORE copying app files
RUN mkdir -p /app/data /app/secrets /home/appuser/.commandcode && \
    useradd -u 10001 -m -s /bin/bash appuser && \
    echo '{"installed":true}' > /home/appuser/.commandcode/config.json && \
    chown -R appuser:appuser /app /home/appuser

WORKDIR /app

# Copy Python virtual environment from python-builder with correct ownership directly (no chown -R layer bloat)
COPY --from=python-builder --chown=appuser:appuser /app/.venv /app/.venv

# Copy compiled frontend assets from Stage 1
COPY --from=frontend-builder --chown=appuser:appuser /build/dist ./ui/frontend/dist

# Copy application source code with correct ownership directly
COPY --chown=appuser:appuser mbi/ ./mbi/
COPY --chown=appuser:appuser mbi_api/ ./mbi_api/
COPY --chown=appuser:appuser ui/ ./ui/
COPY --chown=appuser:appuser config/ ./config/
COPY --chown=appuser:appuser templates/ ./templates/
COPY --chown=appuser:appuser scripts/ ./scripts/
COPY --chown=appuser:appuser start.py ./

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
