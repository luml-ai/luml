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
telemetry. Existing local logging continues to work.

Provide configuration through environment variables or the backend `.env`:

| Variable | Purpose | Default |
| --- | --- | --- |
| `LOGFIRE_TOKEN` | Project write token; store as an App Platform `SECRET` scoped to the API at runtime | Unset (disabled) |
| `LOGFIRE_ENVIRONMENT` | `dev`, `staging` or `prod` | `dev` |
| `LOGFIRE_SERVICE_VERSION` | Release identifier, preferably the deployed commit SHA | `0.1.0` |
| `LOGFIRE_BASE_URL` | `https://logfire-us.pydantic.dev` or `https://logfire-eu.pydantic.dev`; must match the token's project region | US |

The service name is `luml-backend`. Use separate project tokens per environment,
or filter a shared project by its environment metadata. Keep tokens out of source
control, frontend configuration and build arguments. The `PRE_DEPLOY` migration
job needs no Logfire configuration.

When enabled, Logfire records FastAPI requests, SQLAlchemy operations, outgoing
HTTPX requests and standard application logging. Only SQLAlchemy is instrumented;
asyncpg is left uninstrumented to avoid duplicate database spans. Requests to
`/health` and its subpaths are excluded. Application `luml` logs are captured at
INFO and above, including the platform admin logger.

Before OTLP export, an allowlist retains timings, trace context, HTTP methods,
route templates, status codes, database system, exception types, log levels and
source locations. It removes SQL text and parameters, URL paths and queries,
headers and bodies, log arguments, baggage and unknown attributes. Log messages,
exception messages and stacktraces are exported after scrubbing: Logfire's
default patterns (password, secret, auth, api key, session, cookie, jwt and
others) are extended with `token`, `dsn`, `bearer`, email addresses and URL
credentials. A matching message or stacktrace line is replaced by `[Scrubbed]`
as a whole; stacktrace location lines (`File "…", line N, in …`) are always
kept. Pattern scrubbing cannot recognise a secret whose value and surrounding
text look harmless, so review logs for leaks after enabling the integration and
extend `SCRUBBING_PATTERNS` in `luml/infra/observability.py` when needed. The
SDK's default exporter, console output and metrics are disabled so they cannot
bypass this filter. Legacy
`OTEL_*_EXPORTER` selectors are set to `none` when enabling this integration,
preventing old OTLP endpoint variables from creating additional exporters.

Provider setup and export filtering live in `luml/infra/observability.py`; business
code continues using standard logging. A future provider change can be made at
this boundary without editing handlers or routes.

This is code preparation only. Deployment changes, Datadog forwarding and
credential cleanup, frontend hosting monitoring, production alerts and live
Logfire verification are deferred. Customer inference telemetry in satellites,
model servers and the SDK is unchanged. No App Platform specs are tracked here.

References: [Logfire API](https://pydantic.dev/docs/logfire/api/logfire/),
[OTLP connection settings](https://pydantic.dev/docs/logfire/guides/alternative-clients/).

## Terms of Service acceptance

Off by default. Set `TERMS_VERSION`, `TERMS_URL` and `PRIVACY_POLICY_URL`
together to turn it on; setting only some of them stops the application at
startup.

- The sign-up page shows an unticked "I accept the Terms of Service" checkbox
  and a link to the Privacy Policy. The sign-in page links to both documents.
- An account is created only with the accepted current version.
  `POST /v1/auth/signup` without `terms_version` answers 400, with another
  version 409, and creates nothing.
- Google and Microsoft sign-in of a person without an account creates nothing
  either. The callback answers with a `signup_token`, valid for 15 minutes, and
  the web app shows the same checkbox. `POST /v1/auth/google/callback/signup`
  or `POST /v1/auth/microsoft/callback/signup` with the token and the accepted
  version then creates the account and its organization and signs the person
  in. Existing accounts sign in as before.
- An account created this way gets a row in `terms_acceptances`: the user, the
  version, the time and the method `signup`.
- A signed-in user without a row for the current `TERMS_VERSION` is asked to
  accept before using the web app. Accepting adds a row with the method
  `prompt`. This covers accounts created before the feature was turned on and
  every later version. API keys keep working in the meantime.
- The invitations list says that work in an organization is covered by that
  organization's agreement, with a link to the Terms.

`TERMS_VERSION` is a label of your choice, at most 64 characters, for example
the "Last updated" date of the published Terms. Change it on the day a new version takes effect and
users must accept it: every user is then asked at the next visit, and the rows
for earlier versions are kept.

Rows are kept for the lifetime of the account and for 90 days after the account
is deleted. Deleting an account stamps its rows with the time of deletion; rows
stamped more than 90 days ago are removed the next time an acceptance is
recorded or an account is deleted. After the deletion a row still holds the
user id, but no email or name.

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
