FROM ghcr.io/astral-sh/uv:0.12.23 AS uv
FROM python:3.14-slim-bookworm

WORKDIR /app
COPY --from=uv /uv /bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY luml_agent_gateway ./luml_agent_gateway
RUN uv sync --frozen --no-dev

USER 10001:0
EXPOSE 8080
ENTRYPOINT [".venv/bin/uvicorn", "luml_agent_gateway.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
