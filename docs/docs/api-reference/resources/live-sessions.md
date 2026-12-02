<a id="luml_api.resources.live_sessions"></a>

# luml_api.resources.live_sessions

<a id="luml_api.resources.live_sessions.LiveSessionResource"></a>

## LiveSessionResource Objects

```python
class LiveSessionResource()
```

Live sessions of the configured orbit, exposed through a relay.

<a id="luml_api.resources.live_sessions.LiveSessionResource.start"></a>

#### start

```python
def start(label: str | None = None) -> LiveSessionStart
```

Start a live session in the configured orbit through the orbit's relay.

A bare session appears nowhere in the LUML app; expose a flow through
`flows` to show it on the Flow page.

**Arguments**:

- `label` - Optional label for operators; it is shown nowhere in the app.
  

**Returns**:

- `LiveSessionStart` - The session's public address, the relay address the agent connects to, an `expose` token and the heartbeat interval in seconds.
  

**Raises**:

- `ConflictError` - If the orbit has no relay or its relay is draining.
  

**Example**:

```python
luml = LumlClient(
    api_key="luml_your_key",
    organization="0199c455-21ec-7c74-8efe-41470e29bae5",
    orbit="0199c455-21ed-7aba-9fe5-5231611220de",
)
started = luml.live_sessions.start("training dashboard")
started.public_url
```

<a id="luml_api.resources.live_sessions.LiveSessionResource.list"></a>

#### list

```python
def list() -> list[LiveSession]
```

List the current user's live sessions in the configured orbit.

<a id="luml_api.resources.live_sessions.LiveSessionResource.get"></a>

#### get

```python
def get(session_id: str) -> LiveSession
```

Read one live session.

**Raises**:

- `NotFoundError` - If the session does not exist or the user may not see it.

<a id="luml_api.resources.live_sessions.LiveSessionResource.heartbeat"></a>

#### heartbeat

```python
def heartbeat(
        session_id: str,
        connected: bool,
        token_expires_at: datetime
) -> LiveSessionHeartbeat
```

Report whether the agent's connection to the relay works.

**Arguments**:

- `session_id` - Id of the session.
- `connected` - Whether the agent currently holds a working connection.
- `token_expires_at` - Expiry of the `expose` token the agent holds; the Platform renews the token when it is about to expire.
  

**Returns**:

- `LiveSessionHeartbeat` - The session's status and, when due, a renewed `expose` token. An agent exits once the status is `ended`.

<a id="luml_api.resources.live_sessions.LiveSessionResource.view_token"></a>

#### view_token

```python
def view_token(
        session_id: str,
        destination: str | None = None
) -> LiveSessionViewToken
```

Issue a `view` token and the launch address that exchanges it for a cookie.

**Arguments**:

- `session_id` - Id of the session.
- `destination` - Path on the session's hostname the launch redirects to, such as `/runs/42`; the root when omitted.
  

**Raises**:

- `ConflictError` - If the session has ended.
- `UnprocessableEntityError` - If the destination is not a relative path.

<a id="luml_api.resources.live_sessions.LiveSessionResource.end"></a>

#### end

```python
def end(session_id: str) -> LiveSession
```

End a live session; no further tokens are issued for it.

<a id="luml_api.resources.live_sessions.AsyncLiveSessionResource"></a>

## AsyncLiveSessionResource Objects

```python
class AsyncLiveSessionResource()
```

Async variant of `LiveSessionResource`.

<a id="luml_api.resources.live_sessions.AsyncLiveSessionResource.start"></a>

#### start

```python
async def start(label: str | None = None) -> LiveSessionStart
```

Async variant of `LiveSessionResource.start`.

<a id="luml_api.resources.live_sessions.AsyncLiveSessionResource.list"></a>

#### list

```python
async def list() -> list[LiveSession]
```

Async variant of `LiveSessionResource.list`.

<a id="luml_api.resources.live_sessions.AsyncLiveSessionResource.get"></a>

#### get

```python
async def get(session_id: str) -> LiveSession
```

Async variant of `LiveSessionResource.get`.

<a id="luml_api.resources.live_sessions.AsyncLiveSessionResource.heartbeat"></a>

#### heartbeat

```python
async def heartbeat(
        session_id: str,
        connected: bool,
        token_expires_at: datetime
) -> LiveSessionHeartbeat
```

Async variant of `LiveSessionResource.heartbeat`.

<a id="luml_api.resources.live_sessions.AsyncLiveSessionResource.view_token"></a>

#### view_token

```python
async def view_token(
        session_id: str,
        destination: str | None = None
) -> LiveSessionViewToken
```

Async variant of `LiveSessionResource.view_token`.

<a id="luml_api.resources.live_sessions.AsyncLiveSessionResource.end"></a>

#### end

```python
async def end(session_id: str) -> LiveSession
```

Async variant of `LiveSessionResource.end`.

