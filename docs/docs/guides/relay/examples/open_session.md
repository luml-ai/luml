---
title: open_session.py
sidebar_position: 4
description: "Listing your live sessions, opening one in the browser with a launch link and ending it"
---

Open a live session in the browser, and end it.

A session started with `luml-relay expose` or `expose_through_luml`
appears nowhere in the LUML app. This file is the other half: run on your own
machine, it finds the session and opens it.

The session's address alone shows an "Access is needed" page. Access comes
from a launch link: LUML issues a short-lived `view` token, and the relay
exchanges it for a cookie on the session's hostname. Only the user who
started a session can list it and get a launch link for it.

A flow exposed with `RelayedFlow` needs none of this: it has a card on the
orbit's Flow page, and the app opens it.

```python
import webbrowser

from luml_api import ConflictError, LumlClient
from luml_api._types import LiveSessionStatus

# The orbit the session was started in. The API key comes from LUML_API_KEY
luml = LumlClient(organization="My organization", orbit="Research")

SESSION_ID = "0199c455-21ee-74c6-b747-19a82f1a1e90"


def list_sessions() -> None:
    # Your own sessions in the orbit, newest first. A session that ended stays
    # in the list for a while
    for session in luml.live_sessions.list():
        print(
            f"{session.id} {session.label or '-'}: {session.status}, "
            f"last heartbeat {session.last_heartbeat_at}"
        )


def find_by_label(label: str) -> str | None:
    for session in luml.live_sessions.list():
        if session.label == label and session.status != LiveSessionStatus.ENDED:
            return session.id
    return None


def open_in_browser(session_id: str) -> None:
    # The link works once and only for a few minutes: open it right away
    view = luml.live_sessions.view_token(session_id)
    webbrowser.open(view.launch_url)


def open_a_page(session_id: str) -> None:
    # The launch can land on a path of the service instead of its root
    view = luml.live_sessions.view_token(session_id, destination="/index.html")
    print(f"open before {view.expires_at}: {view.launch_url}")


def open_if_live(session_id: str) -> None:
    session = luml.live_sessions.get(session_id)
    if session.status == LiveSessionStatus.DISCONNECTED:
        # The agent lost its connection; it reconnects on its own
        print("The agent is not connected to the relay right now")
    try:
        open_in_browser(session_id)
    except ConflictError:
        print("The session has ended")


def end_session(session_id: str) -> None:
    # No further tokens are issued; the agent exits on its next heartbeat
    ended = luml.live_sessions.end(session_id)
    print(f"{ended.id}: {ended.status} at {ended.ended_at}")


if __name__ == "__main__":
    list_sessions()
    session_id = find_by_label("nightly-reports") or SESSION_ID
    open_if_live(session_id)
    open_a_page(session_id)
    end_session(session_id)
```
