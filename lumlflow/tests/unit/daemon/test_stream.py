import asyncio
from base64 import b64encode
from pathlib import Path
from typing import Any

import pytest
from lumlflow.flow.daemon.hub import Hub
from lumlflow.flow.daemon.stream import QUEUE_DEPTH, Streams, Subscription
from lumlflow.flow.store.models import Transaction

Frame = dict[str, Any]


def transaction(step: int, *, intent: str = "edited score") -> Transaction:
    return Transaction(
        step=step, ts="2026-01-01T00:00:00Z", actor="user", intent=intent, ops=[]
    )


def start(run_id: str, slug: str = "train") -> dict[str, Any]:
    return {"run_id": run_id, "slug": slug}


def log(run_id: str, seq: int, text: str, stream: str = "stdout") -> dict[str, Any]:
    return {
        "run_id": run_id,
        "seq": seq,
        "stream": stream,
        "bytes": b64encode(text.encode("utf-8")).decode("ascii"),
    }


async def frames(subscription: Subscription, count: int) -> list[Frame]:
    return [await asyncio.wait_for(subscription.next(), 5) for _ in range(count)]


async def quiet(subscription: Subscription) -> None:
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(subscription.next(), 0.05)


async def test_a_journal_subscriber_gets_the_flow_it_asked_for():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")

    streams.transaction("churn.flow", transaction(4))

    frame = await watching.next()
    assert frame["channel"] == "journal"
    assert (frame["type"], frame["step"]) == ("transaction", 4)
    assert frame["transaction"]["intent"] == "edited score"


async def test_two_flows_on_one_daemon_do_not_cross():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")
    watching.runs.add(("churn.flow", "run-1"))

    streams.transaction("churn.flow", transaction(2))
    streams.transaction("sweep.flow", transaction(1))
    streams.kernel("sweep.flow", "log", log("run-1", 0, "elsewhere"), step=1)

    frame = await watching.next()
    assert (frame["flow"], frame["step"]) == ("churn.flow", 2)
    await quiet(watching)


async def test_a_state_frame_reaches_only_the_flow_watching_it() -> None:
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")
    elsewhere = streams.subscribe()
    elsewhere.journals.add("sweep.flow")

    streams.state(
        "churn.flow",
        "order_changed",
        step=7,
        lane="main",
        cell="score",
    )

    assert await watching.next() == {
        "channel": "journal",
        "type": "state",
        "state": "order_changed",
        "flow": "churn.flow",
        "lane": "main",
        "cell": "score",
        "step": 7,
    }
    await quiet(elsewhere)


async def test_the_hub_stamps_state_without_journaling_it(tmp_path: Path) -> None:
    streams = Streams()
    hub = Hub(streams=streams)
    try:
        session = await hub.init_flow(tmp_path, "churn")
        watching = streams.subscribe()
        watching.journals.add(session.ref.address)
        journal_before = list(session.store.journal.replay())

        hub.push_state(session, "experiment_removed", lane="main", cell="evaluate")

        frame = await watching.next()
        assert frame["step"] == session.store.next_step - 1
        assert frame["state"] == "experiment_removed"
        assert list(session.store.journal.replay()) == journal_before
    finally:
        await hub.close()


async def test_a_state_frame_is_not_replayed_after_reconnect() -> None:
    streams = Streams()
    first = streams.subscribe()
    first.journals.add("churn.flow")
    streams.state("churn.flow", "refreshing", step=4, cell="score")
    assert (await first.next())["state"] == "refreshing"
    first.close()
    streams.state("churn.flow", "refreshing", step=5, cell="score")

    reconnected = streams.subscribe()
    reconnected.journals.add("churn.flow")

    await quiet(reconnected)


async def test_a_late_joiner_is_served_the_tail_of_a_run():
    streams = Streams()
    for seq, text in enumerate(("epoch 1\n", "epoch 2\n", "epoch 3\n")):
        streams.kernel("churn.flow", "log", log("run-1", seq, text), step=7)

    tail = streams.tail("churn.flow", "run-1")

    assert [frame["text"] for frame in tail] == ["epoch 1\n", "epoch 2\n", "epoch 3\n"]
    assert [frame["seq"] for frame in tail] == [0, 1, 2]
    assert {frame["run_id"] for frame in tail} == {"run-1"}


async def test_the_tail_is_bounded_and_keeps_the_end_of_the_run():
    streams = Streams(ring=3)
    for seq in range(10):
        streams.kernel("churn.flow", "log", log("run-1", seq, f"line {seq}\n"), step=1)

    assert [frame["seq"] for frame in streams.tail("churn.flow", "run-1")] == [7, 8, 9]


async def test_only_the_most_recent_runs_keep_a_tail():
    streams = Streams(runs=2)
    for number in range(3):
        streams.kernel("churn.flow", "log", log(f"run-{number}", 0, "x"), step=1)

    assert streams.tail("churn.flow", "run-0") == []
    assert [frame["text"] for frame in streams.tail("churn.flow", "run-2")] == ["x"]


async def test_a_live_watcher_gets_the_chunks_as_they_land():
    streams = Streams()
    watching = streams.subscribe()
    watching.runs.add(("churn.flow", "run-1"))

    streams.kernel("churn.flow", "log", log("run-1", 0, "\x1b[32mok\x1b[0m"), step=3)

    frame = await watching.next()
    assert (frame["channel"], frame["text"]) == ("logs", "\x1b[32mok\x1b[0m")
    assert (frame["stream"], frame["seq"]) == ("stdout", 0)


async def test_run_lifecycle_rides_channel_one_and_observations_do_not():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")

    started = {"run_id": "run-1", "slug": "score"}
    streams.kernel("churn.flow", "started", started, step=6)
    streams.kernel(
        "churn.flow",
        "preview",
        {"run_id": "run-1", "output": "summary", "preview_ref": "0" * 64},
        step=6,
    )
    streams.kernel(
        "churn.flow",
        "materialized",
        {"run_id": "run-1", "state": "succeeded", "cost_seconds": 0.5},
        step=6,
    )

    lifecycle = await frames(watching, 2)
    assert [frame["event"] for frame in lifecycle] == ["started", "materialized"]
    assert (lifecycle[0]["slug"], lifecycle[0]["step"]) == ("score", 6)
    assert lifecycle[1]["cost_seconds"] == 0.5
    assert "preview_ref" not in str(lifecycle)
    await quiet(watching)


async def test_the_kernel_process_state_reaches_the_flows_watchers():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")
    elsewhere = streams.subscribe()
    elsewhere.journals.add("sweep.flow")

    streams.kernel("churn.flow", "kernel_state", {"state": "running"}, step=9)
    streams.kernel("churn.flow", "kernel_state", {"state": "stopped"}, step=9)

    said = await frames(watching, 2)
    assert [frame["event"] for frame in said] == ["kernel_state", "kernel_state"]
    assert [frame["kernel"] for frame in said] == ["running", "stopped"]
    assert said[0]["type"] == "kernel"
    assert (said[0]["flow"], said[0]["step"]) == ("churn.flow", 9)
    await quiet(elsewhere)
    assert streams.running("churn.flow") == []


async def test_a_kernel_state_event_leaves_the_runs_in_flight_alone():
    streams = Streams()

    streams.kernel("churn.flow", "started", start("run-1"), step=3)
    streams.kernel("churn.flow", "kernel_state", {"state": "running"}, step=3)

    assert streams.running("churn.flow") == [
        {"run_id": "run-1", "slug": "train", "awaiting": 1}
    ]


async def test_a_stopped_kernel_fails_the_runs_it_was_executing():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")
    streams.kernel("churn.flow", "started", start("run-1"), step=3)
    streams.kernel("sweep.flow", "started", start("run-2"), step=3)
    await frames(watching, 1)

    streams.kernel("churn.flow", "kernel_state", {"state": "stopped"}, step=4)

    said = await frames(watching, 2)
    assert [frame["event"] for frame in said] == ["failed", "kernel_state"]
    assert (said[0]["run_id"], said[0]["slug"]) == ("run-1", "train")
    assert streams.running("churn.flow") == []
    assert [run["run_id"] for run in streams.running("sweep.flow")] == ["run-2"]
    await quiet(watching)


async def test_a_catch_up_longer_than_the_queue_still_arrives_whole():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")
    behind = QUEUE_DEPTH * 2

    watching.replay(
        streams.journal_frame("churn.flow", transaction(step))
        for step in range(1, behind + 1)
    )

    caught_up = await frames(watching, behind)
    assert [frame["step"] for frame in caught_up] == list(range(1, behind + 1))
    await quiet(watching)


async def test_what_lands_during_a_long_catch_up_follows_it():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")

    watching.replay(
        streams.journal_frame("churn.flow", transaction(step))
        for step in range(1, QUEUE_DEPTH + 1)
    )
    streams.transaction("churn.flow", transaction(QUEUE_DEPTH + 1))

    delivered = await frames(watching, QUEUE_DEPTH + 1)
    assert [frame["step"] for frame in delivered] == list(range(1, QUEUE_DEPTH + 2))


async def test_the_runs_in_flight_are_nameable_after_they_started():
    streams = Streams()

    streams.kernel("churn.flow", "started", start("run-1"), step=3)
    streams.kernel("sweep.flow", "started", start("run-2", "score"), step=1)

    assert streams.running("churn.flow") == [
        {"run_id": "run-1", "slug": "train", "awaiting": 1}
    ]

    streams.kernel("churn.flow", "materialized", {"run_id": "run-1"}, step=4)

    assert streams.running("churn.flow") == []
    assert streams.running("sweep.flow") == [
        {"run_id": "run-2", "slug": "score", "awaiting": 1}
    ]


async def test_a_run_that_failed_is_no_longer_in_flight():
    streams = Streams()
    streams.kernel("churn.flow", "started", start("run-1"), step=1)

    streams.kernel(
        "churn.flow", "failed", {"run_id": "run-1", "state": "failed"}, step=2
    )

    assert streams.running("churn.flow") == []


async def test_runs_whose_end_was_never_reported_do_not_pile_up():
    streams = Streams(runs=2)
    for number in range(3):
        streams.kernel(
            "churn.flow", "started", {"run_id": f"run-{number}"}, step=number
        )

    assert [entry["run_id"] for entry in streams.running("churn.flow")] == [
        "run-1",
        "run-2",
    ]


async def test_a_client_that_falls_behind_is_told_to_replay_rather_than_torn():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")

    for step in range(1, QUEUE_DEPTH + 3):
        streams.transaction("churn.flow", transaction(step))

    assert await watching.next() == {"channel": "journal", "type": "lagged"}

    streams.transaction("churn.flow", transaction(QUEUE_DEPTH + 3))
    assert (await watching.next())["step"] == QUEUE_DEPTH + 3


async def test_a_closed_subscription_stops_being_delivered_to():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")
    watching.close()

    streams.transaction("churn.flow", transaction(1))

    await quiet(watching)


async def test_an_agent_call_is_announced_and_remembered_until_it_ends() -> None:
    streams = Streams()
    subscription = streams.subscribe()
    subscription.journals.add("churn")

    streams.activity(
        "churn",
        actor="codex-1",
        label="Codex",
        tool="cells.edit",
        slug="train",
        phase="started",
        step=4,
    )
    assert streams.activities("churn") == [
        {"actor": "codex-1", "label": "Codex", "tool": "cells.edit", "slug": "train"}
    ]
    assert streams.active("churn", "codex-1") is not None
    assert streams.activities("sales") == []

    streams.activity(
        "churn",
        actor="codex-1",
        label="Codex",
        tool="cells.edit",
        slug="train",
        phase="ended",
        step=5,
    )
    assert streams.activities("churn") == []
    assert streams.active("churn", "codex-1") is None

    started, ended = await frames(subscription, 2)
    assert (started["type"], started["phase"], started["slug"]) == (
        "activity",
        "started",
        "train",
    )
    assert (ended["type"], ended["phase"], ended["step"]) == ("activity", "ended", 5)
    await quiet(subscription)


async def test_claims_are_announced_whole_and_kept_for_a_catch_up() -> None:
    streams = Streams()
    subscription = streams.subscribe()
    subscription.journals.add("churn")
    held = [{"actor": "codex-1", "label": "codex", "slug": "train"}]

    streams.claims("churn", held, step=3, idle_after_s=180.0)
    streams.claims("sales", [], step=1, idle_after_s=180.0)

    (frame,) = await frames(subscription, 1)
    assert (frame["type"], frame["claims"], frame["idle_after_s"]) == (
        "claims",
        held,
        180.0,
    )
    assert streams.claimed("churn") == held
    assert streams.claimed("other") == []
    await quiet(subscription)


async def test_presence_is_announced_only_to_the_notebooks_watchers() -> None:
    streams = Streams()
    churn = streams.subscribe()
    churn.journals.add("churn")
    sales = streams.subscribe()
    sales.journals.add("sales")
    agents = [{"actor": "claude-code-7", "label": "claude-code", "cwd": "."}]

    streams.presence("churn", agents, step=3)

    (frame,) = await frames(churn, 1)
    assert frame == {
        "channel": "journal",
        "type": "presence",
        "flow": "churn",
        "step": 3,
        "agents": agents,
    }
    await quiet(sales)


def _presence_record(cwd: Path, actor: str) -> dict[str, Any]:
    return {
        "actor": actor,
        "label": "claude-code",
        "harness": "claude-code",
        "client": "claude-code",
        "client_version": None,
        "pid": 11,
        "ppid": 7,
        "cwd": str(cwd),
        "started_at": 5,
    }


async def test_a_catch_up_and_a_change_carry_only_the_agents_working_there(
    tmp_path: Path,
) -> None:
    from lumlflow.flow.daemon import web
    from lumlflow.flow.daemon.api import Api

    from tests.helpers.daemon import make_workspace

    root = make_workspace(tmp_path / "project", flows=("churn",))
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (tmp_path / ".git").mkdir()  # `above-1` works at the root of the repository
    present = [
        _presence_record(root, "here-1"),
        _presence_record(outside, "there-1"),
        _presence_record(tmp_path, "above-1"),
    ]
    streams = Streams()
    hub = Hub(streams=streams)
    api = Api(hub, directory=root, present=lambda: present)
    try:
        watching = streams.subscribe()
        caught_up = (
            await web._subscribed(
                hub, api, streams, watching, {"subscribe": "journal", "flow": "churn"}
            )
        )[-1]
        present.pop(0)
        api.announce_presence()
        (changed,) = await frames(watching, 1)
    finally:
        await hub.close()

    assert caught_up["type"] == "caught_up"
    assert [
        (row["actor"], row["cwd"], row["harness_name"])
        for row in caught_up["present_agents"]
    ] == [("above-1", "..", "Claude Code"), ("here-1", ".", "Claude Code")]
    assert "elsewhere" not in str(caught_up)
    assert "elsewhere" not in str(changed)
    assert changed["type"] == "presence"
    assert [row["actor"] for row in changed["agents"]] == ["above-1"]


async def test_running_experiment_is_visible_live_and_on_reconnect():
    streams = Streams()
    watching = streams.subscribe()
    watching.journals.add("churn.flow")
    run = start("run-1")
    ref = {"experiment_id": "exp-1", "store": "/tracker"}
    streams.kernel("churn.flow", "started", run, step=3)
    streams.kernel("churn.flow", "experiment_started", {**run, **ref}, step=3)
    _, frame = await frames(watching, 2)
    assert frame["event"] == "experiment_started"
    assert frame["experiment_id"] == ref["experiment_id"]
    assert frame["store"] == ref["store"]
    assert streams.running("churn.flow") == [{**run, **ref, "awaiting": 1}]
    streams.kernel("churn.flow", "materialized", run, step=4)
    assert streams.running("churn.flow") == []
