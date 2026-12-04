# Proposals

All platform traffic goes to one backend process. The web app calls it with a browser session; the SDK, the API client, Flow and luml-mlflow call it through `luml-api` with a user API key; satellites call it with a satellite key, and relays with a relay token. The process shares one pool of database connections. App Platform in front of it has no rate limiting we can configure, and it answers 524 to the client when a request takes over 100 s.

Today the backend limits only sign-up, sign-in, forgotten and reset password, email change and the platform admin token. It counts attempts in Redis per IP and per email in a fixed window, with values written in the code. Over a limit the route answers 429 with `Retry-After`; when Redis is unavailable, requests pass.

The problems:

- Creating an organization invitation or requesting an ownership transfer sends an email, with no limit. Deleting and re-creating the invitation, or cancelling and requesting the transfer again, sends another one. Anyone with an organization can send mail from our domain to any address, which costs sender reputation and SendGrid quota.
- Changing the password has no limit. With a stolen session the current password can be guessed at full speed, and every attempt costs a password hash.
- Nothing limits a single user, satellite or relay. A script or a notebook in a loop can hold every database connection, and all other users wait.
- A request with an invalid API key or token still costs a database lookup, with no limit.
- A slow query keeps its database connection after App Platform has already given up on the request, and request bodies have no size limit.
- When a limit refuses a request, the SDK and Flow fail with a generic error, and the web app shows raw error text.

The solution turns the sign-in limiter into a general one that any route can use, with every limit and window set from configuration. A limit can run in log-only mode: a request over it passes, and the would-be refusal is logged. It includes:

- Enforced limits on invitations, ownership transfer requests and password change.
- Limits per user, per satellite and per relay on the rest of the traffic, and per IP on requests with invalid credentials. They ship in log-only mode; after a week of data in Logfire the values are set and the limits are switched on by configuration.
- Responses report the limit, the remaining requests and the time to reset in headers.
- `luml-api` retries rate-limited and failed requests on its own, the satellite agent and luml-relay wait for `Retry-After`, and the web app shows a clear message.
- A docs page that describes the limits, the headers and the retries.
- A database statement timeout, explicit connection pool settings and a request body size limit.

# Design

The general limiter grows out of the sign-in one and keeps its behaviour: Redis counters in a fixed window, keys hashed with the auth secret, the client IP taken from `CLIENT_IP_HEADER`, and requests let through when Redis is unavailable. No new dependency is added for it.

Each limit has a value, a window and a mode, all from settings. The mode is enforced or log-only, and switching it needs only a configuration change. The values in the code today become the defaults of the sign-in limits, so they behave as before.

| Traffic | Counted per | Limit | Mode at release |
| --- | --- | --- | --- |
| Create an organization invitation | organization | 20 per hour | enforced |
| Create an organization invitation | invitee email address | 3 per hour | enforced |
| Request an ownership transfer | organization | 20 per hour | enforced |
| Request an ownership transfer | recipient | 3 per hour | enforced |
| Change password | user | 5 per minute | enforced |
| Change password | IP | 20 per minute | enforced |
| Requests with a browser session | user | 600 per minute | log-only |
| Requests with a user API key | user | 600 per minute | log-only |
| Requests with a satellite key | satellite | 120 per minute | log-only |
| Requests with a relay token | relay | 300 per minute | log-only |
| Requests whose API key, satellite key, relay token or session token is not valid | IP | 30 per minute | log-only |

- The invitee address is counted across all organizations, so several organizations cannot together send more than 3 invitations an hour to one address.
- A user's browser session and API key have separate counters. A script that runs into its limit does not block the same user in the web app.
- A refused invitation or ownership transfer creates nothing and sends no email.
- Other emails (orbit notifications, being added to an orbit, the result of a transfer) get no limit of their own: they go only to members of the organization.

A request over a log-only limit passes. The first would-be refusal for a key in a window is logged as a warning with the limit's name and, for user, satellite and relay limits, the id. Later ones in the same window are not logged, so a busy key does not use up the Logfire record budget.

Every response of a route under an enforced limit carries `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset` (seconds until the window resets) for the limit closest to running out, and a 429 also carries `Retry-After`. Log-only limits add no headers. The web app can read these headers across origins.

`luml-api` retries on its own. The client takes `max_retries`, 2 by default; 0 turns retries off. The SDK, Flow and luml-mlflow get this through `luml-api`.

- A 429 is retried for every method, because the backend did not process the request. The client waits `Retry-After` when it is 60 s or less and fails at once when it is longer, such as an hourly email limit.
- Server errors and connection errors are retried only for GET requests, because a write may already have been applied.
- Without `Retry-After`, the wait grows exponentially from 0.5 s up to 8 s, with jitter.
- When the retries run out, a 429 raises `RateLimitError`, a subclass of the existing status error, so code that catches the status error keeps working.

The satellite agent and luml-relay wait for `Retry-After` after a 429 instead of their usual retry interval. While luml-relay waits, it uses its cached token and grant verdicts the same way it does when the platform is unavailable. The web app shows a message that asks the user to wait and try again instead of the raw error text.

The statement timeout is 30 s by default and is set per backend connection, not on the database or its role, so migrations are not affected. Pool size, overflow and the wait for a free connection come from settings, with today's values as defaults. Request bodies over 10 MB by default are refused with 413; file transfers go to buckets through presigned URLs and are not affected.

# Scenarios

- Two organizations each invite `ann@example.com` twice within an hour. The first three invitations are sent; the fourth is refused with 429 and no email goes out.
- An organization deletes an invitation and creates it again four times within an hour. The fourth new invitation is refused.
- `luml-api` gets a 429 with `Retry-After: 5`, waits, retries and returns the result. With `Retry-After: 1800` it raises `RateLimitError` without waiting.
- `luml-api` gets a 502 on a POST and raises it without retrying; on a GET it retries.

# Tasks

- [ ] Add configurable rate limits with a log-only mode to the backend
  The sign-in limits read their values from settings and behave as before; invitations, ownership transfers and password change are limited and enforced, and limited responses carry the rate limit headers.
- [ ] Limit requests per user, satellite, relay and invalid credentials in log-only mode
  Every authenticated request counts towards its limit, and would-be refusals appear in the logs.
- [ ] Handle rate limits in luml-api, the satellite agent, luml-relay and the web app
  Each client behaves as described in Design; the affected packages have changelog entries, and the docs have a rate limits page.
- [ ] Add a database statement timeout, pool settings and a request body limit
  New settings are listed in the backend README.
