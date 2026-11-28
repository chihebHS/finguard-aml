# FinGuard alert API image (also runs the CLI: scoring, monitoring, copilot jobs).
#   docker build -t finguard-api .
#   docker run -p 8000:8000 --env-file .env finguard-api
FROM python:3.11.18-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    MLFLOW_DISABLE_AGENT_HINT=1

# Debian security updates, plus the OpenMP runtime LightGBM needs.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.5.4 /uv /usr/local/bin/uv

WORKDIR /app
# Dependencies first: this layer is cached until uv.lock changes.
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
COPY contracts ./contracts
COPY knowledge ./knowledge
RUN uv sync --locked --no-dev

# Non-root runtime user; the image needs no write access.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin finguard
USER 10001

ENV PATH="/app/.venv/bin:${PATH}" \
    FINGUARD_ENV=azure \
    FINGUARD_ML__MODEL_DIR=az://models/champion
EXPOSE 8000
CMD ["finguard", "serve", "--host", "0.0.0.0", "--port", "8000"]
