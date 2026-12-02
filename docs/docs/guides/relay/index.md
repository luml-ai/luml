---
title: Exposing a service through a relay
sidebar_label: Overview
sidebar_position: 1
---

# Exposing a service through a relay

A relay makes a web service openable from a browser while the service runs on a machine nobody can reach, such as a job on a cluster. No port is opened on that machine. The `luml-relay` package holds both halves of this: the agent that runs next to the service, and the relay server.

Three parts take part in a session:

1. The **agent** runs next to the service and keeps one outgoing connection to the relay. It forwards requests to a port on the loopback address and nowhere else.
2. The **relay** gives the session a hostname of its own under the relay's base domain, and passes the requests of viewers to the agent. WebSocket connections pass through as well.
3. **LUML** decides who may open the session. It starts the session in an [Orbit](../../documentation/Core-Concepts/orbit.md), issues the tokens the agent and the viewers present, and ends the session.

## What it is used for

| Use | How |
| --- | --- |
| Watching an experiment while it trains | [Relayed Flows](../../apps/lumlflow/relayed_flows.md): `RelayedFlow` from the SDK puts Flow next to the job and shows it on the orbit's Flow page. See the [example](./examples/expose_flow.md). |
| Opening any other web service of a job: TensorBoard, a notebook server, a folder of reports | `luml-relay expose` on the command line, or `expose_through_luml` from Python. Both are described below. |
| Serving the sessions of your own organization | [Running a relay](./running_a_relay.md), for an admin of the organization. |

## Requirements

The orbit needs a relay. It is assigned in the orbit's settings, in the relay field under the bucket; an admin of the [Organization](../../documentation/Core-Concepts/organizations.md) registers relays in the Relays tab of the organization settings.

The machine that runs the service needs the package with the `luml` extra and a LUML API key, created in the LUML web interface under account settings:

```bash
pip install "luml-relay[luml]"
export LUML_API_KEY="luml_your_api_key"
```

To expose Flow, install the SDK with the `flow` extra instead, which brings the relay along: `pip install "luml_sdk[flow]" lumlflow`.

## Exposing a service from the command line

`luml-relay expose` takes the loopback port of a running service and starts a session in an orbit:

```bash
tensorboard --logdir runs --port 6006 &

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

## Exposing a service from Python

A job can expose a service itself for exactly as long as it runs:

```python
import asyncio

from luml_relay.agent import LoopbackService
from luml_relay.luml import expose_through_luml


async def main() -> None:
    stop = asyncio.Event()
    service = LoopbackService(6006)
    exposing = asyncio.create_task(
        expose_through_luml("My organization", "Research", "tensorboard", service, stop)
    )
    try:
        await train()
    finally:
        stop.set()
        await exposing
        await service.aclose()
```

Setting the event ends the session at LUML. The [full example](./examples/expose_service.md) also shows what to do when the session cannot be started, and the [Python API](./python-api/sessions.md) describes the functions.

## Opening a session

A session started this way appears nowhere in the LUML app, and its address alone shows an "Access is needed" page. Only the user who started the session can open it, with a launch link from LUML:

```python
from luml_api import LumlClient

luml = LumlClient(organization="My organization", orbit="Research")

for session in luml.live_sessions.list():
    print(session.id, session.label, session.status)

view = luml.live_sessions.view_token(session_id)
print(view.launch_url)
```

The launch link works once and is valid for five minutes. Opening it stores a cookie for the session's hostname, which keeps the session open in that browser for twelve hours. The [example](./examples/open_session.md) opens the link in the browser and lands on a path of the service.

A flow exposed with `RelayedFlow` needs none of this: it has a card on the orbit's Flow page, and the app opens it.

## When a session ends

- Stopping the agent ends the session.
- `luml.live_sessions.end(session_id)` ends it from anywhere; the agent exits on its next heartbeat.
- An agent that crashes or loses its network cannot end its session. The session turns to `disconnected` after 90 seconds without a heartbeat and ends after an hour without one. An agent that comes back in between continues the session.
- A session that nobody opens for a week is ended, even while its agent is connected.

An ended session stays in the list for a day.

## More

- [Examples](./examples/index.md): exposing a service, opening a session, exposing Flow, managing relays.
- [Running a relay](./running_a_relay.md): registering, deploying and operating a relay.
- [Python API](./python-api/sessions.md) of the agent side, and the [`live_sessions`](../../api-reference/resources/live-sessions.md), [`flows`](../../api-reference/resources/flows.md) and [`relays`](../../api-reference/resources/relays.md) resources of the API client.
- [Release notes](../release-notes/relay.md).
