# Proposals

## Problem

All platform traffic goes to one backend process. The web app calls it with a browser session. The SDK, Flow and luml-mlflow call it through `luml-api` with a user API key. Satellites call it with a satellite key, and relays with a relay token. All of them share one pool of database connections. App Platform in front of the backend has no rate limiting we can configure, and it gives up on a request after 100 seconds.

The backend limits only sign-up, sign-in, password reset, email change and the platform admin token. It counts attempts in Redis per IP and per email, 20 and 5 a minute, with the values written in the code. Over a limit the route answers 429 with `Retry-After`. When Redis is unavailable, requests pass.

Large organizations reach the platform from one office network or VPN, so all their users share one public IP. Every sign-in attempt counts towards the IP limit, successful or not. Twenty people of one office signing in within a minute lock everyone else in that office out of sign-in until the minute is over.

Everything else is unlimited:

- Creating an organization invitation or requesting an ownership transfer sends an email. Deleting the invitation and creating it again, or cancelling the transfer and requesting it again, sends another one. Anyone with an organization can send mail from our domain to any address, which costs sender reputation and SendGrid quota.
- Changing the password has no limit. With a stolen session the current password can be guessed at full speed, and every attempt costs a password hash.
- Nothing limits a single user, satellite or relay. A script or a notebook in a loop can hold every database connection, and all other users wait.
- A request with an unknown API key, satellite key or relay token costs a database lookup every time.
- A slow query keeps its database connection after App Platform has given up on the request. Request bodies have no size limit.
- When a limit refuses a request, the SDK and Flow fail with a generic error, and the web app shows the raw error text.

## Solution at a glance

The sign-in limiter becomes a general one that any route can use. Every limit has a value, a window and a mode, all set from configuration. In log-only mode a request over the limit passes and the would-be refusal is logged.

The work includes:

- Limits per IP only on routes that have no signed-in user, with values sized for a whole office behind one address. On sign-in only failed attempts count per IP.
- Enforced limits on invitations, ownership transfer requests and password changes.
- Limits per user, per satellite and per relay on all other traffic. They ship in log-only mode. After a week of data the values are set and the limits are switched on by configuration.
- An unknown API key, satellite key or relay token is remembered for a short time, so repeating it costs no database lookup.
- Rate limit headers on responses, so a client can see the limit, what is left and when it resets.
- Retries in `luml-api`, the way the SDKs of other API platforms do it. The satellite agent and luml-relay wait for `Retry-After`. The web app shows a message with the wait time.
- A database statement timeout, explicit connection pool settings and a request body size limit.
- A docs page about the limits, the headers and the retries.

## Why this approach

The limits live in the backend because only the backend knows who sends a request. A limit at the edge can count only IPs, and our problems are per organization, per user and per key. An IP is also a poor key for our customers: a large organization sends all its traffic from one address, and a limit per IP would throttle the whole company for what one script does. App Platform also gives no place for such a limit: its own edge is not configurable, a CDN of our own in front of it is not supported with a custom domain, and the default App Platform address would bypass it.

The existing limiter is extended instead of adding a rate limiting library. It already hashes its keys, reads the client IP behind the ingress and lets requests through when Redis is down. A second mechanism beside it would count the same requests twice.

The traffic limits start in log-only mode because nobody knows the real request rates of users, satellites and relays. A wrong value enforced on the first day would break satellites and SDK scripts that are already deployed and cannot retry.

## Out of scope

- Protection at the edge, including App Platform's Enhanced threat protection.
- Limits that depend on a plan or a subscription.
- Limits on other emails. Orbit notifications and the result of an ownership transfer go only to members of the organization.
- Limits per IP on requests without credentials, other than the sign-in limits that exist today.
- Limits per IP on requests with credentials. They would count all users of an office together.
- Lists of trusted IPs that skip the limits.
- Pagination of the satellite task list.

## Ideas for later

These are ideas only. Nothing in this section is built in this work.

- Tie the limits to billing plans. A plan would set the values of the traffic limits and of the invitation limit for an organization, the way the member and satellite limits are set per organization today. A higher plan would get higher values.

# Design

## Limits and modes

A limit counts requests per key in a fixed window, the way the sign-in limits do today. The key is what the limit is counted per: an IP, an email address, a user, an organization, a satellite or a relay. A request can fall under several limits, and it is refused when any enforced one is exceeded.

Each limit has three settings: the value, the window and the mode. The mode is `enforced` or `log-only`. Changing any of them needs only a configuration change and a restart.

The sign-in limits keep their keys. Their email limit keeps today's value as its default. Their IP limit changes as described in Shared networks.

*Note: a fixed window lets a client send up to twice the value around the moment the window resets. This is accepted.*

## Shared networks

Many users of one organization share one public IP. The limits follow three rules so that one office is not throttled as a whole:

- A request with a browser session, an API key, a satellite key or a relay token is never counted or refused per IP. It is counted per user, satellite or relay.
- A limit per IP exists only on routes without a signed-in user: sign-up, sign-in, password reset, email change confirmation and the platform admin token. Its default is 60 a minute, enough for an office where many people sign in at the start of the day.
- On sign-in only failed attempts count towards the IP limit: a wrong password or an unknown email. Successful sign-ins do not use it up. When an IP is over the limit, every sign-in from it is refused until the window resets, successful or not, otherwise the limit would not stop password guessing.

Sign-in with Google or Microsoft has no limit, as today.

## Limits at release

| Limit | Counted per | Value | Mode at release |
| --- | --- | --- | --- |
| Sign-up, password reset, email change confirmation, platform admin token | IP | 60 per minute | enforced |
| Failed sign-ins | IP | 60 per minute | enforced |
| Sign-up, sign-in, password reset, email change, platform admin token | email | 5 per minute | enforced, as today |
| Create an organization invitation | organization | 20 per hour, or the organization's member limit if it is higher | enforced |
| Create an organization invitation | invitee address | 3 per hour | enforced |
| Request an ownership transfer | organization | 20 per hour | enforced |
| Request an ownership transfer | recipient | 3 per hour | enforced |
| Change password | user | 5 per minute | enforced |
| Requests with a browser session | user | 600 per minute | log-only |
| Requests with a user API key | user | 600 per minute | log-only |
| Satellite access checks | satellite | 600 per minute | log-only |
| Other satellite requests | satellite | 120 per minute | log-only |
| Relay requests | relay | 300 per minute | log-only |

## Limits on invitations, transfers and password changes

An invitation or a transfer request counts towards its limits only after it has passed the permission and validation checks, at the point where the email would be sent. If refused requests counted, anyone could use up the quota of another organization or another address.

- The invitee address is counted across all organizations. Several organizations together cannot send more than 3 invitations an hour to one address.
- The organization limit follows the organization's member limit when that is higher than 20, so a large organization can invite its whole team in one go. A new organization keeps 20 an hour.
- A request over the limit creates nothing and sends no email.

Every password change attempt counts per user, whether the current password was right or wrong. Password changes are not counted per IP: the user is signed in, and colleagues on the same network must not share the limit.

## Limits on all traffic

Every request that authenticates counts towards the limit of its sender. A user's browser session and API key have separate counters, so a script that runs into its limit does not block the same user in the web app.

Satellite requests are split into two limits. Access checks are the requests in which a satellite asks whether a user's API key may call a deployment or read monitoring data. Their number follows the inference traffic, so they get their own, higher limit. Everything else a satellite sends follows its polling interval.

When one of these limits is enforced, a request over it is refused before the route runs.

- While a satellite is over a limit, its access checks fail the way they do when the platform is unreachable, and inference with keys that are not cached is refused. This is why the satellite limits must be set from real data before they are enforced.
- Requests without credentials are not counted by these limits.

## Unknown keys

An API key, a satellite key or a relay token that the platform did not find is remembered as unknown for 60 seconds. A request that presents it again in that time gets 401 without a database lookup. A script in a loop with a revoked key costs one lookup a minute. Keys and tokens are random, so a valid one is never remembered as unknown, and other users on the same network are not affected.

Unknown keys are not counted per IP. In a large organization one misconfigured script would otherwise lock out every SDK and satellite on the office network.

A session token is checked for its signature and expiry before anything is read from the database, so a forged or expired one costs no lookup. An expired session token is routine: the web app gets a 401 and refreshes it.

## Log-only mode

A request over a log-only limit passes and gets no rate limit headers.

The would-be refusal is logged as a warning when the count first goes over the limit, and again each time the count doubles in the same window. With a limit of 600 that is at requests 601, 1201 and 2401. A busy key writes a few lines a minute instead of one per request, and the lines still show how far over the limit it went.

The warning carries the name of the limit, the count and the id of the user, satellite or relay. These must be readable in Logfire. The Logfire export drops the arguments of log lines today, so these three are added to what it lets through. IPs and email addresses are never logged.

## Refused requests and headers

A refused request gets 429 with the same body shape as other API errors. The sign-in routes keep their current text. Other limits answer `Too many requests`.

Every response of a route under an enforced limit carries three headers for the limit that is closest to running out:

| Header | Meaning |
| --- | --- |
| `X-RateLimit-Limit` | The value of the limit |
| `X-RateLimit-Remaining` | Requests left in the current window |
| `X-RateLimit-Reset` | Seconds until the window resets |

A 429 also carries `Retry-After` in seconds, as today. The web app runs on another origin, so these four headers are exposed to it.

## When Redis is slow or down

Today the limiter lets requests through when Redis fails, but it waits for Redis without a time limit, and it logs an error for every request. That was acceptable for the sign-in routes. Once every request is counted, a Redis outage would slow down the whole API and fill the logs.

- The limiter waits for Redis at most 200 ms by default. A later answer counts as a failure.
- After a failure the limiter lets all requests through without calling Redis for 5 seconds.
- The failure is logged once per such pause.

## Retries in luml-api

`luml-api` has no retries today: every failed request raises at once, and a 429 raises the generic status error. The client now retries on its own. It takes `max_retries`, 2 by default, and 0 turns retries off. The SDK, Flow and luml-mlflow get this through `luml-api`.

The client retries only when the backend did not process the request:

- A 429, for every method. The client waits `Retry-After` when it is 60 seconds or less. When it is longer, such as an hourly invitation limit, it raises at once.
- A 502, a 503 or a failed connection, for GET requests only. These are what a client sees while the backend restarts. A write is not retried because it may already have been applied.
- Without `Retry-After` the wait grows exponentially from 0.5 to 8 seconds, with jitter.

A 500, a 504 and a client timeout are not retried: the backend was working on the request, and a retry would repeat the work.

When the retries run out, a 429 raises `RateLimitError`. It is a subclass of the existing status error, so code that catches the status error keeps working.

*Note: the SDKs of OpenAI and Anthropic also retry writes on server errors. Their APIs make that safe; ours would create duplicates.*

## Satellite agent and luml-relay

The satellite agent retries failed platform requests with its own growing delay, and luml-relay retries its report at the next interval. Neither reads `Retry-After` today.

After a 429 the satellite agent waits at least `Retry-After` before its next request to the platform. Its own delay still applies when it is longer. Deployments keep serving in the meantime, as in any platform outage.

After a 429 luml-relay sends no request to the platform until `Retry-After` has passed. Token and grant checks in that time are answered from its cached verdicts, the way it works when the platform is unavailable.

## Web app

The web app shows the `detail` of a failed request as-is. For any 429 it now shows one message built from `Retry-After`: `Too many requests. Try again in 40 seconds.`, or in minutes when the wait is a minute or longer. Without a readable `Retry-After` the message ends with `Try again later.` The sign-in page shows the same message. The web app does not retry on its own.

## Database and request bodies

The backend opens its database connections with the driver defaults: 5 connections, 10 more under load, 30 seconds of waiting for a free one, and no limit on how long a query runs.

- A query that runs longer than 30 seconds by default is cancelled. The request fails with 504 and the detail `The request took too long`, and its connection goes back to the pool. The timeout is set on the backend's own connections, not on the database or its role, so migrations are not affected.
- The pool size, the overflow and the wait for a free connection come from settings. Today's values are the defaults.
- A request that finds no free connection in time fails with 503. The backend did not process it, so `luml-api` retries it when it is a GET.
- A request body over 10 MB by default is refused with 413 before the route runs. File transfers go to buckets through presigned URLs and are not affected.

## Documentation

The docs get a hand-written page in the Guides tab. It lists the enforced limits, explains the 429 response and the four headers, and describes the retries of `luml-api` with `max_retries`. Log-only limits are not listed until they are enforced. The page says that any route can answer 429 and that a client must honour `Retry-After`.

The backend README lists every new setting with its default. `luml-api` and luml-relay get changelog entries.

## Left to the implementer

- The names of the settings.
- Where in the request handling each limit is checked.
- The wording of log lines.

# Scenarios

## Scenario: sign-in limits behave as before
**Given** default settings
**When** someone sends 6 sign-in requests for one email within a minute
**Then** the sixth gets 429 with the detail `Too many authentication attempts` and `Retry-After`.

## Scenario: an office signs in from one IP
**Given** default settings
**When** 100 users sign in from one IP within a minute, each with the right password
**Then** every sign-in succeeds.

## Scenario: failed sign-ins from one IP
**Given** default settings
**When** one IP sends 60 sign-ins with wrong passwords for 60 different emails within a minute, and then a sign-in with the right password
**Then** the last request gets 429 with `Retry-After`.

## Scenario: a limit value is changed by configuration
**Given** the email limit of the sign-in routes is set to 2 in the settings
**When** someone sends 3 sign-in requests for one email within a minute
**Then** the third gets 429.

## Scenario: invitations to one address from several organizations
**Given** two organizations
**When** each invites `ann@example.com` twice within an hour
**Then** the first three invitations are sent, the fourth gets 429, and no fourth invitation or email exists.

## Scenario: deleting and re-creating an invitation
**Given** an organization that invited `ann@example.com`
**When** it deletes the invitation and creates it again three more times within the hour
**Then** the fourth invitation gets 429.

## Scenario: organization invitation limit
**Given** an organization that sent 20 invitations to different addresses within an hour
**When** it creates one more
**Then** the request gets 429 and no email is sent.

## Scenario: a large organization invites its team
**Given** an organization with a member limit of 200
**When** its owner invites 150 different addresses within an hour
**Then** every invitation is sent.

## Scenario: a refused request does not use up another address's quota
**Given** a user who is not a member of an organization
**When** the user tries 5 times to invite `ann@example.com` into it and gets 403 each time
**Then** the organization's owner can still invite `ann@example.com`.

## Scenario: cancelling and re-requesting an ownership transfer
**Given** an owner who requested a transfer to a member
**When** the owner cancels it and requests it again three more times within the hour
**Then** the fourth request gets 429, and no transfer or email is created.

## Scenario: password change attempts
**Given** a signed-in user
**When** the user sends 6 password change requests within a minute
**Then** the sixth gets 429, also when its current password is right.

## Scenario: password changes in one office
**Given** 30 signed-in users on one IP
**When** each changes the password within the same minute
**Then** every change succeeds.

## Scenario: headers on a limited route
**Given** a signed-in user with no password change attempts in the last minute
**When** the user changes the password
**Then** the response carries `X-RateLimit-Limit: 5`, `X-RateLimit-Remaining: 4` and `X-RateLimit-Reset` of 60 or less.

## Scenario: a log-only limit lets requests through
**Given** the API key limit in log-only mode with a value of 600
**When** a script sends 1300 requests with one API key within a minute
**Then** every request succeeds without rate limit headers, and two warnings are logged, at requests 601 and 1201, each with the limit's name, the count and the user id.

## Scenario: a limit is switched to enforced
**Given** the API key limit set to enforced with a value of 10
**When** a script sends 11 requests with one API key within a minute
**Then** the eleventh gets 429 with `Retry-After` and the rate limit headers.

## Scenario: session and API key are counted separately
**Given** the API key limit enforced, and a user whose API key is over it
**When** the same user opens a page in the web app
**Then** the web app's requests succeed.

## Scenario: a repeated unknown key costs no lookup
**Given** an API key that was revoked
**When** a script sends 100 requests with it within a minute
**Then** each gets 401, and the platform looks the key up once.

## Scenario: a bad key does not affect the rest of the office
**Given** a script on an office network that sends 1000 requests with different unknown API keys within a minute
**When** a colleague on the same IP calls the API with a valid key, and a satellite on it polls for tasks
**Then** both succeed.

## Scenario: an expired session token costs no lookup
**Given** a browser with an expired session token
**When** it sends 50 requests within a minute
**Then** each gets 401 without a database read.

## Scenario: satellite polling stays under its limit
**Given** a satellite agent with default settings and no deployments
**When** it polls for a minute
**Then** no warning is logged for it.

## Scenario: Redis is down
**Given** Redis does not answer
**When** users sign in and create invitations for a minute
**Then** every request is handled as if no limit existed, none waits for Redis longer than the Redis timeout, and the failure is logged once per pause.

## Scenario: luml-api waits for a short Retry-After
**Given** a backend that answers a POST with 429 and `Retry-After: 5`, then with success
**When** `luml-api` sends the request
**Then** it waits about 5 seconds, retries and returns the result.

## Scenario: luml-api does not wait for a long Retry-After
**Given** a backend that answers with 429 and `Retry-After: 1800`
**When** `luml-api` sends the request
**Then** it raises `RateLimitError` without waiting, and the error can be caught as the existing status error.

## Scenario: luml-api runs out of retries
**Given** a backend that always answers with 429 and `Retry-After: 1`
**When** `luml-api` sends a request with default settings
**Then** it sends the request three times and raises `RateLimitError`. With `max_retries` 0 it sends it once.

## Scenario: luml-api retries a restarting backend only for reads
**Given** a backend that answers 503 once, then with success
**When** `luml-api` sends a GET
**Then** it retries and returns the result. A POST raises at once.

## Scenario: luml-api does not retry a timeout
**Given** a backend that answers a GET with 504
**When** `luml-api` sends the request
**Then** it raises at once.

## Scenario: the satellite agent waits for Retry-After
**Given** a satellite agent whose task poll got 429 with `Retry-After: 30`
**When** the agent continues
**Then** it sends no request to the platform for 30 seconds, and its deployments keep serving.

## Scenario: luml-relay waits for Retry-After
**Given** a relay whose report got 429 with `Retry-After: 40`
**When** a client connects with a token the relay has a cached verdict for
**Then** the relay answers from the cache and sends nothing to the platform for 40 seconds.

## Scenario: the web app shows the wait time
**Given** an organization over its invitation limit
**When** a user creates an invitation in the web app and the backend answers 429 with `Retry-After: 2400`
**Then** the web app shows `Too many requests. Try again in 40 minutes.`

## Scenario: a slow query is cancelled
**Given** a statement timeout of 30 seconds
**When** a request runs a query that takes longer
**Then** the request fails with 504, its connection returns to the pool, and other requests are served.

## Scenario: migrations are not cut off
**Given** a statement timeout of 30 seconds
**When** a migration runs a statement that takes longer
**Then** the migration completes.

## Scenario: no free database connection
**Given** every connection of the pool is in use for longer than the pool wait
**When** another request arrives
**Then** it fails with 503.

## Scenario: a request body over the limit
**Given** a body limit of 10 MB
**When** a client sends a JSON body of 11 MB
**Then** it gets 413 and the route does not run.

# Tasks

Each task ends with the linters, type checks and tests of every package it touches passing. Backend tests that need Redis use the real Redis of the test setup, as the limiter tests do today.

- [ ] feat: make the rate limiter configurable with enforced and log-only modes
  - [ ] The sign-in limiter becomes a general one with named limits. Each limit reads its value, window and mode from the backend settings.
  - [ ] The sign-in and platform admin token routes stay on it. The email limit keeps today's value. The IP limit follows Shared networks: 60 a minute by default, and on sign-in only failed attempts count.
  - [ ] Log-only mode writes a warning on the first excess and on each doubling. The limit name, the count and the user, satellite or relay id pass through the Logfire export.
  - [ ] Responses of routes under an enforced limit carry the rate limit headers, and the web app can read them and `Retry-After`.
  - [ ] The limiter has the Redis timeout and the pause after a failure.
  - [ ] Tests: the existing limiter tests keep passing, adjusted to the new IP rules. New tests cover values from settings, both modes, the doubling rule, the headers, a slow Redis, a failed Redis and both sign-in scenarios from one IP.
  - [ ] The backend README lists the new settings in its rate limits section.
- [ ] feat: limit invitations, ownership transfers and password changes
  - [ ] Invitation creation is limited per organization and per invitee address, counted where the email would be sent. The organization limit follows the member limit when that is higher.
  - [ ] Ownership transfer requests are limited per organization and per recipient, counted the same way.
  - [ ] Password changes are limited per user only.
  - [ ] Tests for every scenario about invitations, transfers and password changes, including that a refused request creates nothing and sends no email.
  - [ ] The backend README lists the new settings.
- [ ] feat: count requests per user, satellite and relay, and remember unknown keys
  - [ ] Every authenticated request counts towards the limit of its sender, with separate counters for a browser session and a user API key. None of them is counted per IP.
  - [ ] Satellite access checks are counted apart from other satellite requests.
  - [ ] Unknown API keys, satellite keys and relay tokens are remembered for 60 seconds and answered with 401 without a lookup.
  - [ ] A session token's signature and expiry are checked before any database read.
  - [ ] All of these limits are log-only by default, and the backend README lists their settings.
  - [ ] Tests for both modes of each limit, the separate counters, the unknown key scenarios and the expired session token.
- [ ] feat: retry rate-limited and failed requests in luml-api
  - [ ] The sync and async clients retry by the rules of Design and take `max_retries`.
  - [ ] `RateLimitError` exists, is exported and is raised for a 429.
  - [ ] Tests for every luml-api scenario, sync and async, without real waiting.
  - [ ] The luml-api changelog has an entry, and its README describes the retries.
- [ ] feat: wait for Retry-After in the satellite agent and luml-relay
  - [ ] The satellite agent waits at least `Retry-After` after a 429, in its polling and in its reconciliation.
  - [ ] luml-relay sends nothing to the platform after a 429 until `Retry-After` has passed, and answers checks from its cached verdicts meanwhile.
  - [ ] Tests for both scenarios in the tests of each package.
  - [ ] The luml-relay changelog has an entry.
- [ ] feat: show the wait time for rate-limited requests in the web app
  - [ ] Every place that shows an API error shows the wait message for a 429, including the sign-in page.
  - [ ] Tests for seconds, minutes and a missing `Retry-After`.
- [ ] feat: add a database statement timeout, pool settings and a request body limit
  - [ ] The backend's database connections have the statement timeout and the pool settings from the backend settings. Migrations are untouched.
  - [ ] A cancelled query answers 504, and a request that found no free connection answers 503.
  - [ ] Request bodies over the limit are refused with 413.
  - [ ] Tests for the four database and body scenarios.
  - [ ] The backend README lists the new settings.
- [ ] docs: document rate limits and retries
  - [ ] The Guides tab of the docs has the rate limits page described in Design.
  - [ ] The luml-api README links to it.
