<a id="luml_api._types"></a>

# luml_api._types

<a id="luml_api._types.BucketType"></a>

## BucketType Objects

```python
class BucketType(StrEnum)
```

Options: "s3", "azure

<a id="luml_api._types.CollectionType"></a>

## CollectionType Objects

```python
class CollectionType(StrEnum)
```

Options: "model", "dataset", "experiment", "skill", "model_dataset",
"dataset_experiment", "model_experiment", "mixed".

<a id="luml_api._types.CollectionTypeFilter"></a>

## CollectionTypeFilter Objects

```python
class CollectionTypeFilter(StrEnum)
```

Options: "model", "dataset", "experiment", "skill", "mixed".

<a id="luml_api._types.ArtifactType"></a>

## ArtifactType Objects

```python
class ArtifactType(StrEnum)
```

Options: "model", "experiment", "dataset", "skill"

<a id="luml_api._types.ArtifactStatus"></a>

## ArtifactStatus Objects

```python
class ArtifactStatus(StrEnum)
```

Options: "pending_upload", "uploaded", "pending_deletion", "upload_failed",
"deletion_failed"

<a id="luml_api._types.ArtifactSortBy"></a>

## ArtifactSortBy Objects

```python
class ArtifactSortBy(StrEnum)
```

Options: "created_at", "name", "description", "size", "status", "type"

<a id="luml_api._types.SortOrder"></a>

## SortOrder Objects

```python
class SortOrder(StrEnum)
```

Options: "asc", "desc"

<a id="luml_api._types.CollectionSortBy"></a>

## CollectionSortBy Objects

```python
class CollectionSortBy(StrEnum)
```

Options: "created_at", "name", "description", "type", "total_artifacts"

<a id="luml_api._types.SkillAgent"></a>

## SkillAgent Objects

```python
class SkillAgent(BaseModel)
```

An active agent that has a skill and the version it gets now.

``stage_id`` is set when the agent follows a stage, and is ``None`` when it
is pinned to ``version_id``.

<a id="luml_api._types.SkillAgentIn"></a>

## SkillAgentIn Objects

```python
class SkillAgentIn(BaseModel)
```

An agent that keeps or gets a skill in ``client.skills.update``.

Set ``stage_id`` to follow a stage or ``version_id`` to pin a version. With
neither, an agent that has the skill keeps its choice and a new one gets
the default: Production if a version has it, else the latest version.

<a id="luml_api._types.AgentSkillIn"></a>

## AgentSkillIn Objects

```python
class AgentSkillIn(BaseModel)
```

A skill to give to an agent; the same choice as ``SkillAgentIn``.

<a id="luml_api._types.AgentSecret"></a>

## AgentSecret Objects

```python
class AgentSecret(BaseModel)
```

A secret of the organization for agents; its value is never returned.

<a id="luml_api._types.OwnAgentSecret"></a>

## OwnAgentSecret Objects

```python
class OwnAgentSecret(BaseModel)
```

A secret of one agent only; its value is never returned.

<a id="luml_api._types.GivenAgentSecret"></a>

## GivenAgentSecret Objects

```python
class GivenAgentSecret(BaseModel)
```

A secret of the organization that an agent has.

<a id="luml_api._types.Deployment"></a>

## Deployment Objects

```python
class Deployment(BaseModel)
```

A model deployment on a Satellite, as the Platform records it.

<a id="luml_api._types.LiveSessionStatus"></a>

## LiveSessionStatus Objects

```python
class LiveSessionStatus(StrEnum)
```

Options: "live", "disconnected", "ended".

<a id="luml_api._types.LiveSessionVisibility"></a>

## LiveSessionVisibility Objects

```python
class LiveSessionVisibility(StrEnum)
```

Options: "owner".

<a id="luml_api._types.LiveSession"></a>

## LiveSession Objects

```python
class LiveSession(BaseModel)
```

A service exposed through a relay, as the Platform records it.

<a id="luml_api._types.LiveSessionStart"></a>

## LiveSessionStart Objects

```python
class LiveSessionStart(BaseModel)
```

What an agent needs to connect a newly started session to its relay.

<a id="luml_api._types.LiveSessionHeartbeat"></a>

## LiveSessionHeartbeat Objects

```python
class LiveSessionHeartbeat(BaseModel)
```

Answer to a heartbeat; carries a renewed `expose` token when one is due.

<a id="luml_api._types.Flow"></a>

## Flow Objects

```python
class Flow(BaseModel)
```

A named entry on an orbit's Flow page, pointing at its current session.

<a id="luml_api._types.FlowExposed"></a>

## FlowExposed Objects

```python
class FlowExposed(BaseModel)
```

The exposed flow, what its agent needs to connect, and the Flow page.

<a id="luml_api._types.RelayStatus"></a>

## RelayStatus Objects

```python
class RelayStatus(StrEnum)
```

Options: "enabled", "draining".

<a id="luml_api._types.RelayKind"></a>

## RelayKind Objects

```python
class RelayKind(StrEnum)
```

Options: "managed", "own".

<a id="luml_api._types.Relay"></a>

## Relay Objects

```python
class Relay(BaseModel)
```

A relay sessions are served through; managed relays have no organization.

<a id="luml_api._types.RelayWithToken"></a>

## RelayWithToken Objects

```python
class RelayWithToken(BaseModel)
```

A relay with its plaintext token, answered once when the token is issued.

<a id="luml_api._types.Satellite"></a>

## Satellite Objects

```python
class Satellite(_SatelliteRecord)
```

A Satellite record bound to its Platform and machine APIs.

<a id="luml_api._types.Satellite.operations"></a>

#### operations

```python
def operations(facet: str | None = None) -> list[dict[str, Any]]
```

List the Satellite's endpoints from its stored OpenAPI document.

The document is the one the Satellite pushed to the Platform when it
paired; the Satellite itself is not contacted. Each entry describes one
operation: method, path template, summary, description, parameters and
security.

**Arguments**:

- `facet` - Only list operations tagged with this facet id, for example "deployment:monitoring". None lists every operation.
  

**Returns**:

  list of dicts with "method", "path", "summary", "description",
  "parameters" and "security".
  

**Raises**:

- `LumlAPIError` - If the Satellite paired without an OpenAPI document, so no description is available.
  

**Example**:

```python
satellite = luml.satellites.get("0199c9cd-3e36-72c0-b823-040eb8195067")
operations = satellite.operations(facet="deployment:monitoring")
```

<a id="luml_api._types.Satellite.request"></a>

#### request

```python
def request(method: str, path: str, **kwargs: Any) -> Any
```

Perform one HTTP call against the Satellite's own API.

Sends the request with the client's bearer key and returns the parsed
JSON as-is. Use it together with `operations()` to call endpoints the SDK
has no native method for, such as a custom capability's routes.

**Arguments**:

- `method` - HTTP method, for example "GET".
- `path` - Path relative to the Satellite's base URL, or an absolute URL on the same origin. Any other origin raises before a request is sent, so the key cannot leak to a foreign host.
- `**kwargs` - Passed to the underlying HTTP client, for example `params` or `json`.
  

**Returns**:

  The Satellite's parsed JSON response.
  

**Raises**:

- `LumlAPIError` - If `path` resolves to a different origin than the Satellite's base URL.
- `APIStatusError` - Subclass matching the HTTP error status, if any.
  

**Example**:

```python
satellite = luml.satellites.get("0199c9cd-3e36-72c0-b823-040eb8195067")
health = satellite.request("GET", "/healthz")
```

<a id="luml_api._types.AsyncSatellite"></a>

## AsyncSatellite Objects

```python
class AsyncSatellite(_SatelliteRecord)
```

Async Satellite record bound to its Platform and machine APIs.

<a id="luml_api._types.AsyncSatellite.operations"></a>

#### operations

```python
async def operations(facet: str | None = None) -> list[dict[str, Any]]
```

List the Satellite's endpoints from its stored OpenAPI document.

Async variant of `Satellite.operations`.

<a id="luml_api._types.AsyncSatellite.request"></a>

#### request

```python
async def request(method: str, path: str, **kwargs: Any) -> Any
```

Perform one HTTP call against the Satellite's own API.

Async variant of `Satellite.request`.

