import asyncio
import io
import json
import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from luml import save_experiment
from luml.experiments.tracker import ExperimentTracker
from lumlflow.flow.daemon import client, docs, mcp
from lumlflow.flow.daemon.api import Api
from lumlflow.flow.daemon.hub import FlowSession, Hub
from lumlflow.flow.errors import ServerError
from lumlflow.flow.store.models import AgentBegin, AgentEnd

from tests.helpers.daemon import (
    REPORT_CELL,
    SCORE_CELL,
    LocalDaemon,
    cell_files,
    make_workspace,
    no_git_words,
    ops_of,
    slice_of,
    source_of,
    transactions,
    write_cell,
)
from tests.helpers.metrics import revision2_experiment

SWEEP_CELL = """
class Score:
    \"\"\"The headline metric, swept.\"\"\"
    produces = {"summary": "asset"}

    def materialize(self, ctx):
        return {"summary": {"auc": 0.94}}
"""

Answers = dict[int, dict[str, Any]]


class Talk:
    def __init__(
        self, hub: Hub, api: Api, loop: asyncio.AbstractEventLoop, directory: Path
    ) -> None:
        self.hub = hub
        self.api = api
        self._loop = loop
        self.directory = directory

    def __call__(self, *messages: dict[str, Any]) -> Answers:
        written = "".join(json.dumps(message) + "\n" for message in messages)
        answered = io.StringIO()
        mcp.serve(io.StringIO(written), answered, directory=self.directory)
        return {
            int(answer["id"]): answer
            for answer in map(json.loads, answered.getvalue().splitlines())
        }

    def flow(self, name: str) -> FlowSession:
        return self.hub.session(name)

    def held(self, *, label: str | None = None) -> "Held":
        return Held(self.directory, label=label)


class Held:
    def __init__(self, root: Path, *, label: str | None = None) -> None:
        self.server = mcp.Server(root, label=label)
        self.answers: Answers = {}

    def __call__(self, *messages: dict[str, Any]) -> Answers:
        for message in messages:
            answer = self.server.dispatch(json.dumps(message))
            if answer is not None:
                self.answers[int(answer["id"])] = answer
        return self.answers

    def close(self) -> None:
        self.server.close()


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return make_workspace(tmp_path / "project", flows=())


class FakePresence:
    """Stands in for the presence thread: what it would announce, and when."""

    made: list["FakePresence"] = []

    def __init__(self, directory: Path, hello: dict[str, Any]) -> None:
        self.directory = directory
        self.hello = hello
        self.started = False
        self.closed = False
        self.traffic = 0
        FakePresence.made.append(self)

    def start(self) -> None:
        self.started = True

    def heard(self) -> None:
        self.traffic += 1

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def announced(monkeypatch: pytest.MonkeyPatch) -> list[FakePresence]:
    made: list[FakePresence] = []
    monkeypatch.setattr(FakePresence, "made", made)
    monkeypatch.setattr(mcp, "Presence", FakePresence)
    return made


@pytest.fixture
def talk(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    announced: list[FakePresence],
) -> Iterator[Talk]:
    loop = asyncio.new_event_loop()
    hub = Hub()
    api = Api(hub, directory=workspace)
    monkeypatch.setattr(
        client, "connect", lambda root, **kwargs: LocalDaemon(api, loop)
    )
    try:
        yield Talk(hub, api, loop, workspace)
    finally:
        loop.run_until_complete(hub.close())
        loop.close()


def test_the_mcp_only_loop_never_materializes_a_worktree(talk: Talk, workspace: Path):
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "score"}),
        tool(
            3, "edit-cell", {"slug": "score", "source": SWEEP_CELL, "intent": "sweep"}
        ),
        tool(4, "run", {"target": "score"}),
        tool(5, "asset-preview", {"target": "score.summary"}),
    )

    outcome = answered(answers, 4)
    preview = answered(answers, 5)
    live = talk.flow("churn")
    begun = ops_of(live, AgentBegin)[0]
    authors = {version.author for version in slice_of(live, "main").values()}
    ran = [
        entry.actor
        for entry in transactions(live)
        if any(op.op == "run_recorded" for op in entry.ops)
    ]

    assert outcome["executed"] == ["score"] and not outcome["failed"]
    assert preview["state"] == "synced"
    assert cell_files(workspace / "churn.flow") == []
    assert live.worktree.bound() is None
    assert authors == {begun.actor} and ran == [begun.actor]
    assert answered(answers, 2)["written_to_files"] is False


def test_run_tool_accepts_no_target_and_runs_the_lane(talk: Talk) -> None:
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "score"}),
        tool(3, "run"),
    )

    outcome = answered(answers, 3)
    assert outcome["targets"] == ["score"]
    assert outcome["executed"] == ["score"]


def test_a_consumer_added_before_its_producer_runs_on_a_lane_without_files(
    talk: Talk, workspace: Path
) -> None:
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "report", "source": REPORT_CELL, "intent": "r"}),
        tool(3, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "s"}),
        tool(4, "run", {"target": "report"}),
    )

    outcome = answered(answers, 4)
    assert [flag["code"] for flag in answered(answers, 2)["flags"]] == ["dangling_ref"]
    assert (outcome["failed"], outcome["executed"]) == (None, ["score", "report"])
    assert cell_files(workspace / "churn.flow") == []


def test_the_session_is_named_after_the_client_and_ends_when_it_hangs_up(talk: Talk):
    talk(
        hello(name="claude"),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "score"}),
    )

    live = talk.flow("churn")
    begun = ops_of(live, AgentBegin)
    ended = ops_of(live, AgentEnd)

    assert [op.label for op in begun] == ["claude"]
    assert "worktree" not in begun[0].model_dump()
    assert [op.actor for op in ended] == [begun[0].actor]


def test_a_session_registers_once_and_never_takes_the_files(
    talk: Talk, workspace: Path
):
    live = checked_out(talk, "churn", branch="sweep")
    session = talk.held()

    session(hello(name="claude"), tool(1, "context", {}))
    reading = live.store.index.agent_sessions()
    answers = session(
        tool(2, "edit-cell", {"slug": "score", "source": SWEEP_CELL, "intent": "sweep"})
    )
    working = live.store.index.agent_sessions()
    actor = working[0].actor
    session.close()
    afterwards = live.store.index.agent_sessions()

    assert [registered.label for registered in reading] == ["claude"]
    assert [registered.label for registered in working] == ["claude"]
    assert len(ops_of(live, AgentBegin)) == 1
    assert answered(answers, 2)["written_to_files"] is True
    assert "0.94" in source_of(workspace / "churn.flow", "score")
    assert afterwards == []
    assert [op.actor for op in ops_of(live, AgentEnd)] == [actor]


def test_a_flow_with_no_files_still_has_one_plain_registration(
    talk: Talk,
):
    session = talk.held()

    session(
        hello(name="claude"),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "score"}),
        tool(3, "run", {"target": "score"}),
    )
    live = talk.flow("churn")
    registered = live.store.index.agent_sessions()
    session.close()

    assert len(registered) == 1
    assert all("worktree" not in op.model_dump() for op in ops_of(live, AgentBegin))


def test_the_label_a_configuration_gave_wins_over_environment_and_client_name(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUMLFLOW_ACTOR", "from-environment")
    session = talk.held(label="pair-1")

    session(hello(name="Claude Code"), tool(1, "init-flow", {"name": "churn"}))
    session(tool(2, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "s"}))
    live = talk.flow("churn")
    session.close()

    assert [op.label for op in ops_of(live, AgentBegin)] == ["pair-1"]
    assert {version.author for version in slice_of(live, "main").values()} == {
        ops_of(live, AgentBegin)[0].actor
    }


def test_environment_then_registry_id_precede_the_raw_mcp_client_name(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    explicit = talk.held()
    monkeypatch.setenv("LUMLFLOW_ACTOR", "named-shell")
    explicit(
        hello(name="Claude Code"),
        tool(1, "init-flow", {"name": "explicit"}),
        tool(2, "context", {"flow": "explicit"}),
    )
    explicit.close()

    monkeypatch.delenv("LUMLFLOW_ACTOR")
    matched = talk.held()
    matched(
        hello(name="Claude Code"),
        tool(1, "init-flow", {"name": "matched"}),
        tool(2, "context", {"flow": "matched"}),
    )
    matched.close()

    assert [op.label for op in ops_of(talk.flow("explicit"), AgentBegin)] == [
        "named-shell"
    ]
    assert [op.label for op in ops_of(talk.flow("matched"), AgentBegin)] == [
        "claude-code"
    ]


def test_use_lane_moves_this_session_and_leaves_the_files_alone(
    talk: Talk, workspace: Path
):
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "score"}),
        tool(3, "new-lane", {"name": "sweep", "intent": "try a higher lr"}),
        tool(4, "use-lane", {"lane": "sweep"}),
        tool(
            5, "edit-cell", {"slug": "score", "source": SWEEP_CELL, "intent": "sweep"}
        ),
        tool(6, "context", {}),
        tool(7, "context", {"lane": "main"}),
    )

    live = talk.flow("churn")
    definitions = {
        branch: slice_of(live, branch)["score"].definition_hash
        for branch in ("main", "sweep")
    }

    assert answered(answers, 4) == {
        "flow": "churn",
        "branch": "sweep",
        "projected": None,
    }
    assert answered(answers, 5)["branch"] == "sweep"
    assert answered(answers, 6)["branch"] == "sweep"
    assert answered(answers, 7)["branch"] == "main"
    assert definitions["main"] != definitions["sweep"]
    assert live.worktree.bound() is None
    assert cell_files(workspace / "churn.flow") == []


def test_checkpoint_marks_the_sessions_lane_and_refuses_bad_requests(
    talk: Talk,
) -> None:
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-lane", {"name": "sweep", "intent": "trying a sweep"}),
        tool(3, "use-lane", {"lane": "sweep"}),
        tool(4, "checkpoint", {"intent": "baseline"}),
        tool(5, "context", {}),
        tool(6, "context", {"lane": "main"}),
        tool(7, "checkpoint", {}),
        tool(8, "checkpoint", {"lane": "nowhere", "intent": "x"}),
        tool(9, "context", {}),
    )

    marked = answered(answers, 4)
    sweep_context = answered(answers, 5)
    main_context = answered(answers, 6)

    assert marked["branch"] == "sweep"
    assert isinstance(marked["step"], int)
    assert marked["intent"] == "baseline"
    assert sweep_context["checkpoint"]["step"] == marked["step"]
    assert sweep_context["checkpoint"]["mark"] == "baseline"
    assert sweep_context["recent"][0]["step"] == marked["step"]
    assert main_context["checkpoint"] is None
    assert "`intent`" in failed(answers, 7)
    assert "nowhere" in failed(answers, 8)
    assert answered(answers, 9)["branch"] == "sweep"


def test_a_session_starts_where_the_files_are_and_use_lane_leaves_them_there(
    talk: Talk, workspace: Path
):
    live = checked_out(talk, "churn", branch="sweep")

    answers = talk(
        hello(),
        tool(1, "context", {}),
        tool(2, "use-lane", {"lane": "main"}),
        tool(
            3, "edit-cell", {"slug": "score", "source": SWEEP_CELL, "intent": "sweep"}
        ),
        tool(4, "context", {}),
    )

    versions = {branch: slice_of(live, branch)["score"] for branch in ("main", "sweep")}
    bound = live.worktree.bound()

    assert answered(answers, 1)["branch"] == "sweep"
    assert answered(answers, 2) == {
        "flow": "churn",
        "branch": "main",
        "projected": None,
    }
    assert answered(answers, 3)["written_to_files"] is False
    assert answered(answers, 4)["branch"] == "main"
    assert versions["main"].definition_hash != versions["sweep"].definition_hash
    assert bound is not None and bound.name == "sweep"
    assert source_of(workspace / "churn.flow", "score") == live.store.objects.get(
        versions["sweep"].raw_source_ref
    ).decode("utf-8")


def test_a_registration_that_never_landed_ends_nobody(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
):
    live = checked_out(talk, "churn", branch="sweep")
    live.store.commit(
        [AgentBegin(actor="claude-code", label="claude")],
        intent="claude started working",
        actor="claude-code",
    )

    async def refused(params: dict[str, Any]) -> Any:
        raise ServerError("lumlflow dropped `agent.begin`")

    monkeypatch.setitem(talk.api.methods, "agent.begin", refused)
    answers = talk(hello(), tool(1, "context", {}))

    registered = live.store.index.agent_sessions()

    assert "agent.begin" in failed(answers, 1)
    assert [session.actor for session in registered] == ["claude-code"]
    assert ops_of(live, AgentEnd) == []


def test_a_named_branch_that_is_not_there_fails_the_tool_not_the_session(
    talk: Talk,
):
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "use-lane", {"lane": "sweep"}),
        tool(3, "run", {"target": "nowhere"}),
        tool(4, "status", {}),
    )

    refused = failed(answers, 2)

    assert "sweep" in refused and "main" in refused
    assert "nowhere" in failed(answers, 3)
    assert answered(answers, 4)["flows"][0]["flow"] == "churn"


def test_two_same_named_flows_stay_distinct_in_one_mcp_session(
    talk: Talk, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = make_workspace(workspace / "a", flows=("sales",)) / "sales.flow"
    second = make_workspace(workspace / "b", flows=("sales",)) / "sales.flow"
    addressed: list[str] = []
    context = talk.api.methods["context"]

    async def record_path(params: dict[str, Any]) -> Any:
        addressed.append(str(params.get("flow")))
        return await context(params)

    monkeypatch.setitem(talk.api.methods, "context", record_path)

    answers = talk(
        hello(),
        tool(1, "context", {"flow": str(first)}),
        tool(2, "context", {"flow": str(second)}),
        tool(3, "context", {"flow": str(first)}),
    )

    assert [answered(answers, request_id)["flow"] for request_id in (1, 2, 3)] == [
        "sales",
        "sales",
        "sales",
    ]
    assert addressed == [str(first), str(second), str(first)]
    assert talk.hub.session(str(first)) is not talk.hub.session(str(second))


def test_a_bare_name_of_nested_flows_is_refused_with_a_path_hint_over_mcp(
    talk: Talk, workspace: Path
) -> None:
    make_workspace(workspace / "a", flows=("sales",))
    make_workspace(workspace / "b", flows=("sales",))

    answers = talk(hello(), tool(1, "context", {"flow": "sales"}))
    refusal = failed(answers, 1)

    assert "no flow called `sales`" in refusal
    assert "by its path, like `a/sales`" in refusal


def test_status_and_init_flow_take_an_optional_directory(
    talk: Talk, workspace: Path
) -> None:
    requested = make_workspace(workspace.parent / "requested", flows=("sales",))
    relative = requested.relative_to(workspace, walk_up=True)

    answers = talk(
        hello(),
        tool(1, "status", {"directory": str(relative)}),
        tool(2, "init-flow", {"name": "sweep", "directory": str(relative)}),
    )

    status = answered(answers, 1)
    created = answered(answers, 2)
    assert [flow["path"] for flow in status["flows"]] == [str(requested / "sales.flow")]
    assert created["path"] == str(requested / "sweep.flow")
    assert (requested / "sweep.flow").is_dir()


def test_a_tool_missing_an_argument_says_which_one(talk: Talk):
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "edit-cell", {"slug": "score", "intent": "fix it"}),
    )

    assert "`source`" in failed(answers, 2)


def test_move_cell_places_a_cell_and_returns_its_order(talk: Talk) -> None:
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "first", "intent": "first"}),
        tool(3, "new-cell", {"slug": "last", "intent": "last"}),
        tool(4, "new-cell", {"slug": "moved", "intent": "moved"}),
        tool(5, "move-cell", {"slug": "moved", "before": "last"}),
    )

    moved = answered(answers, 5)
    live = talk.flow("churn")
    moved_uid = slice_of(live, "main")["moved"].uid

    assert moved["slug"] == "moved"
    assert moved["uid"] == moved_uid
    main_id = live.store.branches.get("main").branch_id
    assert live.store.index.orders(main_id)[moved_uid] == moved["order"]
    # flow.yaml mirrors the root lane, so the move shows there too.
    assert live.store.manifest.order is not None
    assert live.store.manifest.order[moved_uid] == moved["order"]


def test_new_cell_all_outputs_wires_every_producer_output(talk: Talk) -> None:
    producer = """
class Train:
    produces = {"model": "model", "run": "experiment"}
"""
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "train", "source": producer, "intent": "train"}),
        tool(
            3,
            "new-cell",
            {
                "slug": "report",
                "after": "train",
                "all_outputs": True,
                "intent": "report",
            },
        ),
    )

    assert answered(answers, 3)["slug"] == "report"
    live = talk.flow("churn")
    version = slice_of(live, "main")["report"]
    report = live.store.objects.get(version.raw_source_ref).decode("utf-8")
    assert 'consumes = {"model": "train.model", "run": "train.run"}' in report
    assert "def materialize(self, ctx, model, run):" in report


def test_resources_serve_the_guide_and_flow_data_and_refuse_removed_focus(
    talk: Talk, workspace: Path
):
    address = quote(str(workspace / "churn.flow"), safe="")
    root = f"flow://{address}"
    answers = talk(
        hello(),
        tool(1, "init-flow", {"name": "churn"}),
        tool(2, "new-cell", {"slug": "score", "source": SCORE_CELL, "intent": "score"}),
        tool(3, "run", {"target": "score"}),
        request(4, "resources/list"),
        request(5, "resources/read", {"uri": f"{root}/manifest"}),
        request(6, "resources/read", {"uri": f"{root}/cells/score"}),
        request(7, "resources/read", {"uri": f"{root}/previews/score.summary"}),
        request(8, "resources/read", {"uri": "session://focus"}),
        request(9, "resources/read", {"uri": "flow://churn/cells/nowhere"}),
        request(10, "resources/read", {"uri": "lumlflow://guide"}),
    )

    listed = {resource["uri"] for resource in answers[4]["result"]["resources"]}
    manifest = read(answers, 5)
    source = answers[6]["result"]["contents"][0]
    preview = read(answers, 7)
    guide = answers[10]["result"]["contents"][0]

    assert listed == {
        "lumlflow://guide",
        f"{root}/manifest",
        f"{root}/cells/score",
        f"{root}/previews/score.summary",
    }
    assert [cell["slug"] for cell in manifest["cells"]] == ["score"]
    assert source["mimeType"] == "text/x-python"
    assert "class Score" in source["text"]
    assert preview["kind"] == "metric" and preview["preview"]["blocks"]
    assert guide == {
        "uri": "lumlflow://guide",
        "mimeType": "text/markdown",
        "text": docs.CHEATSHEET,
    }
    assert answers[8]["error"]["code"] == mcp.RESOURCE_NOT_FOUND
    assert answers[9]["error"]["code"] == mcp.RESOURCE_NOT_FOUND
    assert "nowhere" in answers[9]["error"]["message"]


def test_a_cell_resource_reads_back_under_a_name_that_needs_escaping(
    talk: Talk, workspace: Path
):
    talk(hello(), tool(1, "init-flow", {"name": "churn"}))
    write_cell(workspace / "churn.flow", "score #1", SCORE_CELL)
    answers = talk(hello(), request(3, "resources/list"))
    listed = [
        resource["uri"]
        for resource in answers[3]["result"]["resources"]
        if "/cells/" in resource["uri"]
    ]
    read_back = talk(hello(), request(4, "resources/read", {"uri": listed[0]}))

    assert "#" not in listed[0]
    assert "class Score" in read_back[4]["result"]["contents"][0]["text"]


def test_inspect_reads_a_workspace_archive_without_opening_a_notebook(
    talk: Talk, workspace: Path
) -> None:
    tracker = ExperimentTracker(f"sqlite://{workspace / 'tracker'}")
    experiment = tracker.start_experiment(name="run-42")
    tracker.end_experiment(experiment)
    path = workspace / "run-42.luml"
    ref = save_experiment(tracker, experiment, output_path=str(path))
    answers = talk(hello(), tool(1, "file-inspect", {"path": str(path)}))
    inspected = answered(answers, 1)
    assert inspected["kind"] == "experiment"
    assert inspected["manifest"]["name"] == ref.get_manifest().name
    assert {entry["name"] for entry in inspected["files"]} == set(ref.list_files())
    assert talk.hub.opened() == []


def test_experiment_tools_are_read_only_and_documented(talk: Talk):
    answers = talk(hello(), request(1, "tools/list"))
    tools = {entry["name"]: entry for entry in answers[1]["result"]["tools"]}
    for kind in ("catalog", "metric", "media", "distribution"):
        name = f"experiment-{kind}"
        assert tools[name]["annotations"]["readOnlyHint"]
        schema = tools[name]["inputSchema"]
        required = ["experiment_id"] if kind == "catalog" else ["experiment_id", "key"]
        assert schema["required"] == required
        assert "layout" not in schema["properties"]
        assert f"`{name}`" in docs.CHEATSHEET


def test_experiment_tools_read_logged_panels_without_a_notebook(talk: Talk):
    tracker = ExperimentTracker(
        f"sqlite://{talk.hub.tracker.store_path}", system_metrics=False
    )
    experiment_id = tracker.start_experiment(name="training")
    tracker.log_dynamic("train/loss", 2.5, step=0)
    tracker.log_dynamic("train/loss", float("inf"), step=750)
    tracker.log_dynamic("system/memory_gb", 3.25, step=4)
    tracker.log_distribution("weights/head", [1, 2, float("nan"), -float("inf")], 750)
    tracker.log_distribution("weights/head", [float("nan")], 800)
    tracker.log_image("samples", b"first", 300, item="a")
    tracker.log_image("samples", b"second", 300, item="b")
    tracker.log_audio("speech", b"audio", 300)
    tracker.log_video("clips", b"video", 300)
    local = talk.directory / "checkpoint.pt"
    local.write_bytes(b"checkpoint")
    tracker.log_checkpoint(local, 750)
    tracker.log_checkpoint("s3://bucket/model.pt", 800)
    tracker.end_experiment(experiment_id)
    local.unlink()
    layout = {"hidden": ["train/loss"], "pinned": ["private-name"]}
    tracker.set_experiment_layout(experiment_id, layout)

    run = {"experiment_id": experiment_id}
    samples = run | {"key": "samples"}
    answers = talk(
        hello(),
        tool(1, "experiment-catalog", run),
        tool(2, "experiment-metric", run | {"key": "train/loss"}),
        tool(3, "experiment-metric", run | {"key": "system/memory_gb"}),
        tool(4, "experiment-distribution", run | {"key": "weights/head"}),
        tool(5, "experiment-media", samples),
        tool(6, "experiment-media", samples | {"start_step": 400, "end_step": 400}),
        tool(7, "experiment-media", run | {"key": "speech"}),
        tool(8, "experiment-media", run | {"key": "clips"}),
        tool(
            9, "experiment-distribution", run | {"key": "weights/head", "end_step": 750}
        ),
    )

    catalog = answered(answers, 1)
    assert catalog["metrics"] == ["train/loss", "system/memory_gb"]
    assert catalog["distributions"] == ["weights/head"]
    assert catalog["media"] == [
        {"key": "samples", "kind": "image"},
        {"key": "speech", "kind": "audio"},
        {"key": "clips", "kind": "video"},
    ]
    missing, remote = catalog["checkpoints"]
    assert (missing["step"], missing["path"], missing["size"]) == (750, str(local), 10)
    assert missing["exists"] is False
    assert remote["path"] == "s3://bucket/model.pt"
    assert remote["exists"] is None
    points = answered(answers, 2)["points"]
    assert [(p["step"], p["value"]) for p in points] == [(0, 2.5), (750, "Infinity")]
    (system,) = answered(answers, 3)["points"]
    assert system["value"] == 3.25 and system["logged_ms"] > 0
    first, last = answered(answers, 4)["points"]
    assert (first["step"], first["min"], first["max"]) == (750, 1, 2)
    assert sum(first["counts"]) == 2
    assert first["nan_count"] == first["inf_count"] == 1
    assert last["min"] is last["max"] is None
    assert answered(answers, 9)["points"] == [first]
    items = answered(answers, 5)["items"]
    assert [(i["step"], i["item"]) for i in items] == [(300, "a"), (300, "b")]
    assert answered(answers, 6)["items"] == []
    items += answered(answers, 7)["items"] + answered(answers, 8)["items"]
    assert [Path(i["file_path"]).read_bytes() for i in items] == [
        b"first",
        b"second",
        b"audio",
        b"video",
    ]
    assert all(
        set(i) == {"step", "item", "size", "logged_ms", "file_path"} for i in items
    )
    assert "private-name" not in json.dumps(answers)
    assert tracker.get_experiment_layout(experiment_id) == layout
    assert talk.hub.opened() == []


@pytest.mark.parametrize("revision", [0, 2])
@pytest.mark.parametrize("journal_mode", ["wal", "delete"])
def test_experiment_tools_preserve_legacy_databases(
    talk: Talk, revision: int, journal_mode: str
):
    experiment_id, path = revision2_experiment(
        talk.hub.tracker.store_path, "m", [(0, 1.0), (3, 0.5)], revision=revision
    )
    with closing(sqlite3.connect(path)) as conn:
        mode = conn.execute(f"PRAGMA journal_mode = {journal_mode}").fetchone()
        assert mode == (journal_mode,)
    before = path.read_bytes()
    run = {"experiment_id": experiment_id}
    answers = talk(
        hello(),
        tool(1, "experiment-catalog", run),
        tool(
            2, "experiment-metric", run | {"key": "m", "start_step": 3, "end_step": 3}
        ),
    )
    catalog = answered(answers, 1)
    assert catalog["metrics"] == ["m"]
    assert catalog["media"] == catalog["distributions"] == catalog["checkpoints"] == []
    assert answered(answers, 2)["points"] == [
        {"step": 3, "value": 0.5, "logged_ms": 1767323045000}
    ]
    assert path.read_bytes() == before
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone() == (journal_mode,)


def test_experiment_read_errors_stay_with_the_tool(talk: Talk):
    experiment_id = talk.hub.tracker.start_experiment(name="test")
    talk.hub.tracker.log_image("images", b"sample", step=1)
    talk.hub.tracker.end_experiment(experiment_id)
    (item,) = talk.hub.tracker.get_media_items(experiment_id, "images")
    root = talk.hub.tracker.store_path / experiment_id / "attachments"
    (root / item.file_path).unlink()
    args = {"experiment_id": experiment_id, "key": "missing"}
    answers = talk(
        hello(),
        tool(1, "experiment-catalog", {"experiment_id": "deleted"}),
        tool(2, "experiment-metric", {"experiment_id": experiment_id}),
        tool(3, "experiment-media", args | {"key": []}),
        tool(4, "experiment-distribution", args | {"start_step": True}),
        tool(5, "experiment-metric", args | {"start_step": 8, "end_step": 7}),
        tool(6, "experiment-media", args | {"key": "images"}),
        tool(7, "experiment-metric", args),
    )
    assert "not found" in failed(answers, 1)
    assert "key" in failed(answers, 2)
    assert "key" in failed(answers, 3)
    assert "start_step" in failed(answers, 4)
    assert "end_step" in failed(answers, 5)
    assert "Attachment not found" in failed(answers, 6)
    assert answered(answers, 7)["points"] == []


def test_the_handshake_answers_in_the_version_the_client_asked_for(talk: Talk):
    answers = talk(
        hello(request_id=1, version="2024-11-05"),
        hello(request_id=2, version="1999-01-01"),
        request(3, "tools/list"),
        request(4, "nonsense/method"),
    )

    old = answers[1]["result"]
    unknown = answers[2]["result"]
    tools = {tool["name"]: tool for tool in answers[3]["result"]["tools"]}

    assert old["protocolVersion"] == "2024-11-05"
    assert unknown["protocolVersion"] == mcp.PROTOCOL_VERSION
    assert old["capabilities"] == {"tools": {}, "resources": {}}
    assert set(tools) == {tool.name for tool in mcp.TOOLS}
    assert tools["edit-cell"]["inputSchema"]["required"] == ["slug", "source", "intent"]
    assert "anchor" in tools["new-cell"]["inputSchema"]["properties"]
    assert "all_outputs" in tools["new-cell"]["inputSchema"]["properties"]
    assert tools["move-cell"]["inputSchema"]["required"] == ["slug"]
    assert {"before", "after"} <= set(tools["move-cell"]["inputSchema"]["properties"])
    assert "lane" in tools["run"]["inputSchema"]["properties"]
    assert "target" not in tools["run"]["inputSchema"].get("required", [])
    assert "directory" in tools["status"]["inputSchema"]["properties"]
    assert "directory" in tools["init-flow"]["inputSchema"]["properties"]
    checkpoint_schema = tools["checkpoint"]["inputSchema"]
    assert checkpoint_schema["required"] == ["intent"]
    assert {"lane", "flow", "step"} <= set(checkpoint_schema["properties"])
    assert "force" not in checkpoint_schema["properties"]
    assert next(tool for tool in mcp.TOOLS if tool.name == "checkpoint").writes is True
    assert answers[4]["error"]["code"] == mcp.METHOD_NOT_FOUND


def test_the_handshake_tells_an_agent_what_to_read_and_when_files_move(talk: Talk):
    instructions = talk(hello())[0]["result"]["instructions"]

    assert "`context` first" in instructions
    assert "`lumlflow://guide`" in instructions
    assert "checked-out lane" in instructions
    assert "written to `cells/` at once" in instructions
    assert all(verb in instructions for verb in ("lane use", "rewind", "adopt"))
    assert "Nothing here writes files" not in instructions


def test_only_conflict_resolution_tools_declare_force() -> None:
    tools_with_force = {
        tool.name for tool in mcp.TOOLS if "force" in tool.schema["properties"]
    }

    assert tools_with_force == {"adopt", "edit-cell"}


def test_a_notification_is_not_answered(talk: Talk):
    answers = talk(
        hello(),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        request(1, "ping"),
    )

    assert answers[1]["result"] == {}
    assert set(answers) == {0, 1}


def checked_out(talk: Talk, name: str, *, branch: str) -> FlowSession:
    live = talk._loop.run_until_complete(talk.hub.init_flow(talk.directory, name))
    live.worktree.checkout(actor="user")
    live.acceptance.accept_source(
        "score", SCORE_CELL, branch="main", actor="user", intent="scored", fresh=True
    )
    live.store.branches.fork(branch, from_branch="main", actor="user", intent="swept")
    live.worktree.checkout(branch, actor="user")
    return live


def test_the_handshake_announces_presence_and_registers_no_session(
    talk: Talk, workspace: Path, announced: list[FakePresence]
) -> None:
    answers = talk(hello(request_id=1, name="claude-code"))

    said = announced[0].hello
    assert answers[1]["result"]["serverInfo"]["name"] == "lumlflow"
    assert announced[0].started and announced[0].closed
    assert announced[0].directory == workspace.resolve()
    assert said == {
        "actor": f"claude-code-{os.getppid()}",
        "label": "claude-code",
        "harness": "claude-code",
        "client": "claude-code",
        "client_version": "1.0",
        "pid": os.getpid(),
        "ppid": os.getppid(),
        "cwd": str(workspace.resolve()),
        "started_at": said["started_at"],
    }
    assert isinstance(said["started_at"], int) and said["started_at"] > 0
    assert talk.hub.opened() == []


@pytest.mark.parametrize(
    ("client_name", "label"),
    [("claude-code", "claude-code"), ("codex-mcp-client", "codex")],
)
def test_presence_names_the_harness_the_client_belongs_to(
    talk: Talk, announced: list[FakePresence], client_name: str, label: str
) -> None:
    talk(hello(request_id=1, name=client_name))

    assert announced[0].hello["label"] == label
    assert announced[0].hello["harness"] == label
    assert announced[0].hello["actor"] == f"{label}-{os.getppid()}"


def test_presence_hears_of_every_request_after_the_handshake(
    talk: Talk, announced: list[FakePresence]
) -> None:
    talk(
        hello(request_id=1),
        request(2, "tools/list"),
        request(3, "ping"),
        request(4, "resources/list"),
    )

    assert announced[0].traffic == 3


class FakeLink:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self.calls.append((method, dict(params or {})))
        return {"ok": True}

    def closed_within(self, timeout: float) -> bool:
        time.sleep(min(timeout, 0.01))
        return self.closed

    def close(self) -> None:
        self.closed = True


def _until(condition: Any, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


def test_presence_refreshes_only_after_traffic_and_at_most_once_a_period(
    workspace: Path,
) -> None:
    link = FakeLink()
    presence = mcp.Presence(
        workspace, {"actor": "a"}, connect=lambda *_, **__: link, refresh_s=0.3
    )
    presence.start()
    try:
        assert _until(lambda: len(link.calls) == 1)
        time.sleep(0.5)
        quiet = len(link.calls)
        for _ in range(50):
            presence.heard()
        assert _until(lambda: len(link.calls) == 2)
        time.sleep(0.5)
        settled = len(link.calls)
    finally:
        presence.close()

    assert quiet == 1
    assert settled == 2
    assert {method for method, _ in link.calls} == {"agent.hello"}
    assert all(params == {"actor": "a"} for _, params in link.calls)


def test_presence_never_starts_a_daemon_and_outlasts_refusals(
    workspace: Path,
) -> None:
    link = FakeLink()
    asked: list[dict[str, Any]] = []
    refusals = [
        ServerError("the lumlflow daemon is not running"),
        ServerError("the running lumlflow daemon is version `0.0.1`"),
    ]

    def connect(directory: Path, **kwargs: Any) -> FakeLink:
        asked.append(kwargs)
        if refusals:
            raise refusals.pop(0)
        return link

    presence = mcp.Presence(
        workspace, {"actor": "a"}, connect=connect, retry_s=0.01, retry_cap_s=0.02
    )
    presence.start()
    try:
        assert _until(lambda: len(link.calls) == 1)
    finally:
        presence.close()

    assert len(asked) == 3
    assert all(kwargs == {"start": False} for kwargs in asked)


def test_presence_looks_again_when_the_daemon_goes_away(workspace: Path) -> None:
    links: list[FakeLink] = []

    def connect(directory: Path, **kwargs: Any) -> FakeLink:
        links.append(FakeLink())
        return links[-1]

    presence = mcp.Presence(workspace, {"actor": "a"}, connect=connect, retry_s=0.01)
    presence.start()
    try:
        assert _until(lambda: len(links) == 1 and len(links[0].calls) == 1)
        links[0].close()
        assert _until(lambda: len(links) == 2 and len(links[1].calls) == 1)
    finally:
        presence.close()


def test_closing_stops_presence_and_lets_go_of_its_connection(
    workspace: Path,
) -> None:
    link = FakeLink()
    presence = mcp.Presence(workspace, {"actor": "a"}, connect=lambda *_, **__: link)
    presence.start()
    assert _until(lambda: len(link.calls) == 1)

    presence.close()

    assert link.closed
    assert not any(
        thread.name == "lumlflow-presence" and thread.is_alive()
        for thread in threading.enumerate()
    )


def test_presence_says_nothing_on_stdout(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(directory: Path, **kwargs: Any) -> FakeLink:
        raise RuntimeError("anything at all")

    presence = mcp.Presence(workspace, {"actor": "a"}, connect=refuse, retry_s=0.01)
    presence.start()
    time.sleep(0.1)
    presence.close()

    assert capsys.readouterr().out == ""


def hello(
    *,
    request_id: int = 0,
    name: str = "claude",
    version: str = mcp.PROTOCOL_VERSION,
) -> dict[str, Any]:
    return request(
        request_id,
        "initialize",
        {
            "protocolVersion": version,
            "capabilities": {},
            "clientInfo": {"name": name, "version": "1.0"},
        },
    )


def tool(
    request_id: int, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    return request(
        request_id, "tools/call", {"name": name, "arguments": arguments or {}}
    )


def request(
    request_id: int, method: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        "params": params or {},
    }


def answered(answers: Answers, request_id: int) -> Any:
    body = answers[request_id]["result"]
    assert not body.get("isError"), body["content"][0]["text"]
    return json.loads(body["content"][0]["text"])


def failed(answers: Answers, request_id: int) -> str:
    body = answers[request_id]["result"]
    assert body.get("isError"), body
    return str(body["content"][0]["text"])


def read(answers: Answers, request_id: int) -> Any:
    return json.loads(answers[request_id]["result"]["contents"][0]["text"])


def test_no_listed_tool_teaches_the_vocabulary_git_owns():
    for tool in mcp.TOOLS:
        no_git_words(tool.name, f"the `{tool.name}` tool name")
        no_git_words(tool.describe, f"the `{tool.name}` description")
        for argument in tool.arguments:
            no_git_words(argument.name, f"`{tool.name}.{argument.name}`")
            no_git_words(argument.describe, f"`{tool.name}.{argument.name}` help")
    no_git_words(mcp.INSTRUCTIONS, "the server instructions")


def test_retired_tool_names_are_unknown_and_current_names_work(
    talk: Talk, workspace: Path
):
    make_workspace(workspace, flows=("churn",))
    answers = talk(
        hello(request_id=1),
        request(2, "tools/list"),
        tool(3, "fork", {"name": "sweep", "intent": "removed"}),
        tool(4, "switch", {"lane": "sweep"}),
        tool(5, "new-variant", {"name": "second", "intent": "removed"}),
        tool(6, "use-variant", {"lane": "second"}),
        tool(7, "new-lane", {"name": "sweep", "intent": "current spelling"}),
        tool(8, "use-lane", {"lane": "sweep"}),
    )

    listed = {entry["name"] for entry in answers[2]["result"]["tools"]}
    assert {"new-lane", "use-lane"} <= listed
    assert not {"fork", "switch", "new-variant", "use-variant"} & listed
    for request_id in range(3, 7):
        assert answers[request_id]["error"]["code"] == mcp.METHOD_NOT_FOUND
        assert "no tool" in answers[request_id]["error"]["message"]
    assert answered(answers, 7)["branch"] == "sweep"
    assert answered(answers, 8)["branch"] == "sweep"


def test_retired_variant_arguments_are_not_lane_aliases(
    talk: Talk, workspace: Path
) -> None:
    make_workspace(workspace, flows=("churn",))
    answers = talk(
        hello(request_id=1),
        tool(2, "new-lane", {"name": "sweep", "intent": "current spelling"}),
        tool(3, "use-lane", {"variant": "sweep"}),
        tool(4, "context", {"variant": "sweep"}),
        tool(
            5,
            "new-lane",
            {"name": "second", "from_variant": "sweep", "intent": "no alias"},
        ),
        tool(6, "diff", {"variants": ["main", "sweep"]}),
    )

    assert "`lane`" in failed(answers, 3)
    assert answered(answers, 4)["branch"] == "main"
    assert answered(answers, 5)["from_branch"] == "main"
    assert "`lanes`" in failed(answers, 6)


def test_file_inspect_returns_weights_and_only_includes_graph_on_request(
    talk: Talk, workspace: Path
) -> None:
    from luml.integrations.sklearn.packaging._template import SKlearnPyFunc
    from luml.utils.packaging import PyfuncBuilder

    path = workspace / "model.luml"
    builder = PyfuncBuilder(SKlearnPyFunc, model_name="Predictor")
    builder.set_producer_info(name="luml.ai", version="1", tags=[])
    summary = {
        "layers": [
            {
                "name": "weight",
                "shape": [2],
                "parameters": 2,
                "mean": 0,
                "std": 1,
                "min": -1,
                "max": 1,
                "counts": [1, 1],
            }
        ]
    }
    builder.add_metadata(
        "luml.ai::weights_summary:v1",
        {},
        files={"weights_summary.json": json.dumps(summary)},
    )
    graph = {
        "nodes": [
            {"id": "x", "type": "input"},
            {"id": "layer", "type": "Linear", "module": ""},
            {"id": "out", "type": "output"},
        ],
        "edges": [
            {"from": "x", "to": "layer", "shape": [1, 2]},
            {"from": "layer", "to": "out"},
        ],
    }
    builder.add_metadata(
        "luml.ai::model_graph:v1",
        {},
        files={"model_graph.json": json.dumps(graph)},
    )
    builder.save(str(path))
    args = {"path": str(path)}
    answers = talk(
        hello(),
        tool(1, "file-inspect", args),
        tool(2, "file-inspect", args | {"include_graph": False}),
        tool(3, "file-inspect", args | {"include_graph": True}),
    )
    for index in (1, 2):
        compact = answered(answers, index)
        assert compact["weights_summary"] == summary
        assert compact["model_graph_summary"] == {"nodes": 3, "edges": 2}
        assert "model_graph" not in compact
    full = answered(answers, 3)
    assert full["weights_summary"] == summary
    assert full["model_graph"] == graph
    assert "model_graph_summary" not in full
