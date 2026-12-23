# LUML Prisma

`luml-prisma` is the client of a Prisma agent. It connects a machine to a [LUML](https://luml.ai) organization as one of its agents, and the organization then gives this agent work from the platform.

The client pairs with the platform once, with a pairing key. After that it asks the platform for new messages at intervals. When the platform has a wake-up gateway, the client also keeps a WebSocket connection to it, so that work starts without a wait for the next poll. The client keeps the identity and the memory of the agent in a local directory. It also receives the skills and the secrets that the organization gives to the agent, and it can install a newer version of itself when the platform offers one.

Version 0.3.0 replaces the local engine and the browser UI of versions 0.2.x. An installation of 0.2.x does not become an agent client by an upgrade alone: it needs a pairing key from the platform.

## Installation

```bash
pip install luml-prisma
```

The package needs Python 3.12 or later.

## Usage

Create an agent in your organization on the platform and copy its pairing key. Then start the client:

```bash
export LUML_PRISMA_PAIRING_KEY=<pairing key>
luml-prisma
```

Without the variable, the client asks for the pairing key on its first start. Later starts use the saved identity.

The `luml-prisma` command starts the agent with a mock harness. It pairs the agent, reports its capabilities and keeps its memory, but it does not run coding sessions. Sessions with Claude Code, Codex or opencode are run by the LUML session runner, which adds its handlers to this client and comes as two container images:

- `ghcr.io/luml-ai/luml-client`: the client with the session runner.
- `ghcr.io/luml-ai/luml-session`: the image in which each session runs.

The scripts `runner/start-docker.sh` and `runner/start-kubernetes.yaml` in the [repository](https://github.com/luml-ai/luml) start them.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `--platform-url` | `https://api.luml.ai` | Base URL of the platform. |
| `--data-dir` | `~/.luml/prisma/client` | Directory for the identity and the memory of the agent. |
| `--poll-interval` | `30` | Seconds between polls when the wake-up gateway is not connected. |
| `--connected-poll-interval` | `600` | Seconds between polls while the wake-up gateway is connected. |
| `--harness-name` | `mock` | Name of the mock harness that the client reports. |
| `--capabilities` | update, memory, skills, secrets | JSON object of the capabilities that the client reports. |

One data directory belongs to one agent. To start a second agent on the same machine, give it another `--data-dir`.

## Documentation

- [Prisma documentation](https://docs.luml.ai/apps/prisma/overview)
- [Release notes](https://docs.luml.ai/release-notes/prisma)
