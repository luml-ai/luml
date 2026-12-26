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
headers and bodies, log arguments, baggage and unknown attributes, but keeps the
`rate_limit.name`, `rate_limit.count` and `rate_limit.caller_id` attributes of
log-only rate limit warnings. Log messages,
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

## Rate limits

Each limit has a value, a window in seconds and a mode, `enforced` or `log-only`,
read from the `RATE_LIMITS` setting. Every route has its own counters, except
failed password checks, which count together on every route that checks a
password:

| Limit | Counted per | Default |
| --- | --- | --- |
| `signup_per_ip` | IP | 20 per hour |
| `signup_per_email` | email | 5 per hour |
| `signin_failures_per_ip` | IP, failed sign-ins only | 60 per minute |
| `signin_per_email` | email | 5 per minute |
| `password_failures_per_email` | email, failed password checks only | 20 per hour |
| `google_signin_failures_per_ip` | IP, failed Google sign-ins only | 60 per minute |
| `microsoft_signin_failures_per_ip` | IP, failed Microsoft sign-ins only | 60 per minute |
| `password_reset_request_per_ip` | IP | 20 per hour |
| `password_reset_request_per_email` | email | 5 per hour |
| `password_reset_per_ip` | IP | 60 per minute |
| `password_reset_per_email` | account of a verified reset token | 5 per minute |
| `email_change_request_per_user` | user | 5 per hour |
| `email_change_confirmation_per_ip` | IP | 60 per minute |
| `platform_admin_token_per_ip` | IP, password grant | 60 per minute |
| `platform_admin_token_per_email` | email, password grant | 5 per minute |
| `platform_admin_google_signin_failures_per_ip` | IP, failed platform admin Google sign-ins only | 60 per minute |
| `password_change_per_user` | user | 5 per minute |
| `invitation_per_organization` | organization | 20 per hour, or the organization's member limit if higher |
| `invitation_per_invitee` | invitee address, across all organizations | 3 per hour |
| `ownership_transfer_request_per_organization` | organization | 20 per hour |
| `ownership_transfer_request_per_recipient` | recipient, across all organizations | 3 per hour |

All limits are enforced by default. Set one field of a limit with a nested
variable, for example `RATE_LIMITS__SIGNUP_PER_IP__VALUE=50` or
`RATE_LIMITS__SIGNIN_FAILURES_PER_IP__MODE=log-only`; `VALUE`,
`WINDOW_SECONDS` and `MODE` can be set, and the fields not named keep their
defaults. A change takes effect after a restart.

A request over an enforced limit receives HTTP 429 with a `Retry-After` header in
seconds and `Too many authentication attempts` on sign-up, sign-in, password
reset, email change and the platform admin token, `Too many requests` on the
other routes. Refused requests count too. A window starts at the first request.
On sign-in only failed attempts count towards the IP limit, also when they arrive
at the same time, but once an IP is over it, every sign-in from it is refused
until the window resets. An IPv6 client is counted as its /64 network. The
Google and Microsoft sign-in callbacks, the platform admin's included, work the
same way: only failed callbacks count, and a callback from an IP over the limit
is refused before the provider is called.

Every failed check of an account's password counts towards
`password_failures_per_email`, wherever the password is checked: sign-in, the
platform admin token, a password change and an email change. On sign-in and the
platform admin token every failed attempt counts, whatever the reason; on a
password change and an email change only a wrong current password counts. Once
an email is over the limit, every password check for it is refused until the
window resets, also a correct one. Sign-in with Google or Microsoft, existing
sessions and API keys keep working, and a password reset through the emailed
link clears the count.

Every password change counts towards `password_change_per_user`, whether the
current password is right or not. An invitation or an ownership transfer request
counts only once it has passed the permission and validation checks, right
before it is stored, so a request refused for any other reason uses up no one's
quota, and a request over a limit creates nothing and sends no email.

A request over a log-only limit passes. The warning `Log-only rate limit
exceeded` is logged when the count first goes over the value and each time it
doubles in the same window (requests 601, 1201 and 2401 for a value of 600). It
carries `rate_limit.name`, `rate_limit.count` and, for a limit counted per user
or organization, `rate_limit.caller_id`; IPs, emails and recipients are never
logged.

A response from a route with an enforced limit counted per user or organization
carries `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset`
(seconds) for the limit closest to running out. Limits counted per IP, email,
invitee address or recipient never appear in these headers. CORS exposes them
and `Retry-After` to the allowed origins.

Counters live in Redis (`REDIS_URL`) and are shared across API workers; keys are
HMAC digests of the limit name and the scope, so Redis never stores addresses,
emails or user and organization ids in clear text, and they expire with the
window. The limiter
waits for Redis at most `RATE_LIMIT_REDIS_TIMEOUT_SECONDS` (0.2 by default),
counting only time in which the event loop keeps up: it checks four times within
the wait, and a check that comes more than 10 ms late does not count, so time
the process spends on other work is never taken for a slow Redis.
After an error or a late answer it lets every request through for 5 seconds
without calling Redis and logs the error `Rate limiter is unavailable` once per
such pause. No limit holds during the pause, sign-in included.

`REDIS_URL` is mandatory: the backend refuses to start without it, so a
deployment can never silently run without rate limits.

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
