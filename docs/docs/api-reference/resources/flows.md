<a id="luml_api.resources.flows"></a>

# luml_api.resources.flows

<a id="luml_api.resources.flows.FlowResource"></a>

## FlowResource Objects

```python
class FlowResource()
```

The current user's flows on the configured orbit's Flow page.

<a id="luml_api.resources.flows.FlowResource.expose"></a>

#### expose

```python
def expose(name: str) -> FlowExposed
```

Expose a flow in the configured orbit through the orbit's relay.

Exposing a name the user already has replaces that flow's session, so a
rerun after a crash keeps one card on the Flow page.

**Returns**:

- `FlowExposed` - The flow, the started session for the agent to serve and the address of the orbit's Flow page in the LUML app.
  

**Raises**:

- `ConflictError` - If the orbit has no relay or its relay is draining.
  

**Example**:

```python
luml = LumlClient(
    api_key="luml_your_key",
    organization="0199c455-21ec-7c74-8efe-41470e29bae5",
    orbit="0199c455-21ed-7aba-9fe5-5231611220de",
)
exposed = luml.flows.expose("training")
exposed.app_url
```

<a id="luml_api.resources.flows.FlowResource.list"></a>

#### list

```python
def list() -> list[Flow]
```

List the current user's flows whose session has not ended.

<a id="luml_api.resources.flows.FlowResource.get"></a>

#### get

```python
def get(flow_id: str) -> Flow
```

Read one flow.

**Raises**:

- `NotFoundError` - If the flow does not exist or belongs to another user.

<a id="luml_api.resources.flows.FlowResource.remove"></a>

#### remove

```python
def remove(flow_id: str) -> None
```

Remove a flow and end its session; its agent exits on its next heartbeat.

<a id="luml_api.resources.flows.AsyncFlowResource"></a>

## AsyncFlowResource Objects

```python
class AsyncFlowResource()
```

Async variant of `FlowResource`.

<a id="luml_api.resources.flows.AsyncFlowResource.expose"></a>

#### expose

```python
async def expose(name: str) -> FlowExposed
```

Async variant of `FlowResource.expose`.

<a id="luml_api.resources.flows.AsyncFlowResource.list"></a>

#### list

```python
async def list() -> list[Flow]
```

Async variant of `FlowResource.list`.

<a id="luml_api.resources.flows.AsyncFlowResource.get"></a>

#### get

```python
async def get(flow_id: str) -> Flow
```

Async variant of `FlowResource.get`.

<a id="luml_api.resources.flows.AsyncFlowResource.remove"></a>

#### remove

```python
async def remove(flow_id: str) -> None
```

Async variant of `FlowResource.remove`.

