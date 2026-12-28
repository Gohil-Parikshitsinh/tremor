# Build context is the repo root (see docker-compose.yml): the uv workspace needs
# pyproject.toml, uv.lock and every member present to resolve, even though this
# image only runs the api package.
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

RUN uv sync --frozen --all-packages

ENV PATH="/app/.venv/bin:${PATH}"
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)" || exit 1

CMD ["uv", "run", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "api/src"]
