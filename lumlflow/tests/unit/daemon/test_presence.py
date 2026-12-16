from pathlib import Path
from typing import Any

import pytest
from lumlflow.flow.daemon import presence


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


def _repo(home: Path) -> tuple[Path, Path, Path]:
    repo = home / "proj"
    (repo / ".git").mkdir(parents=True)
    workspace = repo / "analysis" / "ws"
    notebook = workspace / "nb.flow"
    notebook.mkdir(parents=True)
    return repo, workspace, notebook


def _record(
    cwd: Path | str, actor: str = "claude-code-7", harness: str | None = "claude-code"
) -> dict[str, Any]:
    return {
        "actor": actor,
        "label": harness or "SomeGuiApp",
        "harness": harness,
        "started_at": 1_700_000_000_000,
        "cwd": str(cwd),
    }


def _shown(
    record: dict[str, Any], notebook: Path, workspace: Path
) -> list[tuple[str, str]]:
    on_flow = presence.for_flow([record], notebook, workspace)
    listed = presence.in_directory([record], workspace)
    assert [row["actor"] for row in on_flow] == [row["actor"] for row in listed]
    return [(row["actor"], row["cwd"]) for row in on_flow]


def test_an_agent_at_the_repository_root_reaches_a_notebook_in_a_subfolder(
    home: Path,
) -> None:
    repo, workspace, notebook = _repo(home)

    assert _shown(_record(repo), notebook, workspace) == [("claude-code-7", "../..")]
    assert _shown(_record(repo / "analysis"), notebook, workspace) == [
        ("claude-code-7", "..")
    ]


def test_an_agent_above_the_repository_does_not_reach_it(home: Path) -> None:
    above = home / "code"
    repo = above / "proj"
    (repo / ".git").mkdir(parents=True)
    workspace = repo / "ws"
    notebook = workspace / "nb.flow"
    notebook.mkdir(parents=True)

    assert _shown(_record(above), notebook, workspace) == []
    assert _shown(_record(home), notebook, workspace) == []
    assert _shown(_record("/"), notebook, workspace) == []


def test_a_repository_at_home_does_not_let_home_reach_it(home: Path) -> None:
    (home / ".git").mkdir()
    workspace = home / "ws"
    notebook = workspace / "nb.flow"
    notebook.mkdir(parents=True)

    assert _shown(_record(home), notebook, workspace) == []


def test_an_unknown_client_reaches_only_the_folder_it_works_in(home: Path) -> None:
    repo, workspace, notebook = _repo(home)

    assert _shown(_record("/", "gui-1", None), notebook, workspace) == []
    assert _shown(_record(repo, "gui-1", None), notebook, workspace) == []
    assert _shown(_record(repo, "gui-1", "not-a-harness"), notebook, workspace) == []
    assert _shown(_record(workspace / "src", "gui-1", None), notebook, workspace) == [
        ("gui-1", "src")
    ]


def test_without_a_repository_only_the_folder_itself_is_reached(home: Path) -> None:
    workspace = home / "proj" / "ws"
    notebook = workspace / "nb.flow"
    notebook.mkdir(parents=True)

    assert _shown(_record(home / "proj"), notebook, workspace) == []
    assert _shown(_record(workspace), notebook, workspace) == [("claude-code-7", ".")]


def test_claude_desktop_is_never_reported(home: Path) -> None:
    repo, workspace, notebook = _repo(home)

    for cwd in (workspace, repo):
        assert (
            _shown(_record(cwd, "desk-1", "claude-desktop"), notebook, workspace) == []
        )


@pytest.mark.parametrize(
    ("label", "name"),
    [
        ("claude-code", "Claude Code"),
        ("claude-code 2", "Claude Code 2"),
        ("Claude Code 3", "Claude Code 3"),
        ("codex", "Codex CLI"),
        ("someone", None),
        ("someone 2", None),
    ],
)
def test_a_session_label_is_named_by_its_harness(label: str, name: str | None) -> None:
    assert presence.session_name(label) == name


def test_an_agent_in_the_home_folder_reaches_only_notebooks_it_wrote_to(
    home: Path,
) -> None:
    _, workspace, notebook = _repo(home)
    record = _record(home)

    assert presence.for_flow([record], notebook, workspace) == []
    wrote = presence.for_flow(
        [record], notebook, workspace, worked=lambda actor: actor == "claude-code-7"
    )
    assert [(row["actor"], row["cwd"]) for row in wrote] == [("claude-code-7", "")]
    other = presence.for_flow([record], notebook, workspace, worked=lambda _: False)
    assert other == []


def test_having_written_does_not_show_a_harness_whose_folder_is_not_a_project(
    home: Path,
) -> None:
    _, workspace, notebook = _repo(home)
    record = _record(home, actor="claude-desktop-7", harness="claude-desktop")

    assert presence.for_flow([record], notebook, workspace, worked=lambda _: True) == []


def test_an_agent_already_shown_by_its_folder_is_listed_once(home: Path) -> None:
    _, workspace, notebook = _repo(home)
    record = _record(workspace)

    rows = presence.for_flow([record], notebook, workspace, worked=lambda _: True)
    assert [(row["actor"], row["cwd"]) for row in rows] == [("claude-code-7", ".")]
