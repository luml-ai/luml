---
title: "luml-api"
slug: "/release-notes/api"
sidebar_position: 2
description: "What changed in each version of luml-api"
---

## 0.7.0

### Before you upgrade

- `luml-api` requires `fnnx` 0.2, and `pyfnx-utils` is no longer installed.
  `luml-sdk` 0.6 requires an older `fnnx`, so upgrade `luml-sdk` to 0.7 in the
  same environment.

### Added

- `client.skills` manages the skills of an organization and of its agents:
  uploading a skill and its versions, setting the stage of a version,
  downloading, giving a skill to an agent and taking it back.
- `client.agent_secrets` manages the secrets that agents use: the secrets of
  the organization, giving one to an agent and taking it back, and the secrets
  an agent owns.
- `client.artifacts.open_remote()` opens an artifact in its bucket. The
  `RemoteArtifact` it gives reads one member, or a byte range of one, without
  downloading the artifact. `FileDownloadError` reports a failed read.
- `LumlClient(scope_to_orbit=True)` takes the organization and orbit IDs as
  given, without looking up the account, and refuses a request outside that
  orbit. It is always on for the work tokens of Prisma agents.
- `RateLimitError` reports a 429 from a rate limit of the platform. It is an
  `APIStatusError`, so code that catches `APIStatusError` keeps working.
- `LumlClient` and `AsyncLumlClient` take `max_retries`, how many times a
  request is sent again, 2 by default. 0 turns retries off.

### Changed

- A model upload applies the manifest patches of the artifact and reads its
  metadata sidecars, so the platform stores the tags as patched.
- The client sends a request again when the platform did not process it:
  after a 429 for every method, and after a 502, a 503 or a failed connection
  for a GET. It waits for `Retry-After` when that is 60 seconds or less and
  raises at once when it is longer; without `Retry-After` the wait grows from
  0.5 to 8 seconds. A 500, a 504 and a timeout are not retried, and neither is
  a write after a server error, because it may already have been applied.
- A request whose `content` is a stream, such as a generator, an iterator or
  a file, is not sent again, because the first send uses up the stream.

## 0.6.0

### Changed

- The API client uses `httpx2` instead of `httpx`. Catch
  `luml_api.APIStatusError` for API error responses and
  `luml_api.APIConnectionError` for network errors and timeouts.
- When `httpx` is installed, escaping HTTP errors also inherit from the
  matching `httpx` exception. Existing `except httpx.HTTPError`,
  `except httpx.ConnectError` and `except httpx.HTTPStatusError` handlers
  continue to work. This compatibility layer will be removed in the next major
  release. The client does not require `httpx` and does not change its imports
  or classes in the user's process.
- Responses use `httpx2.Response`. Their attributes, including `status_code`,
  `headers` and `json()`, remain available, but
  `isinstance(error.response, httpx.Response)` is no longer supported.

### Added

- An agent skill written for the installed version ships with the package:
  `python -m luml_api skills list`, `show <name>` and `files <name>`.

### Fixed

- A client that cannot resolve its organization, orbit or collection closes
  its connections before the error is raised.

## 0.5.0

### Added

- `flows` resource for the flows on an orbit's Flow page: `expose()`,
  `list()`, `get()` and `remove()`.
- `live_sessions` resource for the live sessions an orbit serves through its
  relay: `start()`, `list()`, `get()`, `heartbeat()`, `view_token()` and
  `end()`.
- `relays` resource for the relays an organization can use: `list()`, `get()`
  by ID or label, `create()`, `update()`, `rotate_token()` and `delete()`.
- `Orbit` has a `relay_id` field. `orbits.create()` accepts `relay_id`, and
  `orbits.update()` accepts `relay_id` and `clear_relay`.
- `LumlClient.close()` and `AsyncLumlClient.aclose()` close the HTTP
  connections of the client. Both clients also work as context managers.
- `artifacts.download()` accepts the name or the file name of an artifact in
  place of its ID.

### Fixed

- `artifacts.upload()` no longer fails for a file that is large enough to
  need a multipart upload. Earlier versions requested the part URLs from a
  wrong API route.
- `artifacts.upload()` marks the artifact as `upload_failed` after any upload
  error, not only after `FileUploadError`, and raises the error again.
- `artifacts.upload()` reads the file format from the last extension. A file
  name with several dots, such as `model.v2.fnnx`, is no longer rejected.
- `artifacts.upload()` of `AsyncLumlClient` accepts `.tar` files, as
  `LumlClient` already does.
- `artifacts.get()` finds an artifact that is not on the first page of its
  collection: an ID is read directly and a name is searched on all pages.
- `tracks.get()` by name searches all pages of tracks.
- A collection name given to the client as the default collection must match
  exactly. A collection whose name only contains the given text is no longer
  selected.

### Security

- Monitoring requests go only to the origin of the Satellite's base URL. A
  deployment whose monitoring URL has another scheme, host or port raises
  `LumlAPIError` before a request is sent, so the API key cannot reach a
  foreign host.

## 0.4.0

### Before you upgrade

- `artifacts.delete()` deletes the artifact's file from the bucket through a
  presigned URL and then removes the record. Earlier versions sent one delete
  request to the platform and did not contact the bucket.
- `artifacts.delete()` raises `ArtifactDeleteError` when the artifact is not
  deleted. Its `reason` is `not_found`, `deployments`, `tracks`,
  `not_pending_deletion` or `storage_error`. An unknown artifact ID no longer
  raises `NotFoundError`.

### Added

- `artifacts.get_lineage()` returns the `LineageGraph` around an artifact,
  limited to `depth` levels when `depth` is given.
- `artifacts.log_lineage()` and `artifacts.log_lineage_inputs()` record which
  artifacts were produced from which, and `artifacts.remove_lineage()` removes
  such a connection.
- `artifacts.upload()` and `artifacts.create()` accept `lineage_inputs`, the
  IDs of the artifacts the new artifact was produced from.
- `artifacts.delete_batch()` deletes several artifacts in one call. It returns
  an `ArtifactsDeleteResult` with the deleted IDs and one failure, with its
  reason, for every artifact that was not deleted.
- `artifacts.delete()` and `artifacts.delete_batch()` accept `force=True`,
  which removes the records and leaves the files in the bucket. Deployments
  and tracks still block the deletion.
- `ArtifactDeleteError` carries the `reason` and the `deployments` and
  `tracks` that block a deletion.
- `ArtifactBatchDeleteError` is raised when a platform request interrupts
  `artifacts.delete_batch()`. It carries the `deleted`, `failed` and
  `not_completed` artifacts.

## 0.3.0

### Added

- `tracks` resource for tracks, their stages and the artifacts added to them:
  `create()`, `list()`, `get()`, `update()`, `delete()`, `list_stages()`,
  `list_tags()`, `add_artifact()`, `get_artifact()`,
  `get_artifact_by_stage()`, `list_artifacts()`, `update_artifact()`,
  `remove_artifact()` and `remove_batch_artifacts()`.
- `deployments` resource: `list()` and `get()` by ID or name return
  `Deployment` records.
- `deployments.monitoring()` returns the monitoring sections of a deployment,
  read from its Satellite: `header()`, `overview()`, `runtime()`,
  `data_quality()`, `feature_drift()`, `output_drift()`,
  `reference_profile()`, `alerts()`, `traces()`, `trace()` and `worker()`.
- `satellites.get()` returns a `Satellite` record. `Satellite.operations()`
  lists the endpoints of the Satellite's own API, and `Satellite.request()`
  calls one of them with the client's API key.
- `collections.list()` and `collections.list_all()` accept `tags` and return
  the collections that have at least one of the given tags.
- `collections.list_tags()` returns the tags used by the collections of an
  orbit.
- Exceptions for monitoring calls: `CapabilityNotSupportedError`,
  `UnsupportedCapabilityVersionError`, `NotAvailableInVersionError`,
  `ContractViolationError` and `SatelliteOutOfSyncError`.

## 0.2.0

### Added

- `artifacts.list()` and `artifacts.list_all()` accept `search`, a
  case-insensitive part of the artifact name.

### Changed

- `bucket_secrets.create()` checks the bucket before it creates the secret:
  it uploads a test file, reads it with a range request and deletes it. A
  failed check raises `LumlAPIError`, and the secret is not created.
- `artifacts.update()` ignores `file_name`. Passing it emits a
  `DeprecationWarning`, and the argument will be removed in a future version.

### Fixed

- `artifacts.update()` and `artifacts.upload()` of `AsyncLumlClient` return an
  `Artifact`. Earlier versions returned the raw response dictionary.

## 0.1.1

### Added

- `S3BucketSecret` and `AzureBucketSecret` have an `orbits` field with the
  orbits that use the bucket secret.

## 0.1.0

First release.

### Added

- `LumlClient` and `AsyncLumlClient` for the LUML REST API, authenticated
  with an API key from the `api_key` argument or the `LUML_API_KEY`
  environment variable.
- A default organization, orbit and collection for the client, each given by
  ID or name. `AsyncLumlClient` sets them with `setup_config()`.
- `organizations` resource: `list()` and `get()`.
- `orbits` and `bucket_secrets` resources: `list()`, `get()`, `create()`,
  `update()` and `delete()`.
- `collections` resource: `list()`, `list_all()`, `get()`, `create()`,
  `update()` and `delete()`.
- `artifacts` resource: `list()`, `list_all()`, `get()`, `upload()`,
  `download()`, `create()`, `update()`, `delete()`, `download_url()` and
  `delete_url()`.
- `artifacts.upload()` and `artifacts.download()` transfer files to and from
  S3-compatible and Azure buckets. `artifacts.upload()` reports progress
  through `on_progress`.
- `APIStatusError` for API error responses, with one subclass for each of the
  statuses 400, 401, 403, 404, 409 and 422 and one for 5xx.
- Support for Python 3.12 and newer.
