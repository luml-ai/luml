# Proposals

## Problem

All platform traffic goes to one backend process. The web app calls it with a browser session. The SDK, Flow and the MLflow integration call it through the shared Python API client with a user API key. Satellites call it with a satellite key, and relays with a relay token. All of them share one pool of database connections. The hosting edge in front of the backend has no rate limiting we can configure, and it gives up on a request after 100 seconds.

The backend limits only sign-up, sign-in, password reset, email change and the platform admin token. It counts attempts in Redis per IP and per email, with values fixed in the code. When Redis is unavailable, requests pass.

The problems:

- Large organizations reach the platform from one office network, so all their users share one IP. Twenty sign-ins from one office within a minute lock the rest of the office out of sign-in.
- An organization can delete an invitation and create it again, or cancel an ownership transfer and request it again, as often as it likes. Each time an email goes out from our domain to any address, which costs sender reputation and email quota.
- Changing the password has no limit. With a stolen session the current password can be guessed at full speed, and every attempt costs a password hash.
- Nothing limits a single user, satellite or relay. A script in a loop can hold every database connection while all other users wait.
- A request with an unknown API key, satellite key or relay token costs a database lookup every time.
- A slow query keeps its database connection after the edge has given up on the request, and request bodies have no size limit.
- When a limit refuses a request, the SDK and Flow fail with a generic error, and the web app shows the raw error text.

## Solution at a glance

The sign-in limiter becomes a general one that any route can use. Every limit has a value, a window and a mode, all set from configuration. In log-only mode a request over the limit passes and the would-be refusal is logged.

The work includes:

- Limits per IP only on routes without a signed-in user, sized for a whole office behind one address.
- Enforced limits on invitations, ownership transfer requests and password changes.
- Limits per user, per satellite and per relay on all other traffic, shipped in log-only mode and switched on by configuration once real rates are known.
- Remembering unknown keys and tokens for a short time, so repeating one costs no database lookup.
- Rate limit headers on responses.
- Retries in the shared Python API client. The satellite agent and the relay wait as long as the backend asks. The web app shows how long to wait.
- A database statement timeout, configurable pool settings and a request body size limit.
- A docs page about the limits, the headers and the retries.

The limits live in the backend because only the backend knows who sends a request. A limit at the edge can count only IPs, and an IP is a poor key when a whole company sends traffic from one address. The edge of our hosting also offers no configurable rate limiting.

The traffic limits start in log-only mode because nobody knows the real request rates of users, satellites and relays. A wrong value enforced on the first day would break satellites and SDK scripts that are already deployed.

Later, the values of the traffic and invitation limits may come from an organization's billing plan. Nothing of that is built now.

# Design

## Limits and modes

- The existing limiter is extended. No rate limiting library is added, so the same requests are never counted twice.
- Each limit has a value, a window and a mode, `enforced` or `log-only`, all read from settings. Changing them needs only a configuration change and a restart.

## Shared networks

- A request with a browser session, an API key, a satellite key or a relay token is never counted or refused per IP. It is counted per user, satellite or relay.
- A limit per IP exists only on routes without a signed-in user: sign-up, sign-in, password reset, email change confirmation and the platform admin token.
- On sign-in only failed attempts count towards the IP limit: a wrong password or an unknown email. Once an IP is over the limit, every sign-in from it is refused until the window resets, also a correct one, otherwise the limit would not stop password guessing.
- Sign-in with Google or Microsoft stays unlimited.

## Limits at release

| Limit | Counted per | Value | Mode at release |
| --- | --- | --- | --- |
| Sign-up, password reset, email change confirmation, platform admin token | IP | 60 per minute | enforced |
| Failed sign-ins | IP | 60 per minute | enforced |
| Sign-up, sign-in, password reset, email change, platform admin token | email | 5 per minute | enforced, as today |
| Create an organization invitation | organization | 20 per hour, or the organization's member limit if higher | enforced |
| Create an organization invitation | invitee address, across all organizations | 3 per hour | enforced |
| Request an ownership transfer | organization | 20 per hour | enforced |
| Request an ownership transfer | recipient | 3 per hour | enforced |
| Change password | user | 5 per minute | enforced |
| Requests with a browser session | user | 600 per minute | log-only |
| Requests with a user API key | user | 600 per minute | log-only |
| Satellite access checks | satellite | 600 per minute | log-only |
| Other satellite requests | satellite | 120 per minute | log-only |
| Relay requests | relay | 300 per minute | log-only |

## Invitations, transfers and password changes

- An invitation or a transfer request counts only after it has passed the permission and validation checks, at the point where the email would be sent. Otherwise anyone could use up another organization's or another address's quota.
- A request over the limit creates nothing and sends no email.
- Every password change attempt counts, whether the current password was right or wrong.

## Traffic limits

- A user's browser session and API key have separate counters, so a script that runs into its limit does not block the same user in the web app.
- Satellite access checks are the requests in which a satellite asks whether a user's API key may call a deployment or read monitoring data. They follow inference traffic, so they have their own limit, apart from the satellite's polling.

## Unknown keys and session tokens

- An API key, a satellite key or a relay token the platform did not find is remembered as unknown for 60 seconds and answered with 401 without a database lookup.
- Unknown keys are not counted per IP. One misconfigured script would otherwise lock out every SDK and satellite on an office network.
- A session token's signature and expiry are checked before anything is read from the database.

## Log-only mode

- A request over a log-only limit passes and gets no rate limit headers.
- The would-be refusal is logged as a warning when the count first goes over the limit and again each time it doubles in the same window: with a limit of 600, at requests 601, 1201 and 2401.
- The warning carries the limit name, the count and the id of the user, satellite or relay, and these three must be readable in Logfire. The Logfire export drops log arguments today, so they are added to what it lets through.
- IPs and email addresses are never logged.

## Refused requests and headers

- The sign-in routes keep their current 429 text. Other limits answer `Too many requests`.
- Every response of a route under an enforced limit carries these headers for the limit closest to running out. A 429 also carries `Retry-After` in seconds, as today. All four are exposed to the web app's origin.

| Header | Meaning |
| --- | --- |
| `X-RateLimit-Limit` | The value of the limit |
| `X-RateLimit-Remaining` | Requests left in the current window |
| `X-RateLimit-Reset` | Seconds until the window resets |

## Redis failures

Today the limiter waits for Redis without a time limit and logs an error for every failed request. Once every request is counted, a Redis outage would slow down the whole API and flood the logs.

- The limiter waits for Redis at most 200 ms by default. A later answer counts as a failure.
- After a failure the limiter lets all requests through without calling Redis for 5 seconds, and logs the failure once per such pause.

## Retries in the Python API client

The `luml-api` client retries on its own, sync and async. It takes `max_retries`, 2 by default, and 0 turns retries off. It retries only when the backend did not process the request:

- A 429, for every method, waiting `Retry-After` when it is 60 seconds or less. A longer wait raises at once.
- A 502, a 503 or a failed connection, for GET only. A write may already have been applied.
- Without `Retry-After` the wait grows exponentially from 0.5 to 8 seconds, with jitter.

A 500, a 504 and a client timeout are not retried. Unlike the SDKs of OpenAI or Anthropic, writes are never retried on server errors, because our API would create duplicates.

When retries run out, a 429 raises `RateLimitError`, a subclass of the existing status error, so code that catches the status error keeps working.

## Satellite agent and relay

- After a 429 the satellite agent waits at least `Retry-After` before its next request to the platform, or its own retry delay when that is longer. Deployments keep serving.
- After a 429 luml-relay sends nothing to the platform until `Retry-After` has passed, and answers token and grant checks from its cached verdicts, as it does when the platform is unavailable.

## Web app

For any 429 the web app shows `Too many requests. Try again in 40 seconds.`, in minutes when the wait is a minute or longer, and `Too many requests. Try again later.` when `Retry-After` is missing. The sign-in page shows the same message. The web app does not retry on its own.

## Database and request bodies

- Queries are cancelled after 30 seconds by default. The request answers 504 with `The request took too long`. The timeout is set on the backend's own connections, not on the database or its role, so migrations are not affected.
- Pool size, overflow and the wait for a free connection come from settings, with today's driver defaults as defaults.
- A request that finds no free connection in time answers 503, so the API client retries it when it is a GET.
- A request body over 10 MB by default is refused with 413 before the route runs.

## Documentation

A hand-written page in the Guides tab of the docs lists the enforced limits, explains the 429 response and the headers, says that any route can answer 429 and that clients must honour `Retry-After`, and describes the retries of `luml-api` with `max_retries`. Log-only limits are not listed until they are enforced. `luml-api` and luml-relay get changelog entries.

# Scenarios

- 100 users sign in from one IP within a minute, each with the right password: every sign-in succeeds.
- One IP sends 60 sign-ins with wrong passwords for 60 different emails, then one with the right password: the last one gets 429.
- Two organizations each invite `ann@example.com` twice within an hour: the first three invitations are sent, the fourth gets 429, and no fourth invitation or email exists.
- A non-member tries five times to invite `ann@example.com` into an organization and gets 403: the organization's owner can still invite that address.
- An organization with a member limit of 200 invites 150 different addresses within an hour: every invitation is sent.
- A user sends 6 password changes within a minute: the sixth gets 429, also when its current password is right.
- With the API key limit log-only at 600, a script sends 1300 requests in a minute: all succeed without rate limit headers, and warnings are logged at requests 601 and 1201.
- A user whose API key is over an enforced limit opens the web app: its requests succeed.
- A script on an office network sends 1000 requests with different unknown API keys in a minute: a colleague with a valid key and a satellite on the same IP are served.
- A revoked API key is sent 100 times within a minute: each gets 401, and the key is looked up once.
- A satellite agent with default settings and no deployments polls for a minute: no warning is logged for it.
- `luml-api` gets 429 with `Retry-After: 1800`: it raises `RateLimitError` at once, catchable as the existing status error.
- `luml-api` gets a 503 once: a GET is retried and succeeds, a POST raises at once.
- The web app gets 429 with `Retry-After: 2400` on creating an invitation: it shows `Too many requests. Try again in 40 minutes.`
- A migration runs a statement longer than the statement timeout: it completes.

# Tasks

- [ ] feat: make the rate limiter configurable with enforced and log-only modes
  The sign-in and platform admin token routes run on configurable limits with the shared-network IP rules, the headers, log-only warnings visible in Logfire, and the Redis timeout and pause.
- [ ] feat: limit invitations, ownership transfers and password changes
  The three enforced limits from the release table refuse over-limit requests without creating anything or sending email.
- [ ] feat: count requests per user, satellite and relay, and remember unknown keys
  Every authenticated request counts towards its sender's log-only limit, unknown keys are answered without a lookup, and session tokens are validated before any database read.
- [ ] feat: retry rate-limited requests in luml-api and document rate limits
  The client retries and raises RateLimitError, and the docs have the rate limits page.
- [ ] feat: wait for Retry-After in the satellite agent and luml-relay
- [ ] feat: show the wait time for rate-limited requests in the web app
- [ ] feat: add a database statement timeout, pool settings and a request body limit
