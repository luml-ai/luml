<a id="luml.flow"></a>

# luml.flow

Expose Flow on an orbit's Flow page from Python; needs the `flow` extra.

<a id="luml.flow.RelayedFlowError"></a>

## RelayedFlowError Objects

```python
class RelayedFlowError(Exception)
```

A RelayedFlow cannot start; the message names the cause.

<a id="luml.flow.RelayedFlow"></a>

## RelayedFlow Objects

```python
class RelayedFlow()
```

Shows a Flow instance as a flow on an orbit's Flow page while it runs.

Use it as a context manager, or call `start` and `stop` where a block cannot
span the work, as across notebook cells. The API key and the address of LUML
come from the environment variables the API client reads. A Flow already
answering on the port is exposed as it is, and when it guards its API with a
session token, `session_token` must be the token from its launch URL;
otherwise one is started on `store_path` with a token of its own and stopped
with the flow. Stopping ends the session this object started, so a later run
that took over the name keeps its own.

<a id="luml.flow.RelayedFlow.start"></a>

#### start

```python
def start() -> str
```

Expose the flow and return its address in the LUML app.

<a id="luml.flow.RelayedFlow.stop"></a>

#### stop

```python
def stop() -> None
```

End the session at LUML and stop what `start` started; harmless twice.

