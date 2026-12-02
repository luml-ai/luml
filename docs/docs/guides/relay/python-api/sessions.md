---
sidebar_label: "Sessions"
sidebar_position: 1
---

<a id="luml_relay.luml"></a>

# luml_relay.luml

Registration of an agent's session with LUML; needs the luml extra.

<a id="luml_relay.luml.LumlSessionError"></a>

## LumlSessionError Objects

```python
class LumlSessionError(Exception)
```

LUML cannot be used for the session; the message names the cause.

<a id="luml_relay.luml.LumlTokens"></a>

## LumlTokens Objects

```python
class LumlTokens()
```

The session's current `expose` token, renewed through heartbeats.

<a id="luml_relay.luml.expose_through_luml"></a>

#### expose_through_luml

```python
async def expose_through_luml(
        organization: str,
        orbit: str,
        label: str | None,
        service: LocalService,
        stop: asyncio.Event,
        reconnect: ReconnectPolicy | None = None
) -> None
```

Start a bare session at LUML and serve it until `stop` is set or LUML ends it.

The API key and the address of LUML come from the environment variables the API
client reads. Raises LumlSessionError when LUML cannot be used, and
AgentRefusedError when the relay refuses the agent.

<a id="luml_relay.luml.serve_session"></a>

#### serve_session

```python
async def serve_session(
        client: AsyncLumlClient,
        started: LiveSessionStart,
        service: LocalService,
        stop: asyncio.Event,
        reconnect: ReconnectPolicy | None = None,
        connected: asyncio.Event | None = None
) -> None
```

Serve a started session until `stop` is set or LUML ends it.

`client` must be configured with the session's organization and orbit. The agent
connects to the relay, heartbeats report its connection and bring renewed tokens.
Setting `stop` ends the session at LUML; `connected`, when given, is set once the
agent first connects. Raises LumlSessionError when LUML refuses a heartbeat for
good, and AgentRefusedError when the relay refuses the agent.

