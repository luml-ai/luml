---
title: Relay
sidebar_label: Overview
sidebar_position: 1
---

# Relay

A relay makes a web service openable from a browser while the service runs on a machine nobody can reach, such as a job on a cluster. No port is opened on that machine.

LUML uses the relay for [Relayed Flows](../../apps/lumlflow/relayed_flows.md): a Flow instance that runs next to an experiment and is opened from the orbit's Flow page. Start there. That page covers what a relayed flow needs, how `RelayedFlow` exposes it, who can open it and when it ends.

This section covers the rest of the `luml-relay` package:

- [Running a relay](./running_a_relay.md), for an admin who sets one up for the organization.
- [Examples](./examples/index.md): a relayed flow next to a training job, a relay managed from code, and a service other than Flow.
- The [Python API](./python-api/sessions.md) of the agent.
- [Exposing a service other than Flow](#exposing-a-service-other-than-flow), below.

## How it works

Three parts take part in a relayed flow, and in any other session:

1. The **agent** runs next to the service and keeps one outgoing connection to the relay. It forwards requests to a port on the loopback address and nowhere else. `RelayedFlow` starts the agent for a flow.
2. The **relay** gives the session a hostname of its own under the relay's base domain, and passes the requests of viewers to the agent. WebSocket connections pass through as well.
3. **LUML** decides who may open the session. It starts the session in an [Orbit](../../documentation/Core-Concepts/orbit.md), issues the tokens the agent and the viewers present, and ends the session.

## Exposing a service other than Flow

The agent is not tied to Flow. `luml-relay expose` exposes any web service that listens on a loopback port, under the same [requirements](../../apps/lumlflow/relayed_flows.md#requirements) as a relayed flow: an orbit with a relay and a LUML API key in `LUML_API_KEY`. The machine needs the package with the `luml` extra:

```bash
pip install "luml-relay[luml]"

luml-relay expose 6006 \
  --organization "My organization" \
  --orbit "Research" \
  --label "tensorboard"
```

The command prints the id and the address of the session and serves it until it is stopped. Stopping it with Ctrl+C or a termination signal ends the session at LUML.

| Option | Purpose |
| --- | --- |
| `--organization`, `--orbit` | Where the session is started, by name or id. |
| `--label` | A label for operators of the relay. The LUML app shows it nowhere. |
| `--bearer-token` | A bearer token sent to the service with every request, in place of whatever the viewer sent. Flow needs its session token this way. |
| `--present-loopback-host` | Sends the loopback address as the host instead of the session's public hostname, for a service that refuses unknown hosts. |
| `--relay-url`, `--token` | Connect to a relay directly with an `expose` token that was issued elsewhere, instead of starting a session. The token defaults to `LUML_SESSION_TOKEN`. |

A job can do the same from Python with `expose_through_luml`, for exactly as long as it runs. The [example](./examples/expose_service.md) shows it, and the [Python API](./python-api/sessions.md) describes the function.

### Opening such a session

Unlike a relayed flow, a session started this way has no card in the LUML app, and its address alone shows an "Access is needed" page. Only the user who started the session can open it, with a launch link from LUML:

```python
from luml_api import LumlClient

luml = LumlClient(organization="My organization", orbit="Research")

for session in luml.live_sessions.list():
    print(session.id, session.label, session.status)

view = luml.live_sessions.view_token(session_id)
print(view.launch_url)
```

The launch link works once and is valid for five minutes. Opening it stores a cookie for the session's hostname, which keeps the session open in that browser for twelve hours. The [example](./examples/open_session.md) opens the link in the browser and lands on a path of the service.

### When such a session ends

Stopping the agent ends the session, and `luml.live_sessions.end(session_id)` ends it from anywhere. A session whose agent crashed, or that nobody opens, ends by the same rules as a relayed flow: see [When a flow ends](../../apps/lumlflow/relayed_flows.md#when-a-flow-ends). An ended session stays in the list for a day.
