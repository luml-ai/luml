## Local Dev

1.  Go to backend folder 
```bash
cd backend
```

2. Create and activate venv 
```bash
uv venv
source .venv/bin/activate
```

3. Install dependencies
```bash
uv sync
```

4. Mark Backend folder as *Sources Root* 
	1. If you are using PyCharm - right-click on backend folder -> Mark Directory as -> Sources Root -> Restart PyCharm
	2. with command
```bash
export PYTHONPATH=./
```

5. Create .env from .env.example (copy variables from .env.example) and fill missing values 

6. Open .env and replace *POSTGRESQL_DSN* with 
```python
POSTGRESQL_DSN=postgresql+asyncpg://user:password@localhost:5432/df_studio
```

7. Start local DB
```bash
docker compose up -d
```

8. Apply migrations
```bash
alembic upgrade head
```

9. Check your db structure
```bash
docker exec -it df-studio-postgres psql -U user -d df_studio
\dt
```

10. Run the app
```bash
uvicorn luml.server:app --reload
```

# 


Please note, that it is crucial to use ruff (https://docs.astral.sh/ruff/)


> Before push and especially PR lint your code with ruff because branches with lint error could not be merged 

```
ruff check .              # Lint files in the current directory.
ruff check . --fix        # Lint and fix any fixable errors.
ruff check path/to/code/  # Lint files in `path/to/code`.
```

## Container startup and migrations

The production image starts Uvicorn directly from its built virtual environment.
It does not resolve or install dependencies at startup, and excludes the dev
dependency group.

For deployments with `MIGRATIONS_IN_APP_PLATFORM=true`, configure the App Platform
`PRE_DEPLOY` job to use the backend image and run this command from `/app`:

```bash
alembic upgrade head
```

The image exposes Alembic through `PATH`; migration jobs use the dependencies
already installed in the image. Give the job the same environment variables as the
backend service: `migrations/env.py` imports the application models, which load the
full application settings, so `POSTGRESQL_DSN` alone is not enough. The platform
job configuration is managed outside this repository.

To inspect migration heads without database or network access:

```bash
docker run --rm --network none <backend-image> alembic heads
```

## Microsoft OAuth

Microsoft sign-in uses the ID token's `email` claim after validating its signature,
audience, issuer, tenant, and lifetime. Microsoft Graph `mail`, `otherMails`, and
`userPrincipalName` are not proof of email ownership and are not used to sign in.

Configure the Microsoft app registration to include the `email` and `xms_edov`
optional claims in ID tokens. `xms_edov` must be the boolean `true`; a signed
`email_verified` claim with the boolean `true` is also accepted. Sign-in fails
with HTTP 403 when neither verification claim is present and true, including for
previously registered Microsoft accounts. Configure these claims before deploying
this change; there is no fallback to an unverified email address.

Microsoft documents `xms_edov` and its domain-verification rules in the
[optional claims reference](https://learn.microsoft.com/en-us/entra/identity-platform/optional-claims-reference).

## Cookie session requests

State-changing requests authenticated by `access_token` or `refresh_token` cookies
must send an `Origin` header matching the API origin or an explicit origin in
`CORS_ORIGINS`. This includes token refresh and logout. Missing, `null`, and
untrusted origins return 403. Browsers send this header automatically; configure
`CORS_ORIGINS` for the frontend origin in cross-origin deployments, including when
`AUTH_COOKIE_SAMESITE=none`.

Bearer JWT, API key, and satellite key requests use the `Authorization` header and
do not require this check. Refresh and logout always use cookies and remain
protected even if an `Authorization` header is supplied.

Request a single artifact deletion URL with
`POST /v1/organizations/{organization_id}/orbits/{orbit_id}/collections/{collection_id}/artifacts/{artifact_id}/delete-url`.
GET on that path is deprecated and kept only for clients that authenticate with
an `Authorization` header (API keys, older SDK releases); cookie sessions get 405
from GET and the artifact status does not change.
## Optional backend observability

The API enables Logfire only when `LOGFIRE_TOKEN` is nonempty. Without a token,
startup, tests and migration jobs do not configure instrumentation or send
telemetry, and local logging is unchanged.

Provide configuration through environment variables or the backend `.env`:

| Variable | Purpose | Default |
| --- | --- | --- |
| `LOGFIRE_TOKEN` | Project write token; store as an App Platform `SECRET` scoped to the API at runtime | Unset (disabled) |
| `LOGFIRE_ENVIRONMENT` | `dev`, `staging` or `prod` | `dev` |
| `LOGFIRE_SERVICE_VERSION` | Release identifier, preferably the deployed commit SHA | `0.1.0` |
| `LOGFIRE_BASE_URL` | `https://logfire-us.pydantic.dev` or `https://logfire-eu.pydantic.dev`; must match the token's project region | US |
| `LOGFIRE_SAMPLE_RATE` | Share of ordinary traces that is exported, from 0 to 1 | `0.05` |
| `LOGFIRE_SLOW_TRACE_SECONDS` | A trace that takes longer is always exported | `1.0` |
| `LOGFIRE_MAX_RECORDS_PER_MINUTE` | Most records exported in one fixed 60-second window; the rest is dropped | `1000` |

The service name is `luml-backend`. Use separate project tokens per environment,
or filter a shared project by its environment metadata. Keep tokens out of source
control, frontend configuration and build arguments. The `PRE_DEPLOY` migration
job needs no Logfire configuration. The region is not read from the token:
records are sent to `LOGFIRE_BASE_URL`, and Logfire tokens are valid in one
region only.

When enabled, Logfire records FastAPI requests, SQLAlchemy operations, outgoing
`httpx` and `httpx2` requests and standard application logging. Only SQLAlchemy
is instrumented; asyncpg is left uninstrumented to avoid duplicate database
spans. Redis and SendGrid have no automatic instrumentation: the authentication
rate limit, email sending and password hashing are covered by spans written in
the code with `traced(...)`. Requests to `/health` and its subpaths are
excluded. Application `luml` logs are captured at INFO and above, including the
platform admin logger; other loggers at their own level, WARNING and above by
default. Uvicorn's loggers do not reach the root logger, so its access and
error lines are not exported.

Every record passes an allowlist before OTLP export. The filter is structural,
not pattern based, and Logfire's own pattern scrubbing is off:

| Record | Exported |
| --- | --- |
| Request | Method and route template as the name (`GET /v1/organizations/{organization_id}`), status code, FastAPI dependency and endpoint timings; an unrouted request is `HTTP` and its method (`HTTP GET`) |
| Database query | First keyword and first table of the statement as the name (`SELECT users`, `WITH lineage_nodes`), database system, and the SQL text with every string literal and number replaced by `?`, comments removed, at most 2000 characters; the keywords `true`, `false` and `null` stay, and so does what follows the first `*/` of a nested comment |
| Outgoing HTTP request | Method and host as the name (`GET accounts.google.com`), status code |
| `luml` log | Logger name, level, source location and the message template (`Relay %s: %s is inactive, %s`), never the arguments |
| Other log | Logger name, level, source location and the text `log from <logger name>` |
| Exception | Type, and the file, line and function of each frame, for chained and grouped exceptions too; no source lines and no message, except that a message which itself contains a traceback keeps the `File …` lines and type names of that traceback |
| Span written with `traced(...)` | Its fixed name |
| Background task | `BackgroundTask <function name>` |

Paths, query strings, headers, bodies, client addresses, SQL parameters, log
arguments, baggage, span status descriptions and all other attributes are
dropped; any other span is exported as `application operation`. The resource
carries only the service name, the service version and the environment.
Outgoing requests carry no trace headers. SQL identifiers are exported as
written, so SQL must not be built from user input. Log templates and span names
must be string literals, which `tests/unit/infra/test_log_templates.py` checks.
To export one more attribute, add it to `SanitizedSpanExporter.ATTRIBUTE_NAMES`
in `luml/infra/observability.py`.

A trace with an error-level record, a trace slower than
`LOGFIRE_SLOW_TRACE_SECONDS` and a trace with a WARNING log are always
exported, the rest at `LOGFIRE_SAMPLE_RATE`. A trace is checked when one of its
spans or logs starts or ends, so a slow trace is picked at the next such event
after the threshold, not at the threshold itself. Picked records leave once
they have ended, in batches a few seconds apart, so a running trace shows up in
Logfire with a delay. A background task runs after its request is decided, so
its records are always exported, on their own if the request was dropped. No
more than `LOGFIRE_MAX_RECORDS_PER_MINUTE` records leave the process in one
fixed 60-second window, so a burst across two windows can be twice that; the
excess is dropped record by record, also from an exported trace, without a log
line. With the default rate one request in twenty is exported, so set
`LOGFIRE_SAMPLE_RATE=1.0` to check an environment.

While Logfire is enabled, the root logger has the Logfire handler. Python then
no longer prints WARNING and above from loggers without a handler of their own
to stderr: those records reach Logfire only, in the form above. Uvicorn's
loggers and the platform admin logger keep writing to the process output. An
export that cannot be sent or is answered with an HTTP error, for example a
token that the region in `LOGFIRE_BASE_URL` rejects, is reported on stderr in
fixed lines such as `telemetry export problem, HTTP 401`. The HTTP status or
the error class is added when the exporter gives one; an export that is
retried (throttling, a gateway error, a lost connection) writes a line per
retry and one when it gives up, none with the status. No line holds the
response text or the token.

`LOGFIRE_TOKEN` loses whitespace around the value. A token with a space, a
control character or a non-ASCII character inside stops the application at
startup.

The SDK's default exporter, console output and metrics are disabled so they
cannot bypass this filter. Legacy `OTEL_*_EXPORTER` selectors are set to `none`
when enabling this integration, preventing old OTLP endpoint variables from
creating additional exporters.

Provider setup and export filtering live in `luml/infra/observability.py`; business
code continues using standard logging. A future provider change can be made at
this boundary without editing handlers or routes.

This is code preparation only. Deployment changes, Datadog forwarding and
credential cleanup, frontend hosting monitoring, production alerts and live
Logfire verification are deferred. Customer inference telemetry in satellites,
model servers and the SDK is unchanged. No App Platform specs are tracked here.

References: [Logfire API](https://pydantic.dev/docs/logfire/api/logfire/),
[OTLP connection settings](https://pydantic.dev/docs/logfire/guides/alternative-clients/).

## Authentication rate limits

Sign-in, sign-up, forgot-password, reset-password, and the platform-admin password
grant allow 20 requests per client IP and 5 requests per email per endpoint within
a one-minute window that starts at the first request. Reset-password uses the
email from a verified reset token; invalid tokens count against the IP limit.
Requests over either limit receive HTTP 429 with a `Retry-After` header in
seconds. Denied requests also count towards the limit.

Counters live in Redis (`REDIS_URL`) and are shared across API workers; keys are
HMAC digests of the endpoint and the scope, so Redis never stores addresses or
emails in clear text, and they expire with the window. When Redis is unreachable
the limiter logs the failure and lets the request through, so a Redis outage
degrades to the previous unthrottled behaviour instead of blocking sign-in.

`REDIS_URL` is mandatory: the backend refuses to start without it, so a
deployment can never silently run without authentication rate limits.

The IP limit needs the address of the client, not of the proxy in front of the
API. By default the application uses the request client address, so behind a
proxy either configure Uvicorn's trusted proxy addresses for your ingress or set
`CLIENT_IP_HEADER` to the header in which the ingress passes the client IP. The
header is read only when the setting is present; a missing or malformed value
falls back to the request client address. Forwarding headers such as
`X-Forwarded-For` are never used otherwise.

On DigitalOcean App Platform the container only sees the addresses of the
platform's ingress routers, which all users share, so every App Platform
environment sets `CLIENT_IP_HEADER=do-connecting-ip`. Set the variable only when
the API is reachable exclusively through that ingress: a client that can reach
the API directly can put any address in the header.
