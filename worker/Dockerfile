# Build context is the repo root (see docker-compose.yml): same rationale as api/Dockerfile.
FROM python:3.12-slim
WORKDIR /app

RUN pip install --no-cache-dir uv==0.11.32

COPY pyproject.toml uv.lock .python-version ./
COPY contracts ./contracts
COPY api ./api
COPY worker ./worker
COPY agents ./agents
COPY enrichment ./enrichment
COPY detection ./detection
# --- Phase A: ingestion --- (config/sources.yaml and fixtures/synthetic_items.jsonl
# are read at runtime by worker.ingestion.sources_config and the FixtureConnector)
COPY config ./config
COPY fixtures ./fixtures
# --- end Phase A: ingestion ---

RUN uv sync --frozen --all-packages

ENV PATH="/app/.venv/bin:${PATH}"

HEALTHCHECK --interval=15s --timeout=10s --start-period=15s --retries=5 \
    CMD uv run celery -A worker.app inspect ping -d celery@$HOSTNAME --timeout 5 || exit 1

CMD ["uv", "run", "celery", "-A", "worker.app", "worker", "--loglevel=info"]
