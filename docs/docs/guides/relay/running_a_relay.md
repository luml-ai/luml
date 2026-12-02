---
title: Running a relay
sidebar_label: Running a relay
sidebar_position: 2
---

# Running a relay

A relay is a server process that you run, plus its registration at LUML. This guide is for an admin of an [Organization](../../documentation/Core-Concepts/organizations.md) who sets up a relay for the organization's orbits. To use a relay that already exists, see [Relayed Flows](../../apps/lumlflow/relayed_flows.md).

The relay holds no state of its own. It learns its base domain and the address of the LUML app from LUML when it starts, and asks LUML about every token it is shown.

## 1. Choose the addresses

A relay needs two addresses:

- A **base domain**, such as `flows.example.net`. Every session gets a hostname under it, so the domain needs a wildcard DNS record and a wildcard certificate for `*.flows.example.net`. The base domain must not share a registered domain with the LUML app, because pages served through the relay would otherwise count as the same site as the app.
- An **agent address**, the `wss` address agents connect to, such as `wss://relay.example.net/connect`. The path is always `/connect`.

Both lead to the same relay process. The relay serves plain HTTP, so TLS is terminated in front of it, by a load balancer or a reverse proxy that passes WebSocket upgrades through.

## 2. Register the relay

Register the relay in the Relays tab of the organization settings, with a label, the base domain and the agent address. Registering shows the relay's token once; the process is started with it.

The same can be scripted with the API client:

```python
from luml_api import LumlClient

luml = LumlClient(organization="My organization")

created = luml.relays.create(
    label="eu",
    base_domain="flows.example.net",
    agent_url="wss://relay.example.net/connect",
)
print(created.token)
```

## 3. Start the relay

The relay is published as the container image `ghcr.io/luml-ai/luml-relay`. It runs as a non-root user and listens on port 8080:

```bash
docker run -d -p 8080:8080 \
  -e LUML_BASE_URL=https://api.luml.ai \
  -e LUML_RELAY_TOKEN=dfsrelay_your_relay_token \
  -e LUML_RELAY_COOKIE_SECRET=a_long_random_string \
  ghcr.io/luml-ai/luml-relay:latest
```

The same server runs from the package:

```bash
pip install "luml-relay[server]"
luml-relay serve
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `LUML_RELAY_TOKEN` | — | The relay's token from registration. Required. |
| `LUML_BASE_URL` | `https://api.luml.ai` | Address of the LUML API. |
| `LUML_RELAY_COOKIE_SECRET` | — | Secret that signs the cookies of viewers. Without it, a restarted relay forgets the browser sessions of viewers, who then open their sessions again from LUML. |

When LUML refuses the token, the relay exits with a message that says so.

## 4. Assign the relay to orbits

An orbit uses the relay assigned in its settings, in the relay field under the bucket. From code:

```python
luml = LumlClient(organization="My organization", orbit="Research")
luml.orbits.update(relay_id=created.relay.id)
```

Sessions that are already running keep the relay they started on.

## Limits

The defaults suit a relay for one organization. Each is an option of `luml-relay serve`; with the image, append the options to the `docker run` command.

| Option | Default | Meaning |
| --- | --- | --- |
| `--host`, `--port` | `0.0.0.0`, `8080` | Where the relay listens. |
| `--max-agents` | 1000 | Agents connected at once. One more is refused with status 503. |
| `--max-concurrent-streams` | 100 | Open requests allowed per session. |
| `--max-request-body-bytes` | 104857600 | Largest request body, 100 MiB. |
| `--idle-timeout` | 300 | Seconds a request may pass without any data before the relay ends it. |
| `--cache-window` | 60 | Seconds a verdict of LUML on a token is reused before LUML is asked again. |
| `--max-cache-entries` | 100000 | Verdicts kept; beyond them the oldest are evicted. |
| `--max-validations-in-flight` | 32 | Requests to LUML open at once. More wait for a slot, and one that cannot get it in time is answered "try again". |
| `--max-renewals-per-minute` | 6 | Renewed tokens checked per agent connection and minute. |
| `--report-interval` | 60 | Seconds between reports of the connected agents to LUML. |

Because a verdict is reused for the cache window, a session that was ended at LUML can stay reachable through the relay for up to that long.

## Operating a relay

**Checking that it is online.** The relay reports to LUML once per report interval. The Relays tab shows whether it is online and how many agents are connected; so does `luml.relays.list()`.

**Rotating the token.** Rotating issues a new token and shows it once. The previous token keeps working for ten minutes, so the relay can be restarted with the new one without dropping its sessions.

```python
rotated = luml.relays.rotate_token(relay_id)
```

**Taking a relay out of service.** A draining relay keeps serving its sessions and takes no new ones. A relay can be deleted once every session on it has ended; orbits assigned to it lose the assignment.

```python
from luml_api._types import RelayStatus

luml.relays.update(relay_id, status=RelayStatus.DRAINING)
luml.relays.delete(relay_id)
```

The base domain and the agent address of a relay can be changed only once every session on it has ended. A relay that LUML manages appears in the same list and cannot be changed.

The [example](./examples/manage_relays.md) puts these calls together, and the [`relays`](../../api-reference/resources/relays.md) page of the API client describes them.
