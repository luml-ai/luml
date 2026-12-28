import fcntl
import json
import os
import shlex
import shutil
import signal
import stat
import sys
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, JsonValue

from luml_runner_protocol import Asked, Text
from luml_session_runner.access import missing_login, refuse_login_secrets
from luml_session_runner.files import (
    emit,
    nofollow,
    publish,
    read_inputs,
    read_session_file,
    wait_for,
    wait_for_feedback,
)
from luml_session_runner.redaction import Redactor, install_shell_filter

MODULE = [sys.executable, "-P", "-m", "luml_session_runner.claude"]
EVENTS = (
    "UserPromptSubmit",
    "MessageDisplay",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "StopFailure",
)
ENVIRONMENT = {
    "DISABLE_AUTOUPDATER": "1",
    "DISABLE_UPDATES": "1",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
}
TITLE = "Claude Code"
LOGINS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
# Claude Code removes this login from the environment of its hooks and tools.
# The client still masks it in the log and the terminal.
WITHHELD = ("CLAUDE_CODE_OAUTH_TOKEN",)


def has_transcript(folder: Path) -> bool:
    projects = folder / "home" / ".claude" / "projects"
    return any(
        path.stat().st_size for path in projects.glob(f"*/{UUID(folder.name)}.jsonl")
    )


def command(
    folder: Path,
    workspaces: list[Path],
    memory: Path,
    env: dict[str, str],
    *,
    login: dict[str, str],
    binary: str | None = None,
    model: str | None = None,
    effort: str | None = None,
) -> list[str]:
    binary = binary or shutil.which("claude")
    if not binary:
        raise ValueError("Claude Code executable not found")
    refuse_login_secrets(env, TITLE, LOGINS)
    if not login.keys() & set(LOGINS):
        raise ValueError(missing_login(TITLE, LOGINS))
    if env.keys() & {
        "CLAUDE_CONFIG_DIR",
        "CLAUDE_CODE_SHELL_PREFIX",
        "CLAUDE_CODE_SIMPLE",
        "CLAUDE_CODE_SAFE_MODE",
        *ENVIRONMENT,
    }:
        raise ValueError("Agent secret conflicts with Claude Code settings")
    home = folder / "home"
    config = home / ".claude"
    config.mkdir(mode=0o700, exist_ok=True)
    if not (config / "skills").is_symlink():
        (config / "skills").symlink_to(folder / "skills", target_is_directory=True)
    if not (home / ".claude.json").exists():
        key = login.get("ANTHROPIC_API_KEY")
        settings = {
            "hasCompletedOnboarding": True,
            "theme": "dark",
            "projects": {
                str(path): {"hasTrustDialogAccepted": True} for path in workspaces
            },
            "customApiKeyResponses": {
                "approved": [key[-20:]] if key else [],
                "rejected": [],
            },
        }
        publish(home / ".claude.json", json.dumps(settings))
    hook = shlex.join([*MODULE, "hook", str(folder)])
    hooks = {
        name: [{"hooks": [{"type": "command", "command": hook, "timeout": 86400}]}]
        for name in EVENTS
    }
    publish(
        config / "settings.json",
        json.dumps(
            {
                "skipDangerousModePermissionPrompt": True,
                "autoMemoryDirectory": str(memory),
                "hooks": hooks,
            }
        ),
    )
    # PostToolUseFailure cannot replace output. Filter before Bash returns it.
    install_shell_filter(folder, MODULE, hook=hook)
    args = [
        str(Path(binary).absolute()),
        "--dangerously-skip-permissions",
        "--setting-sources",
        "user",
    ]
    if model:
        args.extend(["--model", model])
    if effort:
        args.extend(["--effort", effort])
    for path in workspaces[1:]:
        args.extend(["--add-dir", str(path)])
    args.extend(
        [
            "--resume" if has_transcript(folder) else "--session-id",
            str(UUID(folder.name)),
        ]
    )
    return [*MODULE, "start", str(folder), *args]


class Option(BaseModel):
    label: Text


class Question(BaseModel):
    question: Text
    options: list[Option]
    multi_select: bool = Field(False, alias="multiSelect")

    def request(self) -> Asked:
        labels = [option.label for option in self.options]
        if self.multi_select or len(labels) < 2:
            return Asked(kind="question", text="\n".join([self.question, *labels]))
        return Asked(kind="choice", text=self.question, options=labels)


class Questions(BaseModel):
    questions: list[Question] = Field(min_length=1, max_length=4)


class QuestionBatch(BaseModel):
    questions: list[Asked] = Field(min_length=1, max_length=4)
    answers: list[str] = Field(default_factory=list)
    resumed: bool = False

    @classmethod
    def load(cls, folder: Path) -> QuestionBatch | None:
        try:
            return cls.model_validate_json(read_session_file(folder / "batch.json"))
        except FileNotFoundError:
            return None

    def collect(self, folder: Path) -> None:
        path = folder / "batch.json"
        for question in self.questions[len(self.answers) :]:
            answer_file = folder / f"{question.event_id}.answer"
            if not answer_file.exists():
                if len(self.questions) > 1:
                    publish(path, self.model_dump_json())
                emit(folder, question.text, terminal=False)
                publish(folder / "question.json", question.model_dump_json())
            answer = wait_for(answer_file)
            emit(folder, answer, terminal=False)
            self.answers.append(answer)
        path.unlink(missing_ok=True)


class Hook(BaseModel):
    hook_event_name: Text
    prompt: str = ""
    delta: str = ""
    final: bool = False
    tool_name: str = ""
    tool_input: dict[str, JsonValue] = Field(default_factory=dict)
    tool_response: JsonValue = None
    error: str = ""
    error_details: str = ""


def before_tool(folder: Path, event: Hook, redactor: Redactor) -> dict[str, JsonValue]:
    tool_input = redactor.json(event.tool_input)
    emit(
        folder,
        f"{event.tool_name} {json.dumps(tool_input, ensure_ascii=False)}",
        terminal=False,
    )
    if event.tool_name != "AskUserQuestion":
        return {}
    items = Questions.model_validate(event.tool_input).questions
    batch = QuestionBatch(questions=[item.request() for item in items])
    with (folder / "questions.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        batch.collect(folder)
    answers: dict[str, JsonValue] = {
        item.question: answer for item, answer in zip(items, batch.answers, strict=True)
    }
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {**event.tool_input, "answers": answers},
        }
    }


def after_shell(folder: Path, event: Hook, filtered: JsonValue) -> None:
    if event.tool_name != "Bash" or not isinstance(filtered, dict):
        return
    if not (folder / "shell").exists():
        for stream in ("stdout", "stderr"):
            text = filtered.get(stream)
            if isinstance(text, str) and text:
                emit(folder, text, terminal=False)
    if isinstance(event.tool_response, dict):
        path = event.tool_response.get("backgroundOutputPath")
        if isinstance(path, str) and not event.tool_input.get("run_in_background"):
            publish(folder / f"{uuid4()}.foreground", path)


def read_when_ready(folder: Path, *, wait: bool = False) -> str:
    for marker in folder.glob("*.foreground"):
        try:
            with open(marker.read_text(), "rb", opener=nofollow) as output:
                fcntl.lockf(output, fcntl.LOCK_SH | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            return ""
        except FileNotFoundError:
            pass
        marker.unlink(missing_ok=True)
    return read_inputs(folder, terminal=False)


def handle_hook(folder: Path, event: Hook, redactor: Redactor) -> dict[str, JsonValue]:
    name = event.hook_event_name
    output: dict[str, JsonValue] = {"hookEventName": name}
    if name == "UserPromptSubmit":
        emit(folder, event.prompt, terminal=False)
    elif name == "MessageDisplay":
        with open(folder / "events", "a", opener=nofollow) as log:
            log.write(event.delta + ("\n" if event.final else ""))
    elif name == "PreToolUse":
        return before_tool(folder, event, redactor)
    elif name == "PostToolUse":
        filtered = redactor.json(event.tool_response)
        after_shell(folder, event, filtered)
        if filtered != event.tool_response:
            output["updatedToolOutput"] = filtered
    elif name == "PostToolUseFailure" and (
        failure := event.error or event.error_details
    ):
        filtered = redactor.text(failure)
        emit(folder, filtered, terminal=False)
        if filtered != failure:
            raise ValueError("Unfiltered tool failure")
    elif name == "Stop":
        # A successful report ends this hook as soon as the turn is published.
        output["additionalContext"] = (
            read_when_ready(folder, wait=True)
            or wait_for_feedback(folder)
            or read_when_ready(folder, wait=True)
        )
    if name in ("UserPromptSubmit", "PostToolUse", "PostToolUseFailure") and (
        text := read_when_ready(folder)
    ):
        output["additionalContext"] = text
    return {"hookSpecificOutput": output} if len(output) > 1 else {}


if __name__ == "__main__":
    action, path = sys.argv[1:3]
    folder = Path(path)
    if action == "start":
        os.environ.update(ENVIRONMENT, CLAUDE_CODE_SHELL_PREFIX=str(folder / "shell"))
        if batch := QuestionBatch.load(folder):
            batch.resumed = True
            batch.collect(folder)
        prompt = wait_for(folder / "prompt")
        os.execv(sys.argv[3], [*sys.argv[3:], "--", prompt])
    try:
        masks = Redactor.from_session(folder, withheld=WITHHELD)
        if action == "filter":
            # Claude can return a background task while this command still writes.
            regular = stat.S_ISREG(os.fstat(sys.stdout.fileno()).st_mode)
            if regular:
                fcntl.lockf(sys.stdout, fcntl.LOCK_EX)
            masks.filter_stream(folder)
        else:
            hook = Hook.model_validate_json(sys.stdin.buffer.read())
            if hook.hook_event_name == "StopFailure":
                publish(
                    folder / "failure",
                    hook.error_details or hook.error or "Claude Code failed",
                )
            else:
                json.dump(handle_hook(folder, hook, masks), sys.stdout)
    except Exception:
        publish(folder / "failure", "Claude Code hook failed")
        # A nonzero hook exit would let Claude use an unfiltered tool result.
        signal.pause()
