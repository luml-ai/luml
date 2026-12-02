<a id="luml_api.resources.relays"></a>

# luml_api.resources.relays

<a id="luml_api.resources.relays.RelayResource"></a>

## RelayResource Objects

```python
class RelayResource()
```

Relays of the configured organization and the managed relays it may use.

Managed relays are read-only: updating, rotating or deleting one raises
`PermissionDeniedError`.

<a id="luml_api.resources.relays.RelayResource.list"></a>

#### list

```python
def list() -> list[Relay]
```

List the organization's own relays and every managed relay.

<a id="luml_api.resources.relays.RelayResource.get"></a>

#### get

```python
def get(relay_value: str) -> Relay | None
```

Get a relay by ID or exact label.

**Returns**:

  Relay, or None when no relay has that label.
  

**Raises**:

- `NotFoundError` - If no usable relay has that ID.
- `MultipleResourcesFoundError` - If several relays have that label.
  

**Example**:

```python
luml = LumlClient(
    api_key="luml_your_key",
    organization="0199c455-21ec-7c74-8efe-41470e29bae5",
)
relay = luml.relays.get("eu")
relay.kind, relay.online
```

<a id="luml_api.resources.relays.RelayResource.create"></a>

#### create

```python
def create(label: str, base_domain: str, agent_url: str) -> RelayWithToken
```

Register a relay owned by the organization.

**Arguments**:

- `label` - Name shown for the relay.
- `base_domain` - Bare hostname sessions get subdomains of, e.g. `sessions.example.com`.
- `agent_url` - The `ws://` or `wss://` address agents connect to.
  

**Returns**:

- `RelayWithToken` - The relay and its plaintext token. The token is answered only here; the relay process is configured with it.
  

**Raises**:

- `ConflictError` - If another relay already uses the base domain.

<a id="luml_api.resources.relays.RelayResource.update"></a>

#### update

```python
def update(
        relay_id: str,
        label: str | None = None,
        base_domain: str | None = None,
        agent_url: str | None = None,
        status: RelayStatus | None = None
) -> Relay
```

Update an own relay; only the given fields change.

A draining relay keeps serving its sessions but takes no new ones.

**Raises**:

- `ConflictError` - If the base domain or agent address changes while the relay has sessions that have not ended.

<a id="luml_api.resources.relays.RelayResource.rotate_token"></a>

#### rotate_token

```python
def rotate_token(relay_id: str) -> RelayWithToken
```

Issue a new token for an own relay.

The previous token keeps working for a short overlap so the relay can be
restarted with the new one. The plaintext token is answered only here.

<a id="luml_api.resources.relays.RelayResource.delete"></a>

#### delete

```python
def delete(relay_id: str) -> None
```

Delete an own relay; orbits assigned to it lose the assignment.

**Raises**:

- `ConflictError` - If the relay has sessions that have not ended.

<a id="luml_api.resources.relays.AsyncRelayResource"></a>

## AsyncRelayResource Objects

```python
class AsyncRelayResource()
```

Async variant of `RelayResource`.

<a id="luml_api.resources.relays.AsyncRelayResource.list"></a>

#### list

```python
async def list() -> list[Relay]
```

Async variant of `RelayResource.list`.

<a id="luml_api.resources.relays.AsyncRelayResource.get"></a>

#### get

```python
async def get(relay_value: str) -> Relay | None
```

Async variant of `RelayResource.get`.

<a id="luml_api.resources.relays.AsyncRelayResource.create"></a>

#### create

```python
async def create(label: str, base_domain: str, agent_url: str) -> RelayWithToken
```

Async variant of `RelayResource.create`.

<a id="luml_api.resources.relays.AsyncRelayResource.update"></a>

#### update

```python
async def update(
        relay_id: str,
        label: str | None = None,
        base_domain: str | None = None,
        agent_url: str | None = None,
        status: RelayStatus | None = None
) -> Relay
```

Async variant of `RelayResource.update`.

<a id="luml_api.resources.relays.AsyncRelayResource.rotate_token"></a>

#### rotate_token

```python
async def rotate_token(relay_id: str) -> RelayWithToken
```

Async variant of `RelayResource.rotate_token`.

<a id="luml_api.resources.relays.AsyncRelayResource.delete"></a>

#### delete

```python
async def delete(relay_id: str) -> None
```

Async variant of `RelayResource.delete`.

