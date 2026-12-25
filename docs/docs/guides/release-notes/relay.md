---
title: "luml-relay"
slug: "/release-notes/relay"
sidebar_position: 5
description: "What changed in each version of luml-relay"
---

## 0.1.2

### Added

- The relay serves sessions that belong to the work of a Prisma agent. It
  checks the access again when a stream opens and while WebSocket messages
  pass, and closes the connection with code 1008 when the access has ended.

### Changed

- The `luml` extra requires `luml-api` 0.7.
- The relay requires `uvicorn` 0.53 or later.

### Security

- The relay no longer writes client addresses and query strings to its log.
  A line for a request or a WebSocket connection keeps the method, the path
  and the status. The log held the view token of every launch and every
  token that a viewer sent to a service in a query string.

## 0.1.1

### Changed

- The agent and the relay use `httpx2` instead of `httpx`.
- The `luml` extra requires `luml-api` 0.6.
- The container image runs on Python 3.14.

## 0.1.0

First release.

### Added

- `luml-relay expose <port>` exposes a web service on a loopback port through
  the relay of a LUML orbit. It starts a session with the API key in
  `LUML_API_KEY`, serves it until it is stopped and then ends it at LUML.
  WebSocket connections pass through as well.
- `--bearer-token` sends a bearer token to the service with every request,
  such as Flow's session token, and `--present-loopback-host` sends the
  loopback address as the host for a service that refuses unknown hosts.
- `luml-relay serve` runs a relay. It gives every session a hostname of its
  own under the relay's base domain and asks LUML about every token it is
  shown. Its limits are options of the command.
- The `luml` extra lets the agent start sessions at LUML, and the `server`
  extra holds what the relay server needs.
- The container image `ghcr.io/luml-ai/luml-relay` runs the relay.
