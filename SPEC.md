# Proposals

## Problem

All platform traffic goes to one backend service. The web app calls it with a browser session. The SDK, Flow and the MLflow integration call it through the shared Python API client with a user API key. Satellites call it with a satellite key, relays with a relay token, and agents with a pairing key or a work token. All of them share the same database connections. The hosting edge in front of the backend has no rate limiting we can configure, and it gives up on a request after 100 seconds.

The backend limits only sign-up, sign-in, password reset, email change and the platform admin token. It counts attempts in Redis, 20 a minute per IP and 5 a minute per email on each route, with the values fixed in the code. When Redis is unavailable, requests pass.

The problems:

- Large organizations reach the platform from one office network, so all their users share one IP. Twenty sign-ins from one office within a minute lock the rest of the office out of sign-in.
- Spread over many IPs, anyone who knows an account's email can try five passwords a minute on it, 300 an hour, every hour. Each route that checks the password counts on its own, so alternating them gives more.
- Sign-in with Google or Microsoft has no limit, and every callback makes the platform call the provider, also with a made-up code.
- Sign-up and password reset send an email on request, up to five a minute to one address, and one IP can sign up twenty new addresses a minute. Email change sends one to any address the user names. An organization can delete an invitation and create it again, or cancel an ownership transfer and request it again, as often as it likes. Each of these emails goes from our domain to an address the requester chose, which costs sender reputation and email quota.
- Changing the password has no limit. With a stolen session the current password can be guessed at full speed, and every attempt costs a password hash.
- Nothing limits a single user, agent, satellite or relay. A script in a loop can hold every database connection while all other users wait.
- A request with an unknown API key, pairing key, work token, satellite key or relay token costs a database lookup every time, and so does a forged or expired session token.
- A slow query keeps its database connection after the edge has given up on the request. A request that finds no free connection waits 30 seconds, until its client has given up, and then fails with a server error. Request bodies have no size limit.
- When a limit refuses a request, the SDK and Flow fail with a generic error, and the web app shows the raw error text.

## Solution at a glance

The sign-in limiter becomes a general one that any route can use. Every limit has a value, a window and a mode, all set from configuration. In log-only mode a request over the limit passes and the would-be refusal is logged.

The work includes:

- Limits per IP only on routes without a signed-in user, Google and Microsoft sign-in included, sized for a whole office behind one address.
- A limit on failed password checks of one account, whichever IPs and routes they come from.
- Enforced limits on the emails a requester can send to an address of their choice: sign-up, password reset, email change, invitations and ownership transfer requests.
- An enforced limit on password changes.
- Limits per user, agent, satellite and relay on all other traffic, shipped in log-only mode and switched on by configuration once real rates are known.
- Remembering unknown keys and tokens for a short time, so repeating one costs no database lookup.
- Rate limit headers on responses.
- Retries in the shared Python API client. The satellite agent and the relay wait as long as the backend asks. The web app shows how long to wait.
- A database statement timeout, configurable pool settings and a request body size limit.
- A docs page about the limits, the headers and the retries.

The limits live in the backend because only the backend knows who sends a request. A limit at the edge can count only IPs, and an IP is a poor key when a whole company sends traffic from one address. The edge of our hosting also offers no configurable rate limiting.

The traffic limits start in log-only mode because nobody knows the real request rates of users, agents, satellites and relays. A wrong value enforced on the first day would break satellites and SDK scripts that are already deployed.

Later, the values of the traffic and invitation limits may come from an organization's billing plan. Nothing of that is built now.

# Design

## Limits and modes

- The existing limiter is extended. No rate limiting library is added, so the same requests are never counted twice.
- Each limit has a value, a window and a mode, `enforced` or `log-only`, all read from settings. Changing them needs only a configuration change and a restart.
- Where a row of the release table names several routes, each route has its own counter, as today. Failed password checks and the traffic limits count all their routes together.

## Shared networks

- A request with a browser session, an API key, an agent pairing key, a work token, a satellite key or a relay token is never counted or refused per IP. It is counted per user, agent, satellite or relay.
- A limit per IP exists only on routes without a signed-in user: sign-up, sign-in, Google and Microsoft sign-in, password reset, email change confirmation and the platform admin token.
- On sign-in only attempts that fail count towards the IP limit, whatever the reason: a wrong password, an unknown email, an account that cannot sign in with a password. Once an IP is over the limit, every sign-in from it is refused until the window resets, also a correct one, otherwise the limit would not stop password guessing.
- Google and Microsoft sign-in, the platform admin's included, work the same way: only callbacks that fail count, and once an IP is over the limit, every callback from it is refused before the provider is called. Each callback makes the platform call the provider, so a flood of made-up codes would cost outbound calls and could get the platform throttled by Google or Microsoft, which breaks their sign-in for everyone.
- A successful sign-in does not clear the count. Someone with one valid account could otherwise reset it between guesses.
- A limit that counts only failures also holds against attempts sent at the same time. A burst of parallel attempts would otherwise all be checked before any of them is counted.
- An IPv6 address is counted as its /64 network. One customer line usually owns a whole /64 and could otherwise send every attempt from a new address.

## Limits at release

| Limit | Counted per | Value | Mode at release |
| --- | --- | --- | --- |
| Sign-up, password reset request | IP | 20 per hour | enforced |
| New password from a reset link, email change confirmation, platform admin token | IP | 60 per minute | enforced |
| Failed sign-ins | IP | 60 per minute | enforced |
| Failed Google or Microsoft sign-ins, the platform admin's included | IP | 60 per minute | enforced |
| Sign-in, new password from a reset link, platform admin token | email | 5 per minute | enforced, as today |
| Sign-up, password reset request | email | 5 per hour | enforced |
| Failed password checks | email | 20 per hour | enforced |
| Request an email change | user | 5 per hour | enforced |
| Change password | user | 5 per minute | enforced |
| Create an organization invitation | organization | 20 per hour, or the organization's member limit if higher | enforced |
| Create an organization invitation | invitee address, across all organizations | 3 per hour | enforced |
| Request an ownership transfer | organization | 20 per hour | enforced |
| Request an ownership transfer | recipient | 3 per hour | enforced |
| Requests with a browser session | user | 600 per minute | log-only |
| Requests with a user API key | user | 600 per minute | log-only |
| Requests with an agent pairing key or a work token | agent | 600 per minute | log-only |
| Satellite access checks | satellite | 600 per minute | log-only |
| Other satellite requests | satellite | 120 per minute | log-only |
| Relay requests | relay | 300 per minute | log-only |

## Emails and passwords

- Sign-up and password reset requests are limited per hour for the address they name, because each can send an email to it. Five a minute, as today, is 300 emails an hour to one mailbox.
- They are also limited per hour for the IP. One IP could otherwise send an activation email to a new address every second. An office signs its people up only once, and sign-up with Google or Microsoft sends no email and is not limited this way.
- They count whether or not an email goes out, as today. Counting only sent emails would show which addresses have an account.
- An email change request is limited per hour for the user, because it sends an email to any address the user names. Every request counts, whether the current password was right or wrong: the request checks the current password, so it is a second place to guess it.
- Every password change attempt counts, whether the current password was right or wrong.
- An invitation or a transfer request counts only after it has passed the permission and validation checks, at the point where the email would be sent. Otherwise anyone could use up another organization's or another address's quota.
- A request over the limit creates nothing and sends no email.

## Guessing one account's password

- Every failed check of an account's password counts towards one limit for its email, wherever the password is checked: sign-in, the platform admin token, a password change and an email change. On sign-in every failure counts, whatever the reason, as on the IP limit.
- Once an email is over the limit, every password check for it is refused until the window resets, also a correct one. Sign-in with Google or Microsoft, existing sessions and API keys keep working.
- A password reset through the emailed link clears the count. Anyone who knows an address can put its account over the limit, and the owner can still get back in at once.

## Traffic limits

- A user's browser session and API key have separate counters, so a script that runs into its limit does not block the same user in the web app.
- Session refresh, sign-out and account activation carry a platform-issued token instead of a session. They count towards the browser-session limit of the token's user, so they are no way around it.
- Satellite access checks are the requests in which a satellite asks whether a caller's key may call a deployment, or whether a monitoring token is valid. They follow inference traffic, so they have their own limit, apart from the satellite's polling.
- A satellite's access check, or a relay's check of a token or grant, counts towards its limit only when the platform knows the key, token or grant it asks about. Anyone who can reach a deployment or a relay can make it ask about made-up keys, and once the limit is enforced, such a flood would otherwise get its real callers refused.

## Unknown keys and session tokens

- An API key, an agent pairing key, a work token, a satellite key or a relay token the platform did not find is remembered as unknown for 60 seconds and answered with 401 without a database lookup.
- Each backend instance keeps its own memory of unknown keys. Asking Redis about every key would cost as much as the lookup it saves.
- The memory has a fixed maximum size and never holds a key in readable form. A flood of random keys cannot exhaust it, and a mistyped key cannot leak from it.
- Unknown keys are not counted per IP. One misconfigured script would otherwise lock out every SDK and satellite on an office network.
- A session token's signature and expiry are checked before anything is read from the database.

## Log-only mode

- A request over a log-only limit passes and gets no rate limit headers.
- The would-be refusal is logged as a warning when the count first goes over the limit and again each time it doubles in the same window: with a limit of 600, at requests 601, 1201 and 2401.
- The warning carries the limit name, the count and the id the limit counts for: a user, agent, organization, satellite or relay. These must be readable in Logfire. The Logfire export drops log arguments today, so they are added to what it lets through.
- IPs and email addresses are never logged, so a warning for a limit per IP or per email carries no id.

## Refused requests and headers

- The routes limited today keep their current 429 text. Other limits answer `Too many requests`.
- Every 429 carries `Retry-After` in seconds, as today.
- A response carries the three headers below when its route has an enforced limit counted for the caller: its user, agent, organization, satellite or relay. They describe the one closest to running out.
- Limits counted per IP, email, invitee address or recipient never appear in these headers. Their counters are shared with strangers, and the remaining count would show what other people and other organizations did.
- All four headers are exposed to the web app's origin.

| Header | Meaning |
| --- | --- |
| `X-RateLimit-Limit` | The value of the limit |
| `X-RateLimit-Remaining` | Requests left in the current window |
| `X-RateLimit-Reset` | Seconds until the window resets |

## Redis failures

Today the limiter waits for Redis without a time limit and logs an error for every failed request. Once every request is counted, a Redis outage would slow down the whole API and flood the logs.

- The limiter waits for Redis at most 200 ms by default. A later answer counts as a failure.
- After a failure the limiter lets all requests through without calling Redis for 5 seconds, and logs the failure once per such pause.
- The failure is logged as an error that reaches Logfire, so an alert can be set on it. While the limiter is paused no limit holds, sign-in included.

## Retries in the Python API client

The `luml-api` client retries on its own, sync and async. It takes `max_retries`, 2 by default, and 0 turns retries off. It retries only when the backend did not process the request:

- A 429, for every method, waiting `Retry-After` when it is 60 seconds or less. A longer wait raises at once.
- A 502, a 503 or a failed connection, for GET only. A write may already have been applied.
- Without `Retry-After` the wait grows exponentially from 0.5 to 8 seconds, with jitter.

A 500, a 504 and a client timeout are not retried. Unlike the SDKs of OpenAI or Anthropic, writes are never retried on server errors, because our API would create duplicates.

When retries run out, a 429 raises `RateLimitError`, a subclass of the existing status error, so code that catches the status error keeps working.

## Satellite agent and relay

- After a 429 the satellite agent sends no further request of the refused kind until `Retry-After` has passed, or until its own retry delay has passed when that is longer. The two kinds are access checks and everything else. They have separate limits, so a refused poll must not hold back access checks.
- While access checks are held back, the satellite answers them at once the way it does when the platform is unreachable. An inference request never waits for the limit to reset, and no caller is remembered as denied. Deployments keep serving.
- After a 429 luml-relay sends nothing to the platform until `Retry-After` has passed, and answers token and grant checks from its cached verdicts, as it does when the platform is unavailable.

## Web app

For any 429 the web app shows `Too many requests. Try again in 40 seconds.`, in minutes when the wait is a minute or longer, and `Too many requests. Try again later.` when `Retry-After` is missing. The sign-in page shows the same message. The web app does not retry on its own. A 429 on a session refresh does not sign the user out.

## Database and request bodies

- Queries are cancelled after 30 seconds by default. The request answers 504 with `The request took too long`. The timeout is set on the backend's own connections, not on the database, its role or the connection string, so migrations are not affected.
- Pool size and overflow come from settings, with today's values as defaults.
- The wait for a free connection comes from settings and is 5 seconds by default, not today's 30. It must be shorter than the shortest client timeout, 10 seconds in the web app and luml-relay, or the client gives up before the answer arrives.
- A request that finds no free connection in time answers 503, so the API client retries it when it is a GET.
- The 503 and the 504 are also the answer when the connection was needed to authenticate the request, not only inside a route.
- A request body over 10 MB by default is refused with 413, also when the request does not declare its length.

## Documentation

A hand-written page in the Guides tab of the docs lists the enforced limits, explains the 429 response and the headers, says that any route can answer 429 and that clients must honour `Retry-After`, and describes the retries of `luml-api` with `max_retries`. Log-only limits are not listed until they are enforced. `luml-api` and luml-relay get changelog entries.

# Scenarios

- 100 users sign in from one IP within a minute, each with the right password or with Google: every sign-in succeeds.
- One IP sends 60 sign-ins with wrong passwords for 60 different emails, then one with the right password: the last one gets 429.
- One IP sends 30 sign-ins with wrong passwords, one with the right password and 30 more with wrong passwords, each for a different email, then one more: the last one gets 429.
- One IP sends 200 sign-ins with wrong passwords for 200 different emails at the same moment: at most 60 are answered as a wrong password, the rest get 429.
- Sixty addresses of one IPv6 /64 network each send a sign-in with a wrong password for a different email within a minute: the next sign-in from that network gets 429.
- One IP sends 60 Google sign-in callbacks with made-up codes within a minute: its next callback gets 429, also with a valid code, and Google is not called for it.
- Sign-ins with wrong passwords for one email come from many IPs, five a minute: from the 21st within the hour, every sign-in for that email gets 429, also with the right password.
- Within an hour, ten sign-ins with wrong passwords name one email, and the user with that email sends ten password changes with a wrong current password: the next sign-in for that email gets 429, also with the right password.
- The owner of an account over the failed password limit resets the password through the emailed link: a sign-in with the new password succeeds at once.
- One IP sends sign-ups for 21 new addresses within an hour: the 21st gets 429, and no email goes out for it.
- Six password reset requests name the same address within an hour: the sixth gets 429, whether or not the address has an account.
- A user requests an email change six times within an hour, each time with the right password: the sixth gets 429 and no email is sent.
- A user sends 6 password changes within a minute: the sixth gets 429, also when its current password is right.
- Two organizations each invite `ann@example.com`, cancel the invitation and invite again within an hour: the first three invitations are sent, the fourth gets 429, and no fourth invitation or email exists.
- A non-member tries five times to invite `ann@example.com` into an organization and gets 403: the organization's owner can still invite that address.
- An organization with a member limit of 200 invites 150 different addresses within an hour: every invitation is sent.
- The response to a created invitation shows how many invitations the organization has left, and nothing about the invited address.
- With the API key limit log-only at 600, a script sends 1300 requests in a minute: all succeed without rate limit headers, and warnings are logged at requests 601 and 1201.
- With the browser-session limit log-only at 600, a script refreshes one session 700 times in a minute: a warning is logged for that user.
- A user whose API key is over an enforced limit opens the web app: its requests succeed.
- A script on an office network sends 1000 requests with different unknown API keys in a minute: a colleague with a valid key and a satellite on the same IP are served.
- A revoked API key is sent 100 times to one backend instance within a minute: each gets 401, and the key is looked up once.
- With the access-check limit enforced at 600, an outsider sends 10 000 inference requests with made-up keys to a deployment within a minute: callers with valid keys are still authorized.
- With the relay limit enforced at 300, an outsider sends 10 000 made-up tokens to a relay within a minute: viewers with valid tokens still get in.
- A satellite agent with default settings and no deployments polls for a minute: no warning is logged for it.
- A satellite's poll gets 429 with `Retry-After: 30`: it sends no poll for 30 seconds, and its access checks go on.
- A satellite's access check gets 429 with `Retry-After: 30`: for 30 seconds a caller without a cached verdict is answered at once that authorization is unavailable, and is authorized again afterwards.
- `luml-api` gets 429 with `Retry-After: 1800`: it raises `RateLimitError` at once, catchable as the existing status error.
- `luml-api` gets a 503 once: a GET is retried and succeeds, a POST raises at once.
- The web app gets 429 with `Retry-After: 2400` on creating an invitation: it shows `Too many requests. Try again in 40 minutes.`
- The web app gets 429 on a session refresh: the user stays signed in and sees the wait message.
- Every database connection stays busy: a GET with a valid API key gets 503 after the wait, and `luml-api` retries it.
- A migration runs a statement longer than the statement timeout: it completes.
- A request sends an 11 MB body without declaring its length: it gets 413.

# Tasks

- [x] feat: make rate limits configurable with enforced and log-only modes
  The routes limited today run on their limits from the release table, apart from failed password checks, with the shared-network IP rules, the headers, log-only warnings visible in Logfire, and the Redis timeout and pause.
- [x] feat: limit invitations, ownership transfers and password changes
  The limits on these three from the release table refuse over-limit requests without creating anything or sending email.
- [ ] feat: limit password guessing and failed Google and Microsoft sign-ins
  Failed password checks of one email count together on every route that checks the password until a password reset clears them, and failed callbacks count per IP and are refused before the provider is called.
- [ ] feat: count requests per sender and remember unknown keys
  Every authenticated request, session refresh, sign-out and account activation counts towards its user's, agent's, satellite's or relay's log-only limit, satellite and relay checks count only for keys and tokens the platform knows, unknown keys are answered without a lookup, and session tokens are validated before any database read.
- [ ] feat: retry rate-limited requests in luml-api and document rate limits
  The client retries and raises RateLimitError, and the docs have the rate limits page.
- [ ] feat: wait for Retry-After in the satellite agent and luml-relay
- [ ] feat: show the wait time for rate-limited requests in the web app
- [ ] feat: add a statement timeout, pool settings and a request body limit
