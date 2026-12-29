#!/bin/sh
# Usage: start-docker.sh [luml-prisma options]
# Every LUML_RUNNER_* and LUML_PRISMA_* variable set here reaches the client.
# LUML_RUNNER_HARNESS names the harness the client starts with (default claude).
# The harness can later be changed from the agent's profile; a start with another
# LUML_RUNNER_HARNESS replaces that choice.
# LUML_RUNNER_SESSION_PLATFORM_URL is the platform address for sessions, when it
# differs from the client's (a session container does not share its network).
# Harness logins reach the client too, and stay on this machine: they never go to
# the platform. Export one for each harness the client may run, at least for the
# one it starts with:
#   claude:   ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or CLAUDE_CODE_OAUTH_TOKEN
#   codex:    CODEX_AUTH_JSON (the content of ~/.codex/auth.json) or OPENAI_API_KEY
#   opencode: OPENCODE_API_KEY, OPENCODE_GO_API_KEY, ANTHROPIC_API_KEY,
#             OPENAI_API_KEY, GOOGLE_GENERATIVE_AI_API_KEY or OPENROUTER_API_KEY
# Only the names go on the docker command line; docker reads the values from
# this environment.
# LUML_DOCKER_OPTIONS adds docker run options, split on whitespace,
# e.g. LUML_DOCKER_OPTIONS="--network host".
# Run it again to move the client to a new build: it rebuilds both images and
# replaces the client container, keeping the data volume. When no session is
# running and the agent still uses luml-session:0.1.0, the client then switches
# to the rebuilt session image if its harness reports a version. An image the
# platform selected stays in use.
# The client image can also be changed from the agent's profile. The client knows
# its own container by the name passed in LUML_RUNNER_CONTAINER; without it, that
# change is off. The previous container then waits as <name>-previous, doing no
# work: it is removed once the new client confirms, and it takes its name back and
# runs again if the new one keeps exiting or does not confirm within
# LUML_RUNNER_CLIENT_UPDATE_SECONDS (default 300). The new client confirms only
# after it has run and polled the platform for LUML_RUNNER_CLIENT_PROVING_SECONDS
# (default 30, less than the update limit). It also watches the time limit itself:
# when <name>-previous was stopped by hand, it starts it and steps back. Previous
# client images stay on the machine. Running this script replaces an image chosen
# on the profile with luml-client:0.1.0 again.
# Not healed on its own: a new image that cannot run its start wrapper (for example
# one that hangs before it), while <name>-previous was stopped by hand (docker stop
# or docker kill; Docker does not restart it then). No client runs until
#   docker start <name>-previous
# or until this script runs again.
set -euf

cd "$(dirname "$0")/.."
docker build -f runner/Dockerfile --target session -t luml-session:0.1.0 .
docker build -f runner/Dockerfile --target client -t luml-client:0.1.0 .

volume=${LUML_RUNNER_VOLUME:-luml-prisma}
client="${volume}-client"
for name in "${client}-previous" "$client"; do
    if docker container inspect "$name" >/dev/null 2>&1; then
        docker stop "$name"
        docker rm "$name"
    fi
done
env_options=
for name in $(env | sed -n -e 's/^\(LUML_RUNNER_[A-Za-z0-9_]*\)=.*/\1/p' \
    -e 's/^\(LUML_PRISMA_[A-Za-z0-9_]*\)=.*/\1/p'); do
    env_options="$env_options --env $name"
done
for name in ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN CLAUDE_CODE_OAUTH_TOKEN \
    CODEX_AUTH_JSON OPENAI_API_KEY OPENCODE_API_KEY OPENCODE_GO_API_KEY \
    GOOGLE_GENERATIVE_AI_API_KEY OPENROUTER_API_KEY; do
    if printenv "$name" >/dev/null; then
        env_options="$env_options --env $name"
    fi
done
# shellcheck disable=SC2086 # Both option lists are split on purpose.
docker run --detach --restart unless-stopped --name "$client" \
    --group-add "$(stat -c %g /var/run/docker.sock)" \
    --mount type=bind,source=/var/run/docker.sock,target=/var/run/docker.sock \
    --mount "type=volume,source=$volume,target=/data" \
    $env_options --env "LUML_RUNNER_VOLUME=$volume" \
    --env "LUML_RUNNER_CONTAINER=$client" ${LUML_DOCKER_OPTIONS:-} \
    luml-client:0.1.0 --harness-name "${LUML_RUNNER_HARNESS:-claude}" "$@"
