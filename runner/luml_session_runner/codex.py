import fcntl
import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from tempfile import gettempdir
from typing import TextIO
from uuid import UUID

from pydantic import BaseModel, JsonValue

from luml_runner_protocol import Text
from luml_session_runner.access import missing_login, refuse_login_secrets
from luml_session_runner.codex_login import login_file
from luml_session_runner.files import (
    emit,
    nofollow,
    pending_inputs,
    publish,
    read_context,
    read_session_file,
    turn_feedback,
    wait_for,
)
from luml_session_runner.redaction import Redactor, install_shell_filter

MODULE = [sys.executable, "-P", "-m", "luml_session_runner.codex"]
TITLE = "Codex"
LOGINS = ("CODEX_AUTH_JSON", "OPENAI_API_KEY")


def has_transcript(folder: Path) -> bool:
    try:
        thread = UUID(read_session_file(folder / "thread"))
    except FileNotFoundError:
        return False
    sessions = folder / "home/.codex/sessions"
    return any(path.stat().st_size for path in sessions.glob(f"*/*/*/*-{thread}.jsonl"))


def login_links(root: Path, config: Path, login: dict[str, str]) -> dict[Path, Path]:
    if subscription := login.get("CODEX_AUTH_JSON"):
        auth = login_file(root, subscription)
        return {
            config / "auth.json": auth,
            config / "auth.lock": auth.with_name("auth.lock"),
        }
    if key := login.get("OPENAI_API_KEY"):
        publish(config / "auth.json", json.dumps({"OPENAI_API_KEY": key}))
        return {}
    raise ValueError(missing_login(TITLE, LOGINS))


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
    binary = binary or shutil.which("codex")
    if not binary:
        raise ValueError("Codex executable not found")
    refuse_login_secrets(env, TITLE, LOGINS)
    if env.keys() & {
        "CODEX_HOME",
        "CODEX_API_KEY",
        "SHELL",
        "CODEX_REFRESH_TOKEN_URL_OVERRIDE",
    }:
        raise ValueError("Agent secret conflicts with Codex settings")
    home = folder / "home"
    config = home / ".codex"
    agents = home / ".agents"
    for path in (config, agents):
        if path.resolve() != path:
            raise ValueError("Invalid Codex home")
        path.mkdir(mode=0o700, exist_ok=True)
    links = {
        agents / "skills": folder / "skills",
        config / "memories": memory,
        **login_links(folder.parents[1], config, login),
    }
    for link, target in links.items():
        link.unlink(missing_ok=True)
        link.symlink_to(target)

    if login.get("CODEX_AUTH_JSON"):
        publish(folder / "codex-refresh-enabled", "")
    # Only the runner's hooks may run without review.
    cwd = folder if (workspaces[0] / ".codex").exists() else workspaces[0]
    args = [
        str(Path(binary).absolute()),
        "--cd",
        str(cwd),
        "--no-daemon",
        # Inline mode keeps the history in the viewer's own scrollback.
        "--no-alt-screen",
        "--dangerously-bypass-approvals-and-sandbox",
        "--dangerously-bypass-hook-trust",
    ]
    resume = has_transcript(folder)
    if not resume:
        # Resume restores the original directories. Newer CLIs reject adding them again.
        additional = workspaces if cwd == folder else workspaces[1:]
        for path in additional:
            args.extend(["--add-dir", str(path)])
    choices = "".join(
        f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
        for key, value in (("model", model), ("model_reasoning_effort", effort))
        if value
    )
    # The plugin sync runs git reset and clean in a staging folder under the home;
    # if that folder loses its .git, git acts on the enclosing repository instead.
    publish(
        config / "config.toml",
        choices + 'cli_auth_credentials_store = "file"\n'
        "check_for_update_on_startup = false\n"
        "features.in_app_updates = false\n"
        "features.shell_snapshot = false\n"
        "features.apps = false\n"
        "features.memories = false\n"
        "features.plugins = false\n"
        "notice.hide_full_access_warning = true\n"
        f'projects.{json.dumps(str(cwd))}.trust_level = "trusted"\n',
    )
    hook = shlex.join([*MODULE, "hook", str(folder)])
    handler = {"type": "command", "command": hook, "timeout": 86400}
    handler_group = [{"hooks": [handler]}]
    # Keep batches of supervisor inputs intact even above the default context limit.
    inputs = [{"hooks": [{**handler, "additionalContextLimit": 0}]}]
    hooks = {
        "UserPromptSubmit": inputs,
        "PreToolUse": handler_group,
        "PostToolUse": inputs,
        "PostModelRequest": handler_group,
        "Stop": handler_group,
    }
    publish(config / "hooks.json", json.dumps({"hooks": hooks}))
    install_shell_filter(folder, MODULE)
    if resume:
        args.extend(["resume", str(UUID(read_session_file(folder / "thread")))])
    return [*MODULE, "start", str(folder), *args]


class Hook(BaseModel):
    hook_event_name: Text
    session_id: UUID | None = None
    transcript_path: Path | None = None
    prompt: str = ""
    tool_name: str = ""
    tool_input: JsonValue = None
    tool_response: JsonValue = None
    last_assistant_message: str | None = None
    status: str = ""
    error: str | None = None


def transcript_messages(folder: Path, path: Path, cursor: TextIO) -> Iterator[str]:
    if not path.is_file():
        return
    if not path.resolve().is_relative_to(folder / "home/.codex/sessions"):
        raise ValueError("Invalid Codex transcript")
    with open(path, "rb", opener=nofollow) as transcript:
        cursor.seek(0)
        transcript.seek(int(cursor.read() or "0"))
        position = transcript.tell()
        while line := transcript.readline():
            if not line.endswith(b"\n"):
                break
            position = transcript.tell()
            entry = json.loads(line)
            item = entry.get("payload", {})
            if entry["type"] == "response_item" and item.get("role") == "assistant":
                for block in item["content"]:
                    if block["type"] == "output_text":
                        yield block["text"]
        cursor.truncate(0)
        cursor.write(str(position))


def log_messages(folder: Path, event: Hook) -> None:
    if not event.transcript_path:
        if event.last_assistant_message:
            emit(folder, event.last_assistant_message, terminal=False)
        return
    offset = folder / f"{event.session_id}.offset"
    latest = offset.with_suffix(".assistant")
    with open(offset, "a+", opener=nofollow) as cursor:
        fcntl.flock(cursor, fcntl.LOCK_EX)
        previous = read_session_file(latest) if latest.exists() else ""
        last = previous
        for text in transcript_messages(folder, event.transcript_path, cursor):
            digest = hashlib.sha256(text.encode()).hexdigest()
            if last != "pending " + digest:
                emit(folder, text, terminal=False)
            last = digest
        # Stop can arrive before the transcript writer completes its last line.
        if text := event.last_assistant_message:
            digest = hashlib.sha256(text.encode()).hexdigest()
            if last.removeprefix("pending ") != digest:
                emit(folder, text, terminal=False)
                last = "pending " + digest
        if last != previous:
            publish(latest, last)


def before_tool(folder: Path, event: Hook, redactor: Redactor) -> dict[str, JsonValue]:
    log_messages(folder, event)
    # A yielded command gets no PostToolUse if the model never polls it.
    if pending_inputs(folder) and (text := read_context(folder, wait=True)):
        return {"decision": "block", "reason": text}
    args = redactor.json(event.tool_input)
    emit(
        folder,
        f"{event.tool_name} {json.dumps(args, ensure_ascii=False)}",
        terminal=False,
    )
    if event.tool_name not in ("Bash", "apply_patch"):
        return {}
    if not isinstance(event.tool_input, dict) or not isinstance(
        cmd := event.tool_input.get("command"), str
    ):
        raise ValueError("Invalid Codex command")
    if event.tool_name == "apply_patch":
        # Native failures skip PostToolUse. Run Codex's helper once and suppress replay.
        patch = subprocess.run(
            ["apply_patch"],
            input=cmd.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        output = redactor.text(patch.stdout.decode(errors="replace"))
        if patch.returncode and output:
            emit(folder, output.rstrip("\n"), terminal=False)
        return {"decision": "block", "reason": output}
    return {
        "hookSpecificOutput": {
            "hookEventName": event.hook_event_name,
            "permissionDecision": "allow",
            "updatedInput": {"command": shlex.join([str(folder / "shell"), cmd])},
        }
    }


def handle_hook(folder: Path, event: Hook, redactor: Redactor) -> dict[str, JsonValue]:
    name = event.hook_event_name
    result: dict[str, JsonValue] = {}
    if name == "UserPromptSubmit":
        emit(folder, event.prompt, terminal=False)
    elif name == "PreToolUse":
        return before_tool(folder, event, redactor)
    elif name == "PostToolUse":
        filtered = redactor.json(event.tool_response)
        if filtered != event.tool_response:
            result = {
                "decision": "block",
                "reason": filtered
                if isinstance(filtered, str)
                else json.dumps(filtered),
            }
    elif name == "Stop":
        log_messages(folder, event)
        return {"decision": "block", "reason": turn_feedback(folder)}
    if name in ("UserPromptSubmit", "PostToolUse") and (text := read_context(folder)):
        result["hookSpecificOutput"] = {
            "hookEventName": name,
            "additionalContext": text,
        }
    return result


if __name__ == "__main__":
    action, path = sys.argv[1:3]
    folder = Path(path)
    if action == "start":
        os.environ.update(CODEX_HOME=str(folder / "home/.codex"), SHELL="/bin/bash")
        # Codex skips installing its apply_patch helper for homes under TMPDIR.
        if folder.is_relative_to(gettempdir()):
            os.environ["TMPDIR"] = "/var/tmp"
        prompt = wait_for(folder / "prompt")
        args = [*sys.argv[3:], "--", prompt]
        if (folder / "codex-refresh-enabled").exists() and os.getenv("CODEX_AUTH_JSON"):
            from luml_session_runner.codex_refresh import launch

            sys.exit(launch(folder, args))
        os.execv(sys.argv[3], args)
    try:
        masks = Redactor.from_session(folder)
        if action == "filter":
            with (folder / "commands.lock").open("a") as commands:
                fcntl.flock(commands, fcntl.LOCK_SH)
                masks.filter_stream(folder)
        else:
            hook = Hook.model_validate_json(sys.stdin.buffer.read())
            if hook.hook_event_name == "UserPromptSubmit" and hook.session_id:
                publish(folder / "thread", str(hook.session_id))
            if hook.hook_event_name == "PostModelRequest" and hook.status == "failed":
                publish(folder / "failure", hook.error or "Codex request failed")
            else:
                json.dump(handle_hook(folder, hook, masks), sys.stdout)
    except Exception:
        publish(folder / "failure", "Codex hook failed")
        # A failed PreToolUse hook would let the unfiltered command run.
        signal.pause()
