import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from pydantic import BaseModel, JsonValue

from luml_session_runner.access import missing_login, refuse_login_secrets
from luml_session_runner.files import (
    emit,
    publish,
    read_context,
    read_session_file,
    turn_feedback,
    wait_for,
)
from luml_session_runner.redaction import Redactor, install_shell_filter

MODULE = [sys.executable, "-P", "-m", "luml_session_runner.opencode"]
PROVIDERS = {
    "OPENCODE_API_KEY": "opencode",
    "OPENCODE_GO_API_KEY": "opencode-go",
    "ANTHROPIC_API_KEY": "anthropic",
    "OPENAI_API_KEY": "openai",
    "GOOGLE_GENERATIVE_AI_API_KEY": "google",
    "OPENROUTER_API_KEY": "openrouter",
}
TITLE = "OpenCode"
LOGINS = tuple(PROVIDERS)


def has_transcript(folder: Path) -> bool:
    database = folder / "home/.local/share/opencode/opencode.db"
    try:
        thread = read_session_file(folder / "thread")
        return bool(
            re.fullmatch("ses_[a-zA-Z0-9]+", thread)
            and database.resolve() == database
            and database.stat().st_size
        )
    except FileNotFoundError:
        return False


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
    binary = binary or shutil.which("opencode")
    if not binary:
        raise ValueError("OpenCode executable not found")
    refuse_login_secrets(env, TITLE, LOGINS)
    if any(
        name == "SHELL" or name.startswith(("OPENCODE_", "XDG_", "BUN_"))
        for name in env
    ):
        raise ValueError("Agent secret conflicts with OpenCode settings")
    provider = next((name for key, name in PROVIDERS.items() if login.get(key)), None)
    if not provider:
        raise ValueError(missing_login(TITLE, LOGINS))
    config = folder / "home/.config/opencode"
    if config.resolve() != config:
        raise ValueError("Invalid OpenCode home")
    # OpenCode installs npm dependencies in writable config directories at startup.
    config.mkdir(mode=0o500, parents=True, exist_ok=True)
    if not has_transcript(folder):
        (folder / "thread").unlink(missing_ok=True)
    install_shell_filter(folder, MODULE)
    return [
        *MODULE,
        "start",
        str(folder),
        str(Path(binary).absolute()),
        str(memory),
        provider,
        *([model] if model else []),
    ]


def start(
    folder: Path, binary: str, memory: Path, provider: str, model: str | None = None
) -> int:
    wait_for(folder / "prompt")
    index = memory / "MEMORY.md"
    settings = {
        "autoupdate": False,
        "share": "disabled",
        "snapshot": False,
        "enabled_providers": [provider],
        "permission": {"*": "allow", "question": "deny"},
        "skills": {"paths": [str(folder / "skills")]},
        "instructions": [str(index if index.is_file() else memory / "*.md")],
        "plugin": [[Path(__file__).with_suffix(".mjs").as_uri(), {"command": MODULE}]],
    }
    if model:
        settings["model"] = model
    tui = {"plugin": [Path(__file__).with_name("opencode_tui.mjs").as_uri()]}
    publish(folder / "opencode.json", json.dumps(settings))
    publish(folder / "tui.json", json.dumps(tui))
    os.environ.update(
        SHELL="/bin/bash",
        OPENCODE_CONFIG=str(folder / "opencode.json"),
        OPENCODE_TUI_CONFIG=str(folder / "tui.json"),
        OPENCODE_DISABLE_AUTOUPDATE="1",
        OPENCODE_DISABLE_PROJECT_CONFIG="1",
        OPENCODE_DISABLE_MODELS_FETCH="1",
    )
    for marker in ("hooks-ready", "prompted"):
        (folder / marker).unlink(missing_ok=True)
    # OpenCode can skip a broken plug-in and leave an idle terminal behind.
    with subprocess.Popen([binary]) as process:
        deadline = time.monotonic() + 60
        while not (folder / "prompted").exists() and process.poll() is None:
            if time.monotonic() >= deadline:
                publish(folder / "failure", "OpenCode plug-in did not start")
                process.kill()
                break
            time.sleep(0.05)
        return process.wait()


class Tool(BaseModel):
    tool: str
    args: dict[str, JsonValue]


def handle_hook(
    folder: Path, action: str, data: JsonValue, masks: Redactor
) -> JsonValue:
    if action in ("idle", "context"):
        return turn_feedback(folder) if action == "idle" else read_context(folder)
    if action == "before":
        call = Tool.model_validate(data)
        args = json.dumps(masks.json(call.args), ensure_ascii=False)
        emit(folder, f"{call.tool} {args}", terminal=False)
        # Bash streams partial output to the terminal before tool.execute.after.
        if call.tool == "bash":
            cmd = call.args.get("command")
            if not isinstance(cmd, str):
                raise ValueError("Invalid OpenCode command")
            return shlex.join([str(folder / "shell"), cmd])
        return None
    filtered = masks.json(data)
    if action == "mask":
        return filtered
    text = filtered.get("output") if isinstance(filtered, dict) else filtered
    if not isinstance(text, str):
        raise ValueError("Invalid OpenCode hook data")
    if text and action != "after-shell":
        emit(folder, text, terminal=False)
    if context := read_context(folder):
        text += "\n" + context
    if isinstance(filtered, dict):
        filtered["output"] = text
        return filtered
    return text


if __name__ == "__main__":
    action, path = sys.argv[1:3]
    folder = Path(path)
    try:
        if action == "start":
            model = sys.argv[6] if len(sys.argv) > 6 else None
            sys.exit(start(folder, sys.argv[3], Path(sys.argv[4]), sys.argv[5], model))
        masks = Redactor.from_session(folder)
        if action == "filter":
            with (folder / "commands.lock").open("a") as commands:
                fcntl.flock(commands, fcntl.LOCK_SH)
                masks.filter_stream(folder)
        else:
            result = handle_hook(folder, action, json.load(sys.stdin), masks)
            json.dump(result, sys.stdout)
    except Exception:
        publish(folder / "failure", "OpenCode hook failed")
        signal.pause()
