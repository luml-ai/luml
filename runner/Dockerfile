FROM python:3.14-slim-trixie AS packages
RUN apt-get update && apt-get install -y --no-install-recommends patch
COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /uvx /usr/local/bin/
WORKDIR /app
COPY prisma/pyproject.toml prisma/README.md prisma/
COPY prisma/src/ prisma/src/
COPY sdk/python/api/pyproject.toml sdk/python/api/README.md sdk/python/api/
COPY sdk/python/api/luml_api/ sdk/python/api/luml_api/
COPY sdk/python/sdk/pyproject.toml sdk/python/sdk/README.md sdk/python/sdk/
COPY sdk/python/sdk/luml/ sdk/python/sdk/luml/
COPY runner/pyproject.toml runner/uv.lock runner/
COPY runner/prisma/ runner/prisma/
COPY runner/protocol/ runner/protocol/
COPY runner/luml_session_runner/ runner/luml_session_runner/
WORKDIR /app/runner
RUN uv sync --frozen --no-dev --no-editable --no-python-downloads

FROM python:3.14-slim-trixie AS base
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --gid 0 --no-create-home --shell /bin/bash prisma
COPY --from=packages /app/runner/.venv /app/runner/.venv
ENV PATH="/app/runner/.venv/bin:${PATH}"

FROM base AS client
RUN apt-get update && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o 10001 -g 0 -m 0700 /data /data/memory
COPY runner/capabilities.json /app/capabilities.json
ENV LUML_RUNNER_RUNTIME=docker HOME=/data
USER 10001:0
# luml-prisma as PID 1 would ignore SIGTERM. luml-session-client starts it with the
# harness chosen on the agent's profile.
ENTRYPOINT ["/usr/bin/tini", "--", "/bin/sh", "-c", "exec luml-session-client --data-dir /data --capabilities \"$(cat /app/capabilities.json)\" \"$@\"", "luml-prisma"]
CMD ["--harness-name", "claude"]

FROM node:22-trixie-slim AS harnesses
RUN npm install --global @anthropic-ai/claude-code@2.1.350 @openai/codex@0.177.3 opencode-ai@1.19.6 \
    && cp -L "$(command -v claude)" /claude \
    && mkdir /codex \
    && cp "$(npm root -g)"/@openai/codex/node_modules/@openai/codex-linux-*/vendor/*/bin/* /codex/ \
    && cp -L "$(command -v opencode)" /opencode

FROM base AS session
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash ncurses-bin ncurses-term procps ripgrep \
    && rm -rf /var/lib/apt/lists/*
COPY --from=packages /usr/local/bin/uv /usr/local/bin/uvx /usr/local/bin/
COPY --from=harnesses /claude /opencode /usr/local/bin/
# Codex spawns codex-code-mode-host from its own folder for every tool call.
COPY --from=harnesses /codex/ /usr/local/bin/
ENV SHELL=/bin/bash DISABLE_AUTOUPDATER=1 DISABLE_UPDATES=1
USER 10001:0
