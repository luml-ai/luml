---
title: expose_flow.py
sidebar_position: 3
description: "Showing Flow next to a training job on the orbit's Flow page with `RelayedFlow`: as a block, across notebook cells, and for a Flow that is already running"
---

Show Flow next to a training job on the orbit's Flow page.

The main use of the relay. A job trains on a cluster node nobody can reach,
and logs its experiment with the SDK. `RelayedFlow` puts a Flow instance
next to it and exposes that instance through the orbit's relay, so the
experiment can be watched from the LUML app while it runs.

`RelayedFlow` comes from the SDK, which brings the relay along; install
both with `pip install "luml_sdk[flow]" lumlflow`.

It reads the API key from `LUML_API_KEY`. The flow gets a card on the
orbit's Flow page and is opened from there; only the user who exposed it sees
the card. Leaving the block removes the card and stops what was started.

The tracker and Flow must look at the same store. The tracker writes to
`./experiments` unless told otherwise and Flow reads `~/.luml/experiments`
unless told otherwise, so the examples name the store for both.

```python
import time

from luml.experiments.tracker import ExperimentTracker
from luml.flow import RelayedFlow, RelayedFlowError
from luml_api import LumlAPIError

ORGANIZATION = "My organization"
ORBIT = "Research"

STORE = "./experiments"


def train() -> None:
    # Stands in for the real training
    tracker = ExperimentTracker(f"sqlite://{STORE}")
    tracker.start_experiment(name="resnet_sweep")
    for step in range(100):
        tracker.log_dynamic("loss", 1.0 / (step + 1), step=step)
        time.sleep(5)
    tracker.end_experiment()


def expose_while_training() -> None:
    # Flow is started on port 5000 when nothing answers there, and stopped
    # again at the end of the block
    with RelayedFlow(organization=ORGANIZATION, orbit=ORBIT, store_path=STORE):
        train()


def expose_with_a_name() -> None:
    # A flow is named after the machine by default. A name of its own keeps
    # one card across reruns: a rerun under the same name replaces the flow
    with RelayedFlow("resnet-sweep", organization=ORGANIZATION, orbit=ORBIT, store_path=STORE):
        train()


def expose_from_a_notebook() -> RelayedFlow:
    # A block cannot span notebook cells: start in one cell, stop in another
    # with flow.stop()
    flow = RelayedFlow("notebook", organization=ORGANIZATION, orbit=ORBIT, store_path=STORE)
    app_url = flow.start()
    print(f"open the Flow page: {app_url}")
    return flow


def expose_a_running_flow(session_token: str) -> None:
    # `lumlflow ui` is already running on the port, on a store of its own. It
    # guards its API with a session token, the one in the launch URL it
    # printed; pass it on
    with RelayedFlow(
        organization=ORGANIZATION,
        orbit=ORBIT,
        port=5000,
        session_token=session_token,
    ):
        train()


def train_even_when_the_flow_cannot_start() -> None:
    # Exposing is a convenience: an orbit without a relay, a missing API key
    # or a taken port must not stop the training
    flow = RelayedFlow(organization=ORGANIZATION, orbit=ORBIT, store_path=STORE)
    try:
        flow.start()
    except (RelayedFlowError, LumlAPIError) as error:
        print(f"Training without a relayed flow: {error}")
    try:
        train()
    finally:
        # Harmless when the flow never started
        flow.stop()


if __name__ == "__main__":
    expose_while_training()
```
