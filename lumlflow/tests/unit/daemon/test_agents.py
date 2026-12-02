import json
import os
import stat
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from lumlflow import __version__
from lumlflow.cli import app
from lumlflow.flow import cli
from lumlflow.flow.daemon import client, harnesses
from lumlflow.flow.daemon.api import Api
from lumlflow.flow.daemon.hub import Hub
from lumlflow.flow.daemon.main import Daemon
from typer.testing import CliRunner

from tests.helpers.daemon import fake_lumlflow_build, make_workspace


def _executable(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def _service(
    tmp_path: Path,
    *,
    binaries: tuple[str, ...] = ("claude", "lumlflow"),
    running_executable: str | None = None,
) -> harnesses.HarnessService:
    binary_dir = tmp_path / "bin"
    for binary in binaries:
        _executable(binary_dir / binary)
    return harnesses.HarnessService(
        running_executable=running_executable or binary_dir / "lumlflow",
        state_directory=tmp_path / "state",
        home=tmp_path / "home",
        platform="linux",
        environment={"PATH": str(binary_dir)},
    )


def _one(result: dict[str, Any]) -> dict[str, Any]:
    return result["harnesses"][0]


def _hooks(settings: Path) -> dict[str, Any]:
    return json.loads(settings.read_text("utf-8"))["hooks"]


@pytest.mark.asyncio
async def test_agents_api_records_consent_and_remove_clears_it(
    tmp_path: Path,
) -> None:
    root = make_workspace(tmp_path / "workspace", flows=())
    service = _service(tmp_path)
    config = tmp_path / "home" / ".claude.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
    settings = tmp_path / "home" / ".claude" / "settings.json"
    settings.parent.mkdir()
    theirs = {"matcher": "Bash", "hooks": [{"type": "command", "command": "lint"}]}
    settings.write_text(
        json.dumps({"model": "opus", "hooks": {"PostToolUse": [theirs]}}),
        encoding="utf-8",
    )
    before_decline = config.read_bytes()
    hub = Hub()
    api = Api(hub, directory=root, harness_service=service)

    try:
        initial = _one(await api.methods["agents.harnesses"]({}))
        with pytest.raises(harnesses.ConsentRequired):
            await api.methods["agents.setup"](
                {"harness": "claude-code", "consent": False}
            )

        assert initial["state"] == "not set up"
        assert initial["consent_required"]
        assert config.read_bytes() == before_decline
        assert not service.consent_path.exists()

        set_up = await api.methods["agents.setup"](
            {"harness": "claude-code", "consent": True}
        )
        document = json.loads(config.read_text("utf-8"))

        assert set_up["state"] == "set up"
        assert set_up["post_write_hint"] == ("approve the server when Claude Code asks")
        assert document["theme"] == "dark"
        assert document["mcpServers"]["lumlflow"]["args"] == ["mcp"]
        assert service.has_consent("claude-code")
        ours = [{"type": "command", "command": f"{service.command[0]} agent wrote"}]
        assert _hooks(settings) == {
            "PostToolUse": [
                theirs,
                {"matcher": "Edit|Write|MultiEdit|NotebookEdit|Bash", "hooks": ours},
            ],
            "PostToolUseFailure": [{"matcher": "Bash", "hooks": ours}],
            "PreToolUse": [{"matcher": "Bash", "hooks": ours}],
        }

        document["mcpServers"]["lumlflow-old"] = {
            "command": "/old/bin/lumlflow",
            "env": {harnesses.MANAGED_ENV: "0.0.1"},
        }
        document["mcpServers"]["foreign"] = {"command": "node"}
        config.write_text(json.dumps(document), encoding="utf-8")

        removed = await api.methods["agents.remove"]({"harness": "claude-code"})
        after_remove = json.loads(config.read_text("utf-8"))

        assert removed["state"] == "not set up"
        assert removed["consent_required"]
        assert after_remove == {
            "theme": "dark",
            "mcpServers": {"foreign": {"command": "node"}},
        }
        assert not service.has_consent("claude-code")
        assert json.loads(settings.read_text("utf-8")) == {
            "model": "opus",
            "hooks": {"PostToolUse": [theirs]},
        }
    finally:
        await hub.close()


def test_sync_adds_the_write_hook_to_an_install_set_up_before_it(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    service.setup("claude-code", consent=True)
    settings = tmp_path / "home" / ".claude" / "settings.json"
    settings.unlink()

    service.list_harnesses()
    service.list_harnesses()

    assert {
        event: [group["matcher"] for group in groups]
        for event, groups in _hooks(settings).items()
    } == {
        "PostToolUse": ["Edit|Write|MultiEdit|NotebookEdit|Bash"],
        "PostToolUseFailure": ["Bash"],
        "PreToolUse": ["Bash"],
    }


def test_hook_sync_keeps_the_persons_commands_in_a_shared_group(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    service.setup("claude-code", consent=True)
    settings = tmp_path / "home" / ".claude" / "settings.json"
    document = json.loads(settings.read_text("utf-8"))
    group = document["hooks"]["PreToolUse"][0]
    lint = {"type": "command", "command": "lint"}
    group["hooks"].append(lint)
    group["timeout"] = 5
    settings.write_text(json.dumps(document), encoding="utf-8")

    harnesses.write_hook(service.command, home=tmp_path / "home")
    synced = _hooks(settings)["PreToolUse"]
    harnesses.remove_hook(home=tmp_path / "home")

    assert synced[0] == {"matcher": "Bash", "hooks": [lint], "timeout": 5}
    assert synced[1]["hooks"][0]["command"].endswith("agent wrote")
    assert _hooks(settings) == {
        "PreToolUse": [{"matcher": "Bash", "hooks": [lint], "timeout": 5}]
    }


def test_hook_setup_writes_through_a_linked_settings_file(tmp_path: Path) -> None:
    managed = tmp_path / "dotfiles" / "settings.json"
    managed.parent.mkdir()
    managed.write_text(json.dumps({"model": "opus"}), encoding="utf-8")
    link = tmp_path / "home" / ".claude" / "settings.json"
    link.parent.mkdir(parents=True)
    link.symlink_to(managed)

    harnesses.write_hook(["lumlflow"], home=tmp_path / "home")

    assert link.is_symlink()
    assert link.resolve() == managed.resolve()
    assert set(_hooks(managed)) == set(harnesses.WRITE_HOOK_MATCHERS)
    assert json.loads(managed.read_text("utf-8"))["model"] == "opus"


@pytest.mark.parametrize(
    ("event", "reported"),
    [
        (
            {"tool_name": "Edit", "tool_input": {"file_path": "/w/a.md"}},
            {"path": "/w/a.md"},
        ),
        (
            {
                "tool_name": "NotebookEdit",
                "tool_input": {"notebook_path": "/w/e.ipynb"},
            },
            {"path": "/w/e.ipynb"},
        ),
        (
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_use_id": "toolu_1",
                "tool_input": {},
            },
            {"shell": "start", "call": "toolu_1"},
        ),
        (
            {
                "hook_event_name": "PostToolUse",
                "tool_name": "Bash",
                "tool_use_id": "toolu_1",
                "tool_input": {},
            },
            {"shell": "end", "call": "toolu_1"},
        ),
        (
            {
                "hook_event_name": "PostToolUseFailure",
                "tool_name": "Bash",
                "tool_use_id": "toolu_2",
                "tool_input": {},
            },
            {"shell": "end", "call": "toolu_2"},
        ),
        ({"tool_name": "Read", "tool_input": {"command": "ls"}}, None),
    ],
)
def test_the_write_hook_reports_the_edited_file_and_never_fails(
    monkeypatch: pytest.MonkeyPatch,
    event: dict[str, Any],
    reported: dict[str, str] | None,
) -> None:
    daemon = Mock()
    monkeypatch.setattr(client, "connect", Mock(return_value=daemon))

    result = CliRunner().invoke(app, ["agent", "wrote"], input=json.dumps(event))

    assert (result.exit_code, result.output) == (0, "")
    calls = (
        []
        if reported is None
        else [(("file.agent_wrote", {"harness_pid": os.getppid(), **reported}),)]
    )
    assert [(call.args,) for call in daemon.call.call_args_list] == calls
    event = json.dumps(event)

    monkeypatch.setattr(client, "connect", Mock(side_effect=OSError("no daemon")))
    assert CliRunner().invoke(app, ["agent", "wrote"], input=event).exit_code == 0
    assert CliRunner().invoke(app, ["agent", "wrote"], input="{").exit_code == 0


def test_sync_rewrites_a_path_scoped_entry_but_honours_manual_removal(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    service.setup("claude-code", consent=True)
    config = tmp_path / "home" / ".claude.json"
    document = json.loads(config.read_text("utf-8"))
    document["mcpServers"]["lumlflow"] = {
        "command": "/old/bin/lumlflow",
        "args": ["mcp", "--workspace", "/old/project"],
        "env": {harnesses.MANAGED_ENV: "0.0.1"},
    }
    config.write_text(json.dumps(document), encoding="utf-8")

    synced = service.list_harnesses()
    entry = json.loads(config.read_text("utf-8"))["mcpServers"]["lumlflow"]

    assert synced[0]["state"] == "set up"
    assert entry["command"] == str((tmp_path / "bin" / "lumlflow").resolve())
    assert entry["args"] == ["mcp"]

    config.unlink()
    removed = service.list_harnesses()[0]

    assert removed["state"] == "removed by you"
    assert not config.exists()


def test_sync_leaves_another_install_s_entry_and_setup_replaces_it(
    tmp_path: Path,
) -> None:
    ours = _executable(tmp_path / "venv" / "bin" / "lumlflow")
    service = _service(tmp_path, binaries=("claude",), running_executable=ours)
    service.setup("claude-code", consent=True)
    theirs = fake_lumlflow_build(tmp_path / "conda", "0.2.0")
    config = tmp_path / "home" / ".claude.json"
    document = json.loads(config.read_text("utf-8"))
    document["mcpServers"]["lumlflow"]["command"] = theirs
    config.write_text(json.dumps(document), encoding="utf-8")
    foreign = config.read_bytes()

    (listed,) = service.list_harnesses()

    assert config.read_bytes() == foreign
    assert listed["state"] == "set up for another lumlflow"
    assert listed["replaced_build"] is None
    assert cli._agent_harness_lines([listed])[0] == (
        f"Claude Code (claude-code) · set up for lumlflow 0.2.0 at "
        f"{Path(theirs).resolve()}; run `lumlflow agents setup claude-code` "
        "from this build"
    )

    taken = service.setup("claude-code", consent=False)
    entry = json.loads(config.read_text("utf-8"))["mcpServers"]["lumlflow"]

    assert taken["state"] == "set up"
    assert taken["replaced_build"] == {
        "path": str(Path(theirs).resolve()),
        "version": "0.2.0",
    }
    assert entry["command"] == str(Path(ours).resolve())
    assert cli._agent_harness_lines([taken])[2] == (
        f"  was set up for lumlflow 0.2.0 at {Path(theirs).resolve()}"
    )
    assert service.list_harnesses()[0]["replaced_build"] is None


def test_update_of_an_entry_set_up_outside_this_flow_needs_consent(
    tmp_path: Path,
) -> None:
    ours = _executable(tmp_path / "venv" / "bin" / "lumlflow")
    service = _service(tmp_path, binaries=("claude",), running_executable=ours)
    theirs = fake_lumlflow_build(tmp_path / "conda", "0.2.0")
    config = tmp_path / "home" / ".claude.json"
    config.parent.mkdir(parents=True)
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "lumlflow": {
                        "command": theirs,
                        "args": ["mcp"],
                        "env": {harnesses.MANAGED_ENV: "0.2.0"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    foreign = config.read_bytes()

    (listed,) = service.list_harnesses()

    assert listed["state"] == "set up for another lumlflow"
    assert listed["action"] == "update"
    assert listed["consent_required"]
    assert listed["command"] == str(Path(ours).resolve())

    with pytest.raises(harnesses.ConsentRequired) as refused:
        service.setup("claude-code", consent=False)

    assert "Claude Code" in str(refused.value)
    assert config.read_bytes() == foreign
    assert not service.consent_path.exists()

    updated = service.setup("claude-code", consent=True)
    entry = json.loads(config.read_text("utf-8"))["mcpServers"]["lumlflow"]

    assert updated["state"] == "set up"
    assert updated["consent_required"] is False
    assert entry["command"] == str(Path(ours).resolve())
    assert service.has_consent("claude-code")


@pytest.mark.asyncio
async def test_agents_setup_without_consent_is_refused_with_its_own_kind(
    tmp_path: Path,
) -> None:
    root = make_workspace(tmp_path / "workspace", flows=())
    service = _service(tmp_path)
    hub = Hub()
    api = Api(hub, directory=root, harness_service=service)
    try:
        with pytest.raises(harnesses.ConsentRequired) as refused:
            await api.methods["agents.setup"](
                {"harness": "claude-code", "consent": False}
            )
    finally:
        await hub.close()

    # Both transports name a refusal by its class: the UI tells it apart.
    assert type(refused.value).__name__ == "ConsentRequired"
    assert isinstance(refused.value, harnesses.HarnessConfigError)
    assert not (tmp_path / "home" / ".claude.json").exists()
    assert not service.consent_path.exists()


def _bare_entry(tmp_path: Path, marker: str) -> tuple[harnesses.HarnessService, Path]:
    ours = _executable(tmp_path / "venv" / "bin" / "lumlflow")
    service = _service(tmp_path, binaries=("claude",), running_executable=ours)
    service.setup("claude-code", consent=True)
    config = tmp_path / "home" / ".claude.json"
    document = json.loads(config.read_text("utf-8"))
    document["mcpServers"]["lumlflow"] = harnesses.desired_entry(
        harnesses.harness_by_id("claude-code"), executable="lumlflow", version=marker
    )
    config.write_text(json.dumps(document), encoding="utf-8")
    return service, config


def test_sync_pins_a_bare_entry_this_version_wrote_to_this_build(
    tmp_path: Path,
) -> None:
    service, config = _bare_entry(tmp_path, __version__)

    (listed,) = service.list_harnesses()
    entry = json.loads(config.read_text("utf-8"))["mcpServers"]["lumlflow"]

    assert listed["state"] == "set up"
    assert entry["command"] == str((tmp_path / "venv" / "bin" / "lumlflow").resolve())


def test_sync_leaves_a_bare_entry_another_version_wrote(tmp_path: Path) -> None:
    service, config = _bare_entry(tmp_path, "0.2.0")
    written = config.read_bytes()

    (listed,) = service.list_harnesses()

    assert config.read_bytes() == written
    assert cli._agent_harness_lines([listed])[0] == (
        "Claude Code (claude-code) · set up for lumlflow 0.2.0 at lumlflow; "
        "run `lumlflow agents setup claude-code` from this build"
    )


def test_an_unconsented_entry_for_another_install_says_how_to_take_it(
    tmp_path: Path,
) -> None:
    ours = _executable(tmp_path / "venv" / "bin" / "lumlflow")
    service = _service(tmp_path, binaries=("claude",), running_executable=ours)
    theirs = fake_lumlflow_build(tmp_path / "conda", "0.2.0")
    harness = harnesses.harness_by_id("claude-code")
    config = tmp_path / "home" / ".claude.json"
    config.parent.mkdir()
    entry = harnesses.desired_entry(harness, executable=theirs)
    config.write_text(json.dumps({"mcpServers": {"lumlflow": entry}}), "utf-8")

    (listed,) = service.list_harnesses()

    assert listed["state"] == "set up for another lumlflow"
    assert listed["action"] == "update"
    assert json.loads(config.read_text("utf-8"))["mcpServers"]["lumlflow"] == entry
    assert cli._agent_harness_lines([listed])[0] == (
        f"Claude Code (claude-code) · set up for lumlflow 0.2.0 at "
        f"{Path(theirs).resolve()}; run `lumlflow agents setup claude-code` "
        "from this build"
    )


def test_failed_sync_is_the_only_time_an_owned_entry_stays_out_of_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _service(tmp_path)
    service.setup("claude-code", consent=True)
    config = tmp_path / "home" / ".claude.json"
    document = json.loads(config.read_text("utf-8"))
    document["mcpServers"]["lumlflow"]["env"][harnesses.MANAGED_ENV] = "0.0.1"
    config.write_text(json.dumps(document), encoding="utf-8")
    atomic_write = harnesses.atomic_write_bytes

    def refuse_config(path: Path, data: bytes) -> None:
        if path == config:
            raise PermissionError("read only")
        atomic_write(path, data)

    monkeypatch.setattr(harnesses, "atomic_write_bytes", refuse_config)

    listed = service.list_harnesses()[0]

    assert listed["state"] == "out of date"
    assert listed["action"] == "update"
    assert "read only" in listed["error"]


def test_unparseable_sync_is_left_untouched_and_stays_out_of_date(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    service.setup("claude-code", consent=True)
    config = tmp_path / "home" / ".claude.json"
    original = b"{ no longer valid json"
    config.write_bytes(original)

    listed = service.list_harnesses()[0]

    assert listed["state"] == "out of date"
    assert listed["action"] == "update"
    assert listed["config_path"] == str(config)
    assert "mcpServers" in listed["snippet"]
    assert "does not parse" in listed["error"]
    assert config.read_bytes() == original


def test_unparseable_first_setup_is_left_unmodified_and_unconsented(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    config = tmp_path / "home" / ".claude.json"
    config.parent.mkdir()
    original = b"{ not json"
    config.write_bytes(original)

    result = service.setup("claude-code", consent=True)

    assert result["state"] == "not set up"
    assert result["action"] == "setup"
    assert result["config_path"] == str(config)
    assert "mcpServers" in result["snippet"]
    assert "does not parse" in result["error"]
    assert config.read_bytes() == original
    assert not service.has_consent("claude-code")


def test_api_reports_a_current_entry_with_a_missing_command_as_broken(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing" / "lumlflow"
    service = _service(
        tmp_path,
        binaries=("claude",),
        running_executable=str(missing),
    )
    harness = harnesses.harness_by_id("claude-code")
    config = tmp_path / "home" / ".claude.json"
    config.parent.mkdir()
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "lumlflow": harnesses.desired_entry(
                        harness, executable=str(missing)
                    )
                }
            }
        ),
        encoding="utf-8",
    )

    listed = service.list_harnesses()[0]

    assert listed["state"] == "broken"
    assert listed["action"] is None


def test_detect_only_harness_is_listed_with_no_setup_action(tmp_path: Path) -> None:
    service = _service(tmp_path, binaries=("idea", "lumlflow"))

    (listed,) = service.list_harnesses()

    assert listed["id"] == "jetbrains-ai"
    assert listed["state"] == "not set up"
    assert listed["config_path"] == (
        "Settings > Tools > AI Assistant > Model Context Protocol (MCP)"
    )
    assert "mcpServers" in listed["snippet"]
    assert not listed["can_setup"]
    assert listed["action"] is None


def test_setup_and_sync_never_write_under_the_workspace(tmp_path: Path) -> None:
    root = make_workspace(tmp_path / "workspace", flows=("churn",))
    service = _service(tmp_path)
    before = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }

    service.setup("claude-code", consent=True)
    service.list_harnesses()

    after = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    assert after == before


@pytest.mark.asyncio
async def test_daemon_start_runs_the_agent_sync_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    daemon = Daemon(tmp_path)
    calls = 0

    def sync_agents() -> list[dict[str, Any]]:
        nonlocal calls
        calls += 1
        return []

    monkeypatch.setattr(daemon.api, "sync_agents", sync_agents)
    monkeypatch.setattr(daemon.watcher, "start", AsyncMock(return_value=None))
    monkeypatch.setattr(daemon, "_serve_web", lambda listener: listener.close())

    await daemon.serve(web_port=0, announce=lambda _record: daemon.stop())

    assert calls == 1
