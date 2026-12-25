from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from lumlflow_kernel.executor import NON_INTERACTIVE_HINT
from tests.helpers.kernel import (
    make_kernel,
    run,
    stored_log,
    stored_preview,
    stored_value,
)
from tests.helpers.models import STUB_MODEL

DEADLINE_S = 20.0


def test_a_declared_path_moves_into_the_store_and_scratch_does_not_survive(
    tmp_path: Path,
) -> None:
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            temporary = ctx.tempdir()
            checkpoints = temporary / "checkpoints"
            checkpoints.mkdir()
            weights = checkpoints / "epoch3.pt"
            weights.write_bytes(b"weights")
            return {"checkpoint": weights}
        """,
        produces={"checkpoint": "asset"},
    )

    assert record["state"] == "succeeded"
    assert record["outputs"]["checkpoint"]["kind"] == "file"
    assert record["outputs"]["checkpoint"]["filename"] == "epoch3.pt"
    assert stored_value(kernel, record, "checkpoint") == b"weights"
    scratch = kernel.flow_dir / ".lumlflow" / "kernel" / "scratch"
    assert list(scratch.iterdir()) == []


def test_relative_paths_live_in_the_flows_containing_directory(
    tmp_path: Path,
) -> None:
    kernel, _ = make_kernel(tmp_path)
    run(
        kernel,
        """
        def materialize(self, ctx):
            from pathlib import Path
            Path("checkpoints").mkdir()
            Path("checkpoints/epoch3.pt").write_bytes(b"weights")
            return {}
        """,
        run_id="first",
    )
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            from pathlib import Path
            return {"seen": Path("checkpoints/epoch3.pt").read_text()}
        """,
        run_id="second",
        produces={"seen": "asset"},
    )

    assert stored_value(kernel, record, "seen") == b"weights"


def test_a_path_the_cell_did_not_create_under_scratch_is_copied_not_eaten(tmp_path):
    kernel, _ = make_kernel(tmp_path, files={"data/raw.csv": "a,b\n1,2\n"})
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"source": ctx.workspace_dir / "data" / "raw.csv"}
        """,
        produces={"source": "asset"},
    )

    assert record["state"] == "succeeded"
    assert (kernel.workspace_dir / "data" / "raw.csv").read_text() == "a,b\n1,2\n"
    assert stored_value(kernel, record, "source") == b"a,b\n1,2\n"


def test_reaching_into_the_workspace_marks_the_run_external(tmp_path):
    kernel, link = make_kernel(tmp_path, files={"data/raw.csv": "a,b\n1,2\n"})
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"text": (ctx.workspace_dir / "data" / "raw.csv").read_text()}
        """,
        produces={"text": "asset"},
    )

    assert record["external"] is True
    assert record["identity_dependent"] is False
    assert link.named("external_access")


def test_reading_the_branch_makes_the_run_identity_dependent(tmp_path):
    kernel, link = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"where": f"ran on {ctx.branch} at step {ctx.step}"}
        """,
        produces={"where": "asset"},
        ctx_info={"branch": "exp/lr-sweep", "step": 12},
    )

    assert record["identity_dependent"] is True
    assert record["external"] is False
    assert stored_value(kernel, record, "where") == b"ran on exp/lr-sweep at step 12"
    assert link.named("identity_access")


def test_asking_for_input_fails_at_once_with_the_prompt_above_the_hint(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"answer": input("continue?")}
        """,
        produces={"answer": "asset"},
    )

    assert record["state"] == "failed"
    assert record["error"]["type"] == "EOFError"
    assert record["error"]["hint"] == NON_INTERACTIVE_HINT
    assert b"continue?" in stored_log(kernel, record)


def test_a_raising_cell_is_recorded_with_its_own_traceback(tmp_path):
    kernel, link = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            raise ValueError("no training data")
        """,
        slug="train_model",
        produces={"model": "model"},
    )

    assert record["state"] == "failed"
    assert record["error"]["type"] == "ValueError"
    assert record["error"]["message"] == "no training data"
    traceback = record["error"]["traceback"]
    assert "<cell train_model>" in traceback
    assert 'raise ValueError("no training data")' in traceback
    assert "executor.py" not in traceback
    assert link.names()[-1] == "failed"


def test_outputs_that_do_not_match_the_declaration_fail_in_words(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    missing = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"model": "m"}
        """,
        produces={"model": "model", "run": "asset"},
    )
    extra = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"model": "m", "notes": "n"}
        """,
        produces={"model": "model"},
    )
    bare = run(
        kernel,
        """
        def materialize(self, ctx):
            return "m"
        """,
        produces={"model": "model"},
    )

    assert "`run`" in missing["error"]["message"]
    assert "traceback" not in missing["error"]
    assert "`notes`" in extra["error"]["message"]
    assert "must return a dict" in bare["error"]["message"]


def test_an_unpersisted_output_keeps_a_preview_and_a_hash_nobody_can_reuse(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    declaration = {"probe": {"type": "asset", "persist": False}}
    first = run(kernel, _RETURNS_NOTE, produces=declaration, run_id="first")
    second = run(kernel, _RETURNS_NOTE, produces=declaration, run_id="second")

    output = first["outputs"]["probe"]
    assert output["persisted"] is False
    assert output["value_ref"] is None
    assert stored_preview(kernel, first, "probe")["blocks"]
    assert output["content_hash"] != second["outputs"]["probe"]["content_hash"]


def test_a_native_output_is_staged_exactly_like_an_inline_one(tmp_path):
    pass
    pytest.importorskip("luml.experiments.tracker")
    kernel, _ = make_kernel(tmp_path)

    record = run(
        kernel,
        f"""
        def materialize(self, ctx):
            ctx.tracker.log_params({{"lr": 3e-4}})
            ctx.tracker.log_metric("auc", 0.91)
            return {{
                "model": {STUB_MODEL},
                "data": "ROWS",
                "run": ctx.tracker.record,
                "notes": "read me",
            }}
        """,
        produces={
            "model": "model",
            "data": "dataset",
            "run": "experiment",
            "notes": "asset",
        },
    )

    outputs = record["outputs"]
    assert record["state"] == "succeeded"
    assert all(outputs[name]["persisted"] for name in outputs)
    assert all(outputs[name]["value_ref"] for name in outputs)
    assert all(stored_value(kernel, record, name) for name in outputs)
    assert outputs["run"]["kind"] == "experiment"
    assert stored_preview(kernel, record, "run")["blocks"] == [
        {"block": "markdown", "text": "**params**"},
        {"block": "kv", "entries": {"lr": 3e-4}},
        {"block": "markdown", "text": "**metrics**"},
        {"block": "kv", "entries": {"auc": 0.91}},
    ]


def test_inputs_arrive_under_their_declared_names(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    produced = run(
        kernel,
        """
        def materialize(self, ctx):
            return {"train": "TRAIN ROWS", "test": "TEST ROWS"}
        """,
        run_id="producer",
        produces={"train": "asset", "test": "asset"},
    )
    record = run(
        kernel,
        """
        def materialize(self, ctx, train, test):
            return {"joined": f"{train} then {test}"}
        """,
        run_id="consumer",
        produces={"joined": "asset"},
        inputs={
            "train": _input(produced, "train"),
            "test": _input(produced, "test"),
        },
    )

    assert stored_value(kernel, record, "joined") == b"TRAIN ROWS then TEST ROWS"


def test_an_input_whose_value_is_not_stored_says_which_cell_to_run(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx, train):
            return {"out": train}
        """,
        slug="holdout_eval",
        produces={"out": "asset"},
        inputs={"train": {"value_ref": "0" * 64, "kind": "note"}},
    )

    assert record["state"] == "failed"
    assert "`train`" in record["error"]["message"]
    assert "run the cell that produces it" in record["error"]["message"]


_UNPERSISTED = {"probe": {"type": "asset", "persist": False}}

_READS_PROBE = """
def materialize(self, ctx, probe):
    return {"seen": str(probe)}
"""

_WRITES_UNPERSISTED_FILE = """
def materialize(self, ctx):
    weights = ctx.tempdir() / "weights.bin"
    weights.write_bytes(b"WEIGHTS")
    return {"probe": weights}
"""

_READS_PROBE_FILE = """
def materialize(self, ctx, probe):
    return {"seen": probe.read_text()}
"""


def test_a_consumer_reads_an_unpersisted_output_from_the_kernels_memory(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    produced = run(kernel, _RETURNS_NOTE, produces=_UNPERSISTED, run_id="producer")
    record = run(
        kernel,
        _READS_PROBE,
        run_id="consumer",
        produces={"seen": "asset"},
        inputs={"probe": _unpersisted_input(produced, "probe")},
    )

    assert record["state"] == "succeeded", record.get("error")
    assert stored_value(kernel, record, "seen") == b"a note"
    assert produced["outputs"]["probe"]["value_ref"] is None
    assert produced["outputs"]["probe"]["persisted"] is False


def test_every_run_of_an_unpersisted_producer_stays_readable(tmp_path):
    """Two lanes running one producer interleave, so a consumer may ask for an
    earlier run's value after a later run made another."""
    kernel, _ = make_kernel(tmp_path)
    first = run(kernel, _RETURNS_NOTE, produces=_UNPERSISTED, run_id="first")
    run(
        kernel,
        """
        def materialize(self, ctx):
            return {"probe": "another note"}
        """,
        produces=_UNPERSISTED,
        run_id="second",
    )
    record = run(
        kernel,
        _READS_PROBE,
        run_id="consumer",
        produces={"seen": "asset"},
        inputs={"probe": _unpersisted_input(first, "probe")},
    )

    assert stored_value(kernel, record, "seen") == b"a note"


def test_an_unpersisted_value_a_previous_kernel_held_is_not_stored(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    produced = run(kernel, _RETURNS_NOTE, produces=_UNPERSISTED, run_id="producer")
    kernel.executor.close()
    restarted, _ = make_kernel(tmp_path)
    record = run(
        restarted,
        _READS_PROBE,
        slug="report",
        run_id="consumer",
        produces={"seen": "asset"},
        inputs={"probe": _unpersisted_input(produced, "probe")},
    )

    assert record["state"] == "failed"
    assert "`probe`, whose value is not stored" in record["error"]["message"]
    assert "run the cell that produces it" in record["error"]["message"]


def test_a_consumer_reads_an_unpersisted_file_after_the_scratch_is_gone(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    produced = run(
        kernel, _WRITES_UNPERSISTED_FILE, produces=_UNPERSISTED, run_id="producer"
    )
    record = run(
        kernel,
        _READS_PROBE_FILE,
        run_id="consumer",
        produces={"seen": "asset"},
        inputs={"probe": _unpersisted_input(produced, "probe")},
    )

    scratch = kernel.flow_dir / ".lumlflow" / "kernel" / "scratch"
    assert list(scratch.iterdir()) == []
    assert record["state"] == "succeeded", record.get("error")
    assert stored_value(kernel, record, "seen") == b"WEIGHTS"
    assert produced["outputs"]["probe"]["filename"] == "weights.bin"


def test_copies_of_unpersisted_files_go_when_the_kernel_stops(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    run(kernel, _WRITES_UNPERSISTED_FILE, produces=_UNPERSISTED, run_id="producer")
    copies = kernel.flow_dir / ".lumlflow" / "kernel" / "unpersisted"
    assert [path.name for path in copies.rglob("*") if path.is_file()] == [
        "weights.bin"
    ]

    kernel.executor.close()

    assert not copies.exists()


def test_copies_a_dead_kernel_left_behind_go_when_the_next_kernel_starts(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    run(kernel, _WRITES_UNPERSISTED_FILE, produces=_UNPERSISTED, run_id="producer")
    copies = kernel.flow_dir / ".lumlflow" / "kernel" / "unpersisted"
    assert copies.is_dir()

    make_kernel(tmp_path)

    assert not copies.exists()


def test_a_run_puts_back_the_environment_and_the_working_directory(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    before = Path.cwd()
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            import os, tempfile
            os.environ["LUMLFLOW_TEST_LEAK"] = "1"
            os.chdir(tempfile.gettempdir())
            return {}
        """,
    )

    assert record["state"] == "succeeded"
    assert "LUMLFLOW_TEST_LEAK" not in os.environ
    assert Path.cwd() == before


def test_a_tempdir_belongs_to_the_run_and_goes_with_it(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            scratch = ctx.tempdir()
            (scratch / "work.txt").write_text("interim")
            return {"where": str(scratch)}
        """,
        produces={"where": "asset"},
    )

    assert not Path(stored_value(kernel, record, "where").decode()).exists()


def test_cancelling_the_run_in_flight_records_it_as_cancelled(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    marker = tmp_path / "running"
    finished: list[dict] = []
    worker = threading.Thread(
        target=lambda: finished.append(
            run(
                kernel,
                _spins_until(marker, tmp_path / "never-arrives"),
                produces={"never": "asset"},
            )
        )
    )
    worker.start()
    try:
        _await(marker.exists)
        assert kernel.cancel({"run_id": "run1"}) == {"cancelled": True}
    finally:
        worker.join(timeout=DEADLINE_S)

    assert finished[0]["state"] == "cancelled"
    assert finished[0]["outputs"] == {}


def test_cancelling_a_run_that_is_not_in_flight_says_so(tmp_path):
    kernel, _ = make_kernel(tmp_path)

    assert kernel.cancel({"run_id": "nothing-running"}) == {"cancelled": False}


def test_a_cancel_arriving_after_the_cell_is_refused_and_the_record_survives(
    tmp_path, monkeypatch
):
    """A cancel is injected at the running thread's next bytecode, so it lands
    after the call that armed it. Once the cell has returned there is nothing
    left to interrupt, and one landing in the teardown would take the record
    the daemon is waiting for with it."""
    kernel, link = make_kernel(tmp_path)
    storing, release = threading.Event(), threading.Event()
    store_outputs = kernel.executor._store_outputs

    def blocks_until_released(*args):
        storing.set()
        release.wait(DEADLINE_S)
        return store_outputs(*args)

    monkeypatch.setattr(kernel.executor, "_store_outputs", blocks_until_released)
    finished: list[dict] = []
    worker = threading.Thread(
        target=lambda: finished.append(
            run(kernel, _RETURNS_NOTE, produces={"probe": "asset"})
        )
    )
    worker.start()
    try:
        assert storing.wait(DEADLINE_S)
        refused = kernel.cancel({"run_id": "run1"})
    finally:
        release.set()
        worker.join(timeout=DEADLINE_S)

    assert refused == {"cancelled": False}
    assert finished[0]["state"] == "succeeded"
    assert finished[0]["outputs"]["probe"]["kind"] == "note"
    assert link.names()[-1] == "materialized"


def test_a_cancel_landing_as_the_run_announces_its_start_records_it_as_cancelled(
    tmp_path, monkeypatch
):
    kernel, _ = make_kernel(tmp_path)
    emit = kernel.executor._emit
    refused: list[dict] = []

    def cancels_on_start(event: str, params: dict[str, Any]) -> None:
        emit(event, params)
        if event == "started":
            canceller = threading.Thread(
                target=lambda: refused.append(
                    kernel.cancel({"run_id": params["run_id"]})
                )
            )
            canceller.start()
            canceller.join(DEADLINE_S)

    monkeypatch.setattr(kernel.executor, "_emit", cancels_on_start)
    finished: list[dict] = []
    failures: list[BaseException] = []

    def runs() -> None:
        try:
            finished.append(run(kernel, _RETURNS_NOTE, produces={"probe": "asset"}))
        except BaseException as failure:
            failures.append(failure)

    worker = threading.Thread(target=runs)
    worker.start()
    worker.join(timeout=DEADLINE_S)

    assert refused == [{"cancelled": True}]
    assert failures == []
    assert finished[0]["state"] == "cancelled"
    assert finished[0]["outputs"] == {}


def test_a_run_that_prints_nothing_stores_no_log_artifact(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    record = run(kernel, "def materialize(self, ctx):\n    return {}")

    assert record["log_ref"] is None
    assert record["cost_seconds"] >= 0


def test_each_materialization_keeps_the_logs_of_its_own_run(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    body = """
        def materialize(self, ctx):
            import sys
            print(f"training on {ctx.branch}")
            print(f"3/3 epochs on {ctx.branch}", file=sys.stderr)
            return {}
        """
    first = run(kernel, body, run_id="first", ctx_info={"branch": "main", "step": 1})
    second = run(
        kernel, body, run_id="second", ctx_info={"branch": "exp/lr-sweep", "step": 2}
    )

    assert first["log_ref"] != second["log_ref"]
    assert sorted(stored_log(kernel, first).splitlines()) == [
        b"3/3 epochs on main",
        b"training on main",
    ]
    assert sorted(stored_log(kernel, second).splitlines()) == [
        b"3/3 epochs on exp/lr-sweep",
        b"training on exp/lr-sweep",
    ]


def test_the_events_narrate_the_run_in_order(tmp_path):
    kernel, link = make_kernel(tmp_path)
    run(kernel, _RETURNS_NOTE, produces={"probe": "asset"})

    assert link.names() == [
        "started",
        "kind_inferred",
        "preview",
        "materialized",
    ]


def test_two_runs_cannot_share_the_kernel(tmp_path):
    kernel, _ = make_kernel(tmp_path)
    marker, release = tmp_path / "running", tmp_path / "release"
    worker = threading.Thread(
        target=lambda: run(
            kernel,
            _spins_until(marker, release),
            run_id="first",
            produces={"never": "asset"},
        )
    )
    worker.start()
    try:
        _await(marker.exists)
        with pytest.raises(Exception, match="already running"):
            run(kernel, _RETURNS_NOTE, run_id="second")
    finally:
        release.write_text("go")
        worker.join(timeout=DEADLINE_S)


_RETURNS_NOTE = """
def materialize(self, ctx):
    return {"probe": "a note"}
"""


def _spins_until(marker: Path, release: Path) -> str:
    """A cell that announces itself, then loops in Python bytecode — where an
    injected cancel can land."""
    return f"""
def materialize(self, ctx):
    import pathlib, time
    pathlib.Path({str(marker)!r}).write_text("go")
    for _ in range(100_000):
        if pathlib.Path({str(release)!r}).exists():
            break
        time.sleep(0.001)
    return {{"never": "here"}}
"""


def _input(record: dict, output: str) -> dict:
    stored = record["outputs"][output]
    return {"value_ref": stored["value_ref"], "kind": stored["kind"]}


def _produce_rows(kernel, *, run_id: str = "producer", value=(1, 2, 3)) -> dict:
    record = run(
        kernel,
        f"""
        def materialize(self, ctx):
            return {{"rows": {list(value)!r}}}
        """,
        run_id=run_id,
        produces={"rows": "asset"},
    )
    return _input(record, "rows")


def _cached(kernel, spec: dict) -> object:
    return kernel.executor.value(spec["value_ref"], spec["kind"])


def _await(condition, timeout: float = DEADLINE_S) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("the run never got going")


def _unpersisted_input(record: dict[str, Any], output: str) -> dict[str, Any]:
    produced = record["outputs"][output]
    return {
        "value_ref": None,
        "unpersisted_ref": produced["content_hash"],
        "kind": produced["kind"],
    }


def test_experiment_preview_keeps_panel_references_in_logging_order(
    tmp_path, monkeypatch
):
    pytest.importorskip("luml.experiments.tracker")
    store = tmp_path / "tracker"
    monkeypatch.setenv("BACKEND_STORE_URI", str(store))
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            t = ctx.tracker
            t.log_metric("accuracy", 0.9)
            t.log_image("sample", b"first", step=0)
            t.log_metric("loss", 3)
            t.log_distribution("activations", [1, 2])
            t.log_audio("sound", b"sound")
            t.log_metric("loss", 1)
            t.log_video("clip", b"clip")
            t.log_image("sample", b"next", step=10000)
            return {"run": t.record}
        """,
        produces={"run": "experiment"},
    )
    assert record["state"] == "succeeded", record
    ref = {"experiment_id": record["experiment_id"], "store": str(store)}
    assert stored_preview(kernel, record, "run")["blocks"] == [
        {"block": "markdown", "text": "**metrics**"},
        {"block": "kv", "entries": {"accuracy": 0.9}},
        {"block": "media", "key": "sample", **ref},
        {"block": "markdown", "text": "**metrics**"},
        {
            "block": "series",
            "name": "loss",
            "points": [[0, 3], [1, 1]],
            "total_points": 2,
        },
        {"block": "distribution", "key": "activations", **ref},
        {"block": "media", "key": "sound", **ref},
        {"block": "media", "key": "clip", **ref},
    ]


def test_model_distributions_are_the_only_blocks_in_a_panel_only_run(
    tmp_path, monkeypatch
):
    pytest.importorskip("luml.experiments.tracker")
    monkeypatch.setenv("BACKEND_STORE_URI", str(tmp_path / "tracker"))
    kernel, _ = make_kernel(tmp_path)
    record = run(
        kernel,
        """
        def materialize(self, ctx):
            from types import SimpleNamespace
            weights = [1, 2]
            layer = SimpleNamespace(name="dense", weights=[weights])
            model = SimpleNamespace(layers=[layer], trainable_variables=[weights])
            ctx.tracker.log_distributions(model, gradients=[[0.1, 0.2]])
            ctx.tracker.log_distributions(None, step=1)
            return {"run": ctx.tracker.record}
        """,
        produces={"run": "experiment"},
    )
    assert record["state"] == "succeeded", record
    blocks = stored_preview(kernel, record, "run")["blocks"]
    assert [(block["block"], block["key"]) for block in blocks] == [
        ("distribution", "weights/dense"),
        ("distribution", "gradients/dense"),
    ]
