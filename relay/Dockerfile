FROM ghcr.io/astral-sh/uv:0.12.23 AS uv

FROM python:3.14-slim-bookworm

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy
ENV PATH="/app/.venv/bin:$PATH"

COPY --from=uv /uv /bin/uv
COPY pyproject.toml uv.lock /app/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra server --no-install-project

COPY README.md /app/README.md
COPY luml_relay /app/luml_relay

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra server && \
    chgrp -R 0 /app && \
    chmod -R g=u /app

USER 10001:0

EXPOSE 8080

ENTRYPOINT ["luml-relay", "serve"]
