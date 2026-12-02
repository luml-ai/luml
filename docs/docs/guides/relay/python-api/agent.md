---
sidebar_label: "Agent"
sidebar_position: 2
---

<a id="luml_relay.agent"></a>

# luml_relay.agent

<a id="luml_relay.agent.TokenSource"></a>

## TokenSource Objects

```python
class TokenSource(Protocol)
```

<a id="luml_relay.agent.TokenSource.token"></a>

#### token

```python
async def token() -> str
```

The token to connect with; a renewing source waits while it knows it expired.

<a id="luml_relay.agent.TokenSource.expired"></a>

#### expired

```python
def expired(token: str) -> None
```

The relay closed a connection because `token` expired.

<a id="luml_relay.agent.LocalService"></a>

## LocalService Objects

```python
class LocalService(Protocol)
```

<a id="luml_relay.agent.LocalService.handle"></a>

#### handle

```python
async def handle(stream: Stream) -> None
```

Serve one stream the relay opened; raises StreamResetError when it is reset.

<a id="luml_relay.agent.FixedToken"></a>

## FixedToken Objects

```python
class FixedToken()
```

A token that never changes, for an agent that connects without LUML.

<a id="luml_relay.agent.AgentRefusedError"></a>

## AgentRefusedError Objects

```python
class AgentRefusedError(Exception)
```

The relay refused the agent, or another agent took over the session.

<a id="luml_relay.agent.ReconnectPolicy"></a>

## ReconnectPolicy Objects

```python
@dataclass(frozen=True)
class ReconnectPolicy()
```

Seconds the agent waits before it connects again; the delay doubles up to `max_delay`.

<a id="luml_relay.agent.LoopbackService"></a>

## LoopbackService Objects

```python
class LoopbackService()
```

A service on a port of the loopback address; no other host can be reached.

With `bearer_token`, every request reaches the service with that bearer token in
its Authorization header in place of whatever the viewer sent, as Flow needs its
session token.

**Arguments**:

- `port` - Port of the service on the loopback address.
- `present_loopback_host` - Send the loopback address as the host instead of the session's public hostname.
- `bearer_token` - Bearer token sent to the service with every request.

<a id="luml_relay.agent.Agent"></a>

## Agent Objects

```python
class Agent()
```

Connects a local service to a relay and serves the requests the relay forwards.

**Arguments**:

- `relay_url` - The `ws://` or `wss://` address agents connect to.
- `tokens` - Source of the `expose` token the agent presents.
- `service` - The service that answers the forwarded requests.
- `reconnect` - Delays between connection attempts.

<a id="luml_relay.agent.Agent.run"></a>

#### run

```python
async def run() -> None
```

Serve streams from the relay and reconnect whenever the connection ends.

Runs until cancelled, or raises AgentRefusedError when the relay refuses the agent
or another agent takes over the session.

<a id="luml_relay.agent.Agent.renew_token"></a>

#### renew_token

```python
async def renew_token(token: str) -> None
```

Present a renewed token on the open connection, if there is one.

