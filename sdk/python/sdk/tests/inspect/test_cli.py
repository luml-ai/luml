import json
import shutil
import subprocess
from pathlib import Path

import pytest

from luml import inspect
from luml.experiments.tracker import ExperimentTracker
from luml.inspect.__main__ import main

FIXTURES = Path(__file__).parents[1] / "fixtures" / "experiment_snapshots"
EXPERIMENT = str(FIXTURES / "d_sdk_0_5_0.tar")
MODEL = str(FIXTURES / "j_gen2_model_sdk_0_6_0.tar")


def test_installed_command() -> None:
    command = shutil.which("luml-inspect")
    assert command
    result = subprocess.run(
        [command, "metrics", MODEL, "--limit", "2"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "final=" in result.stdout
    assert "mean=" in result.stdout
    assert "7 omitted" in result.stdout
    assert "train_loss" not in result.stdout
    assert not result.stderr


@pytest.mark.parametrize(
    ("args", "data"),
    [
        (["show", MODEL], inspect.show(MODEL)),
        (["manifest", EXPERIMENT], inspect.manifest(EXPERIMENT)),
        (["members", MODEL, "--limit", "1"], inspect.members(MODEL, limit=1)),
        (["metadata", MODEL], inspect.metadata(MODEL)),
        (["params", EXPERIMENT], inspect.params(EXPERIMENT)),
        (["metrics", MODEL], inspect.metrics(MODEL)),
        (
            ["history", MODEL, "loss", "--level", "3"],
            inspect.history(MODEL, "loss", level=3),
        ),
        (["compare", MODEL, EXPERIMENT], inspect.compare([MODEL, EXPERIMENT])),
        (["traces", MODEL], inspect.traces(MODEL)),
        (
            ["evals", MODEL, "--dataset", "qa_set"],
            inspect.evals(MODEL, dataset="qa_set"),
        ),
        (["attachments", MODEL], inspect.attachments(MODEL)),
        (["attachment", MODEL, "notes.txt"], inspect.attachment(MODEL, "notes.txt")),
    ],
)
def test_json_matches_python(
    args: list[str], data: object, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*args, "--json"]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out) == data
    assert not output.err


def test_list_store_and_compare_with_export(
    tracker: ExperimentTracker, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = str(tmp_path / "experiments")
    run = tracker.start_experiment(name="test")
    tracker.log_static("epochs", 10)
    tracker.end_experiment()
    assert main(["--json", "list", "--db", db]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["id"] == run
    assert main(["compare", run, EXPERIMENT, "--db", db]) == 0
    text = capsys.readouterr().out
    assert "epochs" in text
    assert "10" in text
    assert "40" in text


@pytest.mark.parametrize(
    "args",
    [
        ["metrics", MODEL, "--limit", "0"],
        ["history", EXPERIMENT, "train_loss", "--level", "-1"],
        ["trace", EXPERIMENT, "missing"],
        ["compare", EXPERIMENT],
        ["file", MODEL, "meta.json"],
        ["attachment", MODEL, "../manifest.json"],
        ["show", "no-such-file.tar"],
    ],
)
def test_user_errors_are_brief_and_only_on_stderr(
    args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(args) != 0
    output = capsys.readouterr()
    assert not output.out
    assert "luml-inspect" in output.err
    assert "Traceback" not in output.err


def test_plain_file_contents_and_omissions(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from luml.artifacts.skill import pack_skill

    folder = tmp_path / "src"
    folder.mkdir()
    (folder / "SKILL.md").write_text("---\nname: read\ndescription: Check rows\n---\n")
    (folder / "run").write_bytes(b"\x1b[2J")
    skill = pack_skill(folder, tmp_path / "reader.luml")
    assert main(["files", skill.path, "--limit", "1"]) == 0
    assert "1 omitted" in capsys.readouterr().out
    assert main(["file", skill.path, "SKILL.md"]) == 0
    assert "Check rows" in capsys.readouterr().out
    assert main(["file", skill.path, "run"]) == 0
    assert capsys.readouterr().out == "base64 G1sySg==\n"
