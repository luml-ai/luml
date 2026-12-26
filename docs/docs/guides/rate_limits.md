---
title: Rate limits
sidebar_position: 8
---

# Rate limits

LUML limits how often some requests can be sent: sign-in and the other requests that check a password, and the requests that send an email to an address the sender chooses, such as sign-up, a password reset, an invitation or an ownership transfer. A request over a limit is refused with HTTP 429 and has no effect: it creates nothing and sends no email.

## Limits

| Request | Counted per | Limit |
| --- | --- | --- |
| Sign-up with an email address | IP address | 20 per hour |
| Sign-up with an email address | email address | 5 per hour |
| Password reset request | IP address | 20 per hour |
| Password reset request | email address | 5 per hour |
| Sign-in | email address | 5 per minute |
| Failed sign-in | IP address | 60 per minute |
| Failed sign-in with Google or Microsoft | IP address | 60 per minute |
| Failed password check | email address | 20 per hour |
| New password from a reset link | IP address | 60 per minute |
| New password from a reset link | account | 5 per minute |
| Email change request | user | 5 per hour |
| Email change confirmation | IP address | 60 per minute |
| Password change | user | 5 per minute |
| Organization invitation | organization | 20 per hour, or the organization's member limit if that is higher |
| Organization invitation | invited address, across all organizations | 3 per hour |
| Ownership transfer request | organization | 20 per hour |
| Ownership transfer request | recipient, across all organizations | 3 per hour |

A window starts with the first request it counts and ends an hour or a minute later. A refused request counts towards no limit, so it neither extends the window nor uses up another limit counted with it.

### Shared networks

Limits per IP address apply only to requests without a signed-in user: sign-up, sign-in, password reset and email change confirmation. The people of an office that reaches LUML through one address do not use up each other's limits once they are signed in, and they can all sign in at the same time.

On sign-in only failed attempts count towards the limit of the IP address, whatever the reason: a wrong password, an unknown email address or an account that signs in with Google or Microsoft. Once an IP address is over the limit, every sign-in from it is refused until the window ends, also one with the right password, and a successful sign-in does not clear the count. Sign-in with Google or Microsoft works the same way: only failed sign-ins count, and once an IP address is over the limit, LUML refuses its sign-ins without calling Google or Microsoft.

An IPv6 address is counted as its /64 network.

### Failed password checks

Every failed check of the password of an email address counts towards one limit, wherever the password is checked: sign-in, a password change and an email change. On sign-in every failed attempt counts, whatever the reason. Once an email address is over the limit, every password check for it is refused until the window ends, also one with the right password. Sign-in with Google or Microsoft, existing sessions and API keys keep working.

Resetting the password through the emailed link clears the count, so the owner of the account can sign in with the new password at once.

### Emails and invitations

Sign-up and password reset requests count whether or not an email goes out, so the limit does not show which addresses have an account. Every email change request and every password change counts, whether the current password is right or wrong.

An invitation or an ownership transfer request counts only once it has passed the permission and validation checks. A request refused for another reason, such as a missing permission, counts towards no limit, so nobody can use up the limit of another organization or of another address.

## The 429 response

A refused request receives status 429, a `Retry-After` header with the number of seconds until the limit resets, and a JSON body:

```json
{"detail": "Too many requests"}
```

On sign-up, sign-in with a password, password reset and email change, `detail` is `Too many authentication attempts`. Rely on the status and on `Retry-After`, not on the text.

Any route can answer 429, not only the ones listed above. A client must expect a 429 on every request and honour `Retry-After`: it waits at least that many seconds before it sends the request again. A request sent sooner is refused again.

## Rate limit headers

A response carries these headers when its route has one of the limits above counted for the caller itself: its user or its organization. They describe the limit that is closest to running out.

| Header | Meaning |
| --- | --- |
| `X-RateLimit-Limit` | The value of the limit |
| `X-RateLimit-Remaining` | Requests left in the current window |
| `X-RateLimit-Reset` | Seconds until the window resets |

Limits counted per IP address, email address, invited address or recipient never appear in these headers. Other people share their counters, and the remaining count would show what they did. The response to a created invitation, for example, shows how many invitations the organization has left, and nothing about the invited address.

## Retries in the API client

The Python API client `luml-api`, which the SDK, Flow and the MLflow integration use too, sends a request again on its own when LUML did not process it:

- After a 429, for every method. It waits for `Retry-After` when that is 60 seconds or less. A longer wait raises `RateLimitError` at once.
- After a 502, a 503 or a failed connection, for GET only. A write may already have been applied, so it is not sent again after these.
- Without `Retry-After`, the wait grows exponentially from 0.5 to 8 seconds, with jitter.

A 500, a 504 and a timeout of the client are not retried. Neither is a request whose `content` is a stream, such as a generator, an iterator or a file, because the first send uses up the stream.

`max_retries` sets how many times a request is sent again, 2 by default. 0 turns retries off. `AsyncLumlClient` takes the same argument:

```python
from luml_api import LumlClient

luml = LumlClient(max_retries=5)
```

When the retries run out, a 429 raises [`RateLimitError`](../api-reference/client/exceptions.md#ratelimiterror-objects). It is a subclass of `APIStatusError`, so code that catches `APIStatusError` keeps working. The response it carries holds the wait LUML asked for:

```python
from luml_api import LumlClient, RateLimitError

try:
    luml = LumlClient(organization="My organization")
    organizations = luml.organizations.list()
except RateLimitError as error:
    print("Try again in", error.response.headers.get("Retry-After"), "seconds")
```
