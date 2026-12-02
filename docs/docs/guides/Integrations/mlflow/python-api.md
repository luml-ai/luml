---
sidebar_label: "Python API"
sidebar_position: 3
---

<a id="luml_mlflow.sync"></a>

# luml_mlflow.sync

Upload runs to their orbit from Python.

The functions here do what the ``luml-mlflow`` command does. ``sync`` uploads
one run, ``sync_experiment`` uploads every waiting run of an MLflow experiment,
and ``status`` reads the upload state of a run. All three are importable from
``luml_mlflow`` directly.

A run is uploaded to a collection named after its MLflow experiment, which is
created on first use. An MLflow run id is also the id of its LUML experiment.

<a id="luml_mlflow.sync.SyncResult"></a>

## SyncResult Objects

```python
@dataclass(frozen=True)
class SyncResult()
```

Outcome of an upload, or the upload state of a run.

**Attributes**:

- `run_id` - The MLflow run id, which is also the LUML experiment id.
- `status` - ``not_uploaded``, ``uploading``, ``uploaded`` or ``failed``.
- `artifact_ids` - Ids of the artifacts the run was uploaded as.
- `artifact_urls` - Addresses of those artifacts in the LUML app.
- `collection_id` - Id of the collection the run was uploaded to.
- `skipped_reason` - Why no upload was attempted, such as ``local-only target`` or ``already uploaded``.
- `error` - Why the upload failed.

<a id="luml_mlflow.sync.sync"></a>

#### sync

```python
def sync(
        run_id: str,
        *,
        tracking_uri: str | None = None,
        force: bool = False,
        client: LumlClient | None = None
) -> SyncResult
```

Upload one run to its orbit.

The orbit is the one in the tracking URI the run was logged with. A run
logged to ``luml://local``, a deleted run and a run that is already
uploaded are skipped. A failed upload does not raise: the reason is
returned and recorded on the run.

**Arguments**:

- `run_id` - The MLflow run id.
- `tracking_uri` - Orbit to upload to, as ``luml://<organization>/<orbit>``, for a run that has no orbit stored.
- `force` - Upload again a run that is already uploaded.
- `client` - API client to upload with. By default one is created with the API key from ``LUML_API_KEY``, ``~/.luml.json`` or the keyring.
  

**Returns**:

- `SyncResult` - The new state of the run, with ``skipped_reason`` or ``error`` set when it was not uploaded.

<a id="luml_mlflow.sync.sync_experiment"></a>

#### sync_experiment

```python
def sync_experiment(
        experiment_name_or_id: str,
        *,
        tracking_uri: str | None = None,
        force: bool = False,
        client: LumlClient | None = None
) -> list[SyncResult]
```

Upload every waiting run of an MLflow experiment.

**Arguments**:

- `experiment_name_or_id` - Name or id of the MLflow experiment.
- `tracking_uri` - Orbit to upload to, for runs that have no orbit stored.
- `force` - Upload again the runs that are already uploaded.
- `client` - API client to upload with, as in ``sync``.
  

**Returns**:

- `list[SyncResult]` - One result per run of the experiment; empty when no experiment has that name or id.

<a id="luml_mlflow.sync.status"></a>

#### status

```python
def status(run_id: str) -> SyncResult
```

Read the upload state of a run without uploading it.

**Arguments**:

- `run_id` - The MLflow run id.
  

**Returns**:

- `SyncResult` - The state, the artifacts of a finished upload and the error of a failed one.

