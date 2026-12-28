import asyncio
import fcntl
import json
import subprocess
from pathlib import Path
from typing import IO
from uuid import uuid4

import pytest
from pydantic import JsonValue

from luml_runner_protocol import Asked, Receipt
from luml_session_runner import claude
from luml_session_runner.claude import Hook, command, handle_hook
from luml_session_runner.files import publish
from luml_session_runner.redaction import Redactor


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    session = tmp_path / uuid4().hex
    (session / "inputs").mkdir(parents=True)
    (session / "receipts").mkdir()
    return session


@pytest.mark.parametrize(
    ("name", "response", "expected"),
    [
        (
            "Bash",
            {"stdout": "PRIVATE=hidden", "stderr": "work-token", "interrupted": False},
            {
                "stdout": "PRIVATE=[REDACTED:PRIVATE]",
                "stderr": "[REDACTED:LUML_API_KEY]",
                "interrupted": False,
            },
        ),
        (
            "Read",
            {"file": {"content": "a\nhidden\n", "startLine": 1}},
            {"file": {"content": "a\n[REDACTED:PRIVATE]\n", "startLine": 1}},
        ),
        (
            "Grep",
            {"filenames": ["hidden/file"], "content": "line: hidden", "numLines": 1},
            {
                "filenames": ["[REDACTED:PRIVATE]/file"],
                "content": "line: [REDACTED:PRIVATE]",
                "numLines": 1,
            },
        ),
    ],
)
def test_tool_results_preserve_the_tool_shape_and_deliver_steers_once(
    folder: Path, name: str, response: JsonValue, expected: JsonValue
) -> None:
    masks = Redactor({"PRIVATE": "hidden", "LUML_API_KEY": "work-token"})
    message_id = uuid4()
    publish(folder / "inputs" / f"{message_id}.txt", "Use the held-out split")
    before = Hook(hook_event_name="PreToolUse", tool_name=name)
    assert handle_hook(folder, before, masks) == {}
    assert not list((folder / "receipts").iterdir())
    after = Hook(hook_event_name="PostToolUse", tool_name=name, tool_response=response)
    assert handle_hook(folder, after, masks) == {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "Use the held-out split",
            "updatedToolOutput": expected,
        }
    }
    receipt = (folder / "receipts" / f"{message_id}.json").read_bytes()
    assert Receipt.model_validate_json(receipt).message_id == message_id
    clean = Hook(hook_event_name="PostToolUse", tool_name=name, tool_response=expected)
    assert handle_hook(folder, clean, masks) == {}
    assert (folder / "events").read_text().count("Use the held-out split") == 1


def test_successful_shell_logs_both_filtered_streams(folder: Path) -> None:
    event = Hook(
        hook_event_name="PostToolUse",
        tool_name="Bash",
        tool_response={"stdout": "PRIVATE=hidden", "stderr": "warning: work-token"},
    )
    masks = Redactor({"PRIVATE": "hidden", "LUML_API_KEY": "work-token"})
    handle_hook(folder, event, masks)
    assert (folder / "events").read_text().splitlines() == [
        "PRIVATE=[REDACTED:PRIVATE]",
        "warning: [REDACTED:LUML_API_KEY]",
    ]


async def test_steer_waits_for_training_after_automatic_backgrounding(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folder / "home").mkdir()
    (folder / "secret-names.json").write_text('["PRIVATE"]')
    monkeypatch.setenv("PRIVATE", "training-secret")
    monkeypatch.setattr("shutil.which", lambda name: "/bin/true")
    command(
        folder, [folder], folder / "memory", {}, login={"ANTHROPIC_API_KEY": "test-key"}
    )
    output = folder / "training.output"
    masks = Redactor({})
    message_id = uuid4()
    backgrounded = Hook(
        hook_event_name="PostToolUse",
        tool_name="Bash",
        tool_response={
            "backgroundTaskId": "training",
            "backgroundOutputPath": str(output),
            "timedOutAfterMs": 120000,
        },
    )
    later = Hook(hook_event_name="PostToolUse", tool_name="Read")
    with output.open("wb") as stream:
        training = await asyncio.create_subprocess_exec(
            folder / "shell",
            "echo training $PRIVATE; read -r line; echo finished; printf tra",
            stdin=asyncio.subprocess.PIPE,
            stdout=stream,
        )
        try:
            async with asyncio.timeout(5):
                while "training" not in output.read_text():
                    await asyncio.sleep(0.01)
            publish(folder / "inputs" / f"{message_id}.txt", "Use holdout")
            failed = Hook(hook_event_name="PostToolUseFailure")
            for event in (backgrounded, later, failed):
                assert handle_hook(folder, event, masks) == {}
                assert not list((folder / "receipts").iterdir())
        finally:
            await training.communicate(b"proceed\n")
    assert "finished" in output.read_text()
    assert handle_hook(folder, later, masks) == {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "Use holdout",
        }
    }
    receipt = (folder / "receipts" / f"{message_id}.json").read_bytes()
    assert Receipt.model_validate_json(receipt).message_id == message_id
    assert handle_hook(folder, later, masks) == {}
    log = (folder / "events").read_text().splitlines()
    assert log == ["training [REDACTED:PRIVATE]", "finished", "tra", "Use holdout"]


async def test_stop_drains_completed_command_before_publishing_the_turn(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folder / "home").mkdir()
    (folder / "secret-names.json").write_text("[]")
    command(
        folder,
        [folder],
        folder / "memory",
        {},
        login={"ANTHROPIC_API_KEY": "test-key"},
        binary="/bin/true",
    )
    output = folder / "training.output"
    (folder / "training.foreground").write_text(str(output))
    at_report: list[str] = []
    waiting = asyncio.Event()
    loop = asyncio.get_running_loop()
    lock = fcntl.lockf

    def before_lock(stream: IO[bytes], operation: int) -> None:
        loop.call_soon_threadsafe(waiting.set)
        lock(stream, operation)

    def final_report(session: Path) -> str:
        at_report.append((session / "events").read_text())
        return "Rejected"

    monkeypatch.setattr(claude, "wait_for_feedback", final_report)
    event = Hook(hook_event_name="Stop")
    with output.open("wb") as stream:
        training = await asyncio.create_subprocess_exec(
            folder / "shell",
            "echo training; read -r line; printf 'last epoch'",
            stdin=asyncio.subprocess.PIPE,
            stdout=stream,
        )
        try:
            async with asyncio.timeout(5):
                while not output.stat().st_size:
                    await asyncio.sleep(0.01)
                monkeypatch.setattr(fcntl, "lockf", before_lock)
                stop = asyncio.create_task(
                    asyncio.to_thread(handle_hook, folder, event, Redactor({}))
                )
                await waiting.wait()
                assert not at_report
        finally:
            await training.communicate(b"proceed\n")
    await stop
    handle_hook(folder, event, Redactor({}))
    assert at_report == ["training\nlast epoch\n"] * 2


def test_failed_tool_logs_masked_error_details_before_stopping(folder: Path) -> None:
    event = Hook(hook_event_name="PostToolUseFailure", error_details="failure: hidden")
    with pytest.raises(ValueError, match="Unfiltered tool failure"):
        handle_hook(folder, event, Redactor({"PRIVATE": "hidden"}))
    assert (folder / "events").read_text() == "failure: [REDACTED:PRIVATE]\n"


def test_foreground_file_without_shell_filter_is_not_copied_into_the_log(
    folder: Path,
) -> None:
    output = folder / "unrelated"
    output.write_text("unrelated private data")
    event = Hook(
        hook_event_name="PostToolUse",
        tool_name="Bash",
        tool_response={"backgroundOutputPath": str(output), "stdout": "partial"},
    )
    assert handle_hook(folder, event, Redactor({})) == {}
    assert (folder / "events").read_text().splitlines() == ["partial"]


def test_question_batch_waits_for_each_answer_and_keeps_native_input(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    choices = [{"label": "June"}, {"label": "July"}]
    request = Hook.model_validate(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "AskUserQuestion",
            "tool_input": {
                "questions": [
                    {"question": "Which split?", "options": choices},
                    {
                        "question": "Which months?",
                        "options": choices,
                        "multiSelect": True,
                    },
                ]
            },
        }
    )
    asked: list[Asked] = []

    def answer(path: Path) -> str:
        question = folder / "question.json"
        event = Asked.model_validate_json(question.read_bytes())
        question.unlink()
        assert path.name == f"{event.event_id}.answer"
        asked.append(event)
        return "June" if event.kind == "choice" else "June, July"

    monkeypatch.setattr("luml_session_runner.claude.wait_for", answer)
    result = handle_hook(folder, request, Redactor({}))
    assert [q.kind for q in asked] == ["choice", "question"]
    assert asked[0].options == ["June", "July"]
    assert "July" in asked[1].text
    assert result == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {
                **request.tool_input,
                "answers": {"Which split?": "June", "Which months?": "June, July"},
            },
        }
    }


async def test_steer_at_stop_reopens_the_turn_before_reporting(folder: Path) -> None:
    turn = folder / "turn"
    async with asyncio.timeout(5):
        task = asyncio.create_task(
            asyncio.to_thread(
                handle_hook, folder, Hook(hook_event_name="Stop"), Redactor({})
            )
        )
        while not turn.exists():
            await asyncio.sleep(0.01)
        publish(folder / "inputs" / f"{uuid4()}.txt", "Recheck the result")
        result = await task
    assert not turn.exists()
    assert result == {
        "hookSpecificOutput": {
            "hookEventName": "Stop",
            "additionalContext": "Recheck the result",
        }
    }


@pytest.mark.parametrize(
    ("model", "effort", "expected"),
    [
        (None, None, []),
        ("opus", None, ["--model", "opus"]),
        ("sonnet", "xhigh", ["--model", "sonnet", "--effort", "xhigh"]),
    ],
)
def test_model_and_effort_are_command_line_flags(
    folder: Path,
    model: str | None,
    effort: str | None,
    expected: list[str],
) -> None:
    (folder / "home").mkdir()
    args = command(
        folder,
        [folder],
        folder / "memory",
        {},
        login={"ANTHROPIC_API_KEY": "test-key"},
        binary="/bin/true",
        model=model,
        effort=effort,
    )
    options = args[args.index("user") + 1 : args.index("--session-id")]
    assert options == expected
    settings = json.loads((folder / "home/.claude/settings.json").read_text())
    assert "model" not in settings


def test_hook_runs_without_the_login_claude_code_withholds(folder: Path) -> None:
    (folder / "secret-names.json").write_text('["PRIVATE", "CLAUDE_CODE_OAUTH_TOKEN"]')
    hook = Hook(hook_event_name="UserPromptSubmit", prompt="Train the model")
    done = subprocess.run(  # noqa: S603
        [*claude.MODULE, "hook", str(folder)],
        input=hook.model_dump_json().encode(),
        env={"PRIVATE": "hidden"},
        capture_output=True,
        timeout=30,
        check=True,
    )
    assert json.loads(done.stdout) == {}
    assert not (folder / "failure").exists()
    assert (folder / "events").read_text() == "Train the model\n"


def test_missing_agent_secret_still_stops_the_hook(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (folder / "secret-names.json").write_text('["PRIVATE", "CLAUDE_CODE_OAUTH_TOKEN"]')
    monkeypatch.delenv("PRIVATE", raising=False)
    with pytest.raises(KeyError):
        Redactor.from_session(folder, withheld=claude.WITHHELD)
