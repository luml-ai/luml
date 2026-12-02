---
title: manage_relays.py
sidebar_position: 4
description: "Registering a relay, assigning it to an orbit, checking that it is online, rotating its token and taking it out of service"
---

Manage the relays of an organization from code.

For an admin of the organization. The same actions are in the Relays tab of
the organization settings; the API serves scripts that set an environment up.

A relay is a process you run (see the "Running a relay" guide) plus its
registration at LUML, which says under which domain it serves sessions and
where agents connect. Registering answers the relay's token once; the process
is started with it. An orbit uses the relay assigned in its settings.

Managed relays, the ones LUML runs, are listed as well and can be assigned to
an orbit, but not changed.

```python
from luml_api import ConflictError, LumlClient
from luml_api._types import RelayKind, RelayStatus

# The API key comes from LUML_API_KEY. The orbit is the one a relay is
# assigned to below
luml = LumlClient(organization="My organization", orbit="Research")

RELAY_ID = "0199c455-21ee-74c6-b747-19a82f1a1e77"


def register_relay() -> str:
    created = luml.relays.create(
        label="eu",
        # Every session gets a hostname under this domain. It needs a
        # wildcard DNS record and certificate, and must not share a
        # registered domain with the LUML app
        base_domain="flows.example.net",
        # Where agents connect, through the TLS termination in front
        agent_url="wss://relay.example.net/connect",
    )
    # Shown only now: start the relay process with LUML_RELAY_TOKEN set to it
    print(f"token of relay {created.relay.id}: {created.token}")
    return created.relay.id


def assign_to_orbit(relay_id: str) -> None:
    # Changes the client's orbit. Sessions already started keep their relay
    orbit = luml.orbits.update(relay_id=relay_id)
    print(f"orbit {orbit.name} uses relay {relay_id}")


def check_relays() -> None:
    for relay in luml.relays.list():
        owner = "managed by LUML" if relay.kind == RelayKind.MANAGED else "own"
        state = "online" if relay.online else f"offline since {relay.last_seen_at}"
        print(f"{relay.label} ({owner}, {relay.status}): {state}, {relay.connected_agents} agents")


def find_by_label(label: str) -> str | None:
    relay = luml.relays.get(label)
    return relay.id if relay else None


def rotate_token(relay_id: str) -> None:
    # The previous token keeps working for a short overlap, so the relay can
    # be restarted with the new one without dropping its sessions
    rotated = luml.relays.rotate_token(relay_id)
    print(f"new token: {rotated.token}")


def take_out_of_service(relay_id: str) -> None:
    # A draining relay keeps serving its sessions but takes no new ones
    luml.relays.update(relay_id, status=RelayStatus.DRAINING)
    try:
        # Orbits assigned to the relay lose the assignment
        luml.relays.delete(relay_id)
    except ConflictError:
        print("The relay still has sessions that have not ended; delete it later")


def unassign_from_orbit() -> None:
    luml.orbits.update(clear_relay=True)


if __name__ == "__main__":
    relay_id = register_relay()
    assign_to_orbit(relay_id)
    check_relays()
    rotate_token(relay_id)
    take_out_of_service(relay_id)
```
