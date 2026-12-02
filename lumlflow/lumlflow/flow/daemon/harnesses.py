from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import threading
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import tomli_w

from lumlflow import __version__
from lumlflow.flow.atomic import atomic_write_bytes
from lumlflow.flow.errors import FlowError

SERVER_NAME = "lumlflow"
MANAGED_ENV = "LUMLFLOW_MANAGED"
DAEMON_EXECUTABLE_ENV = "LUMLFLOW_DAEMON_EXECUTABLE"
ACTOR_ENV = "LUMLFLOW_ACTOR"
CONSENT_RECORD_NAME = "agents.json"
# Claude Code reports its file edits through this hook, so the daemon can lock
# a file an agent wrote without blaming the person's own editors for theirs.
WRITE_HOOK_HARNESS = "claude-code"
# Bash is reported before and after it runs: a command does not say which
# files it wrote, so the daemon takes the files changed while it ran. A failed
# command ends with its own event and may have written before it failed.
WRITE_HOOK_MATCHERS = {
    "PreToolUse": "Bash",
    "PostToolUse": "Edit|Write|MultiEdit|NotebookEdit|Bash",
    "PostToolUseFailure": "Bash",
}
WRITE_HOOK_VERB = ("agent", "wrote")

Platform = Literal["linux", "darwin", "win32"]
PathBase = Literal["home", "appdata", "codex_home"]


class ConfigShape(StrEnum):
    MCP_SERVERS = "mcpServers"
    VSCODE_SERVERS = "servers"
    OPENCODE = "mcp"
    TOML = "toml"


class EntryState(StrEnum):
    NOT_SET_UP = "not set up"
    SET_UP = "set up"
    OUT_OF_DATE = "out of date"
    BROKEN = "broken"
    REMOVED_BY_YOU = "removed by you"
    OTHER_BUILD = "set up for another lumlflow"


class HarnessConfigError(FlowError):
    pass


class ConsentRequired(HarnessConfigError):
    """A write this Flow has no consent for: refused, never a quiet no-op."""


@dataclass(frozen=True)
class ConfigPath:
    base: PathBase
    relative: str
    platforms: tuple[Platform, ...] = ()

    def resolve(
        self,
        *,
        home: Path,
        platform: Platform,
        environment: Mapping[str, str],
    ) -> Path | None:
        if self.platforms and platform not in self.platforms:
            return None
        if self.base == "appdata":
            root = Path(environment.get("APPDATA", home / "AppData" / "Roaming"))
        elif self.base == "codex_home":
            root = Path(environment.get("CODEX_HOME", home / ".codex"))
        else:
            root = home
        return root / self.relative


@dataclass(frozen=True)
class Harness:
    id: str
    display_name: str
    binaries: tuple[str, ...]
    detection_paths: tuple[ConfigPath, ...]
    config_paths: tuple[ConfigPath, ...]
    shape: ConfigShape | None
    cwd_is_project: bool | None
    environment_marker: str | None
    shell: bool
    post_write_hint: str
    config_hint: str
    verification: tuple[str, ...]
    stdio_type: str | None = None
    tools: tuple[str, ...] | None = None
    client_names: tuple[str, ...] = ()

    @property
    def writer(self) -> ConfigShape | None:
        return self.shape

    def config_path(
        self,
        *,
        home: Path | None = None,
        platform: str | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> Path | None:
        resolved_home = home or Path.home()
        resolved_platform = _platform(platform)
        resolved_environment = environment if environment is not None else os.environ
        for location in self.config_paths:
            path = location.resolve(
                home=resolved_home,
                platform=resolved_platform,
                environment=resolved_environment,
            )
            if path is not None:
                return path
        return None


_DOCS_SCHEME = "https://"

# Each writable row records the current vendor documentation that establishes
# its user-level path and shape. Marker sources are included only where a vendor
# documents a variable inherited by commands the agent runs.
HARNESSES: list[Harness] = [
    Harness(
        id="claude-code",
        display_name="Claude Code",
        binaries=("claude",),
        detection_paths=(ConfigPath("home", ".claude"),),
        config_paths=(ConfigPath("home", ".claude.json"),),
        shape=ConfigShape.MCP_SERVERS,
        cwd_is_project=True,
        environment_marker="CLAUDECODE",
        shell=True,
        post_write_hint="approve the server when Claude Code asks",
        config_hint="~/.claude.json",
        verification=(
            f"{_DOCS_SCHEME}code.claude.com/docs/en/mcp#mcp-installation-scopes",
            f"{_DOCS_SCHEME}code.claude.com/docs/en/plugin-hints",
        ),
    ),
    Harness(
        id="claude-desktop",
        display_name="Claude Desktop",
        binaries=(),
        detection_paths=(
            ConfigPath(
                "home",
                "Library/Application Support/Claude",
                ("darwin",),
            ),
            ConfigPath("appdata", "Claude", ("win32",)),
        ),
        config_paths=(
            ConfigPath(
                "home",
                "Library/Application Support/Claude/claude_desktop_config.json",
                ("darwin",),
            ),
            ConfigPath(
                "appdata",
                "Claude/claude_desktop_config.json",
                ("win32",),
            ),
        ),
        shape=ConfigShape.MCP_SERVERS,
        cwd_is_project=False,
        environment_marker=None,
        shell=False,
        post_write_hint="restart Claude Desktop",
        config_hint="Claude Desktop's claude_desktop_config.json",
        verification=(
            f"{_DOCS_SCHEME}py.sdk.modelcontextprotocol.io/get-started/real-host/#claude-desktop",
        ),
    ),
    Harness(
        id="cursor",
        display_name="Cursor",
        binaries=("cursor-agent", "cursor"),
        detection_paths=(ConfigPath("home", ".cursor"),),
        config_paths=(ConfigPath("home", ".cursor/mcp.json"),),
        shape=ConfigShape.MCP_SERVERS,
        cwd_is_project=True,
        environment_marker="CURSOR_AGENT",
        shell=True,
        post_write_hint="restart Cursor",
        config_hint="~/.cursor/mcp.json",
        verification=(
            f"{_DOCS_SCHEME}docs.cursor.com/context/model-context-protocol#configuration-locations",
            f"{_DOCS_SCHEME}docs.cursor.com/en/agent/terminal#disable-heavy-prompts-for-agent-sessions",
        ),
    ),
    Harness(
        id="windsurf",
        display_name="Windsurf",
        binaries=("windsurf",),
        detection_paths=(ConfigPath("home", ".codeium/windsurf"),),
        config_paths=(ConfigPath("home", ".codeium/windsurf/mcp_config.json"),),
        shape=ConfigShape.MCP_SERVERS,
        cwd_is_project=True,
        environment_marker=None,
        shell=False,
        post_write_hint="restart Windsurf",
        config_hint="~/.codeium/windsurf/mcp_config.json",
        verification=(
            f"{_DOCS_SCHEME}docs.windsurf.com/windsurf/cascade/mcp#mcp-config-json",
        ),
    ),
    Harness(
        id="vscode",
        display_name="VS Code (Copilot)",
        binaries=("code",),
        detection_paths=(
            ConfigPath("home", ".config/Code/User", ("linux",)),
            ConfigPath("home", "Library/Application Support/Code/User", ("darwin",)),
            ConfigPath("appdata", "Code/User", ("win32",)),
        ),
        config_paths=(
            ConfigPath("home", ".config/Code/User/mcp.json", ("linux",)),
            ConfigPath(
                "home", "Library/Application Support/Code/User/mcp.json", ("darwin",)
            ),
            ConfigPath("appdata", "Code/User/mcp.json", ("win32",)),
        ),
        shape=ConfigShape.VSCODE_SERVERS,
        cwd_is_project=True,
        environment_marker=None,
        shell=False,
        post_write_hint="restart VS Code",
        config_hint="the user profile's mcp.json",
        verification=(
            f"{_DOCS_SCHEME}code.visualstudio.com/docs/agent-customization/mcp-servers#_configure-the-mcpjson-file",
            f"{_DOCS_SCHEME}learn.microsoft.com/microsoft-365/admin/manage/mrc-mcp#configure-your-editor",
        ),
        stdio_type="stdio",
    ),
    Harness(
        id="codex",
        display_name="Codex CLI",
        binaries=("codex",),
        detection_paths=(ConfigPath("codex_home", ""),),
        config_paths=(ConfigPath("codex_home", "config.toml"),),
        shape=ConfigShape.TOML,
        cwd_is_project=True,
        environment_marker=None,
        shell=True,
        post_write_hint="restart Codex",
        config_hint="$CODEX_HOME/config.toml (normally ~/.codex/config.toml)",
        client_names=("codex-mcp-client",),
        verification=(
            f"{_DOCS_SCHEME}developers.openai.com/codex/config-basic/#configuration-precedence",
            f"{_DOCS_SCHEME}developers.openai.com/codex/mcp/#configure-with-configtoml",
            f"{_DOCS_SCHEME}developers.openai.com/codex/config-advanced/#config-and-state-locations",
        ),
    ),
    Harness(
        id="gemini",
        display_name="Gemini CLI",
        binaries=("gemini",),
        detection_paths=(ConfigPath("home", ".gemini"),),
        config_paths=(ConfigPath("home", ".gemini/settings.json"),),
        shape=ConfigShape.MCP_SERVERS,
        cwd_is_project=True,
        environment_marker="GEMINI_CLI",
        shell=True,
        post_write_hint="restart Gemini CLI",
        config_hint="~/.gemini/settings.json",
        verification=(
            f"{_DOCS_SCHEME}github.com/google-gemini/gemini-cli/blob/main/docs/reference/configuration.md#settings-files",
            f"{_DOCS_SCHEME}github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md#configure-the-mcp-server-in-settingsjson",
            f"{_DOCS_SCHEME}github.com/google-gemini/gemini-cli/blob/main/docs/reference/commands.md#shell-mode-and-passthrough-commands-",
        ),
    ),
    Harness(
        id="opencode",
        display_name="OpenCode",
        binaries=("opencode",),
        detection_paths=(ConfigPath("home", ".config/opencode"),),
        config_paths=(ConfigPath("home", ".config/opencode/opencode.json"),),
        shape=ConfigShape.OPENCODE,
        cwd_is_project=True,
        environment_marker=None,
        shell=True,
        post_write_hint="restart OpenCode",
        config_hint="~/.config/opencode/opencode.json",
        verification=(
            f"{_DOCS_SCHEME}opencode.ai/docs/config/#global",
            f"{_DOCS_SCHEME}opencode.ai/docs/mcp-servers/#local",
        ),
        stdio_type="local",
    ),
    Harness(
        id="copilot",
        display_name="Copilot CLI",
        binaries=("copilot",),
        detection_paths=(ConfigPath("home", ".copilot"),),
        config_paths=(ConfigPath("home", ".copilot/mcp-config.json"),),
        shape=ConfigShape.MCP_SERVERS,
        cwd_is_project=True,
        environment_marker=None,
        shell=True,
        post_write_hint="restart Copilot CLI",
        config_hint="~/.copilot/mcp-config.json",
        verification=(
            f"{_DOCS_SCHEME}docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers#editing-the-configuration-file",
            f"{_DOCS_SCHEME}docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#mcp-server-configuration",
        ),
        stdio_type="local",
        tools=("*",),
    ),
    Harness(
        id="jetbrains-ai",
        display_name="JetBrains AI Assistant",
        binaries=("idea", "pycharm", "webstorm"),
        detection_paths=(
            ConfigPath("home", ".config/JetBrains", ("linux",)),
            ConfigPath("home", "Library/Application Support/JetBrains", ("darwin",)),
            ConfigPath("appdata", "JetBrains", ("win32",)),
        ),
        config_paths=(),
        shape=None,
        cwd_is_project=None,
        environment_marker=None,
        shell=False,
        post_write_hint="add the snippet in JetBrains AI Assistant",
        config_hint="Settings > Tools > AI Assistant > Model Context Protocol (MCP)",
        verification=(
            f"{_DOCS_SCHEME}jetbrains.com/help/ai-assistant/mcp.html#connect-to-an-mcp-server",
        ),
    ),
]

HARNESS_REGISTRY = HARNESSES


@dataclass(frozen=True)
class OtherBuild:
    path: str
    version: str | None


@dataclass(frozen=True)
class EntryStatus:
    state: EntryState
    other_build: OtherBuild | None = None


@dataclass(frozen=True)
class WriteResult:
    path: Path
    changed: bool
    entry: dict[str, Any]


@dataclass
class _Preferences:
    consented: set[str]
    removed: set[str]


def harness_by_id(harness_id: str) -> Harness:
    for harness in HARNESSES:
        if harness.id == harness_id:
            return harness
    raise HarnessConfigError(f"unknown agent harness `{harness_id}`")


def shell_actor(environment: Mapping[str, str] | None = None) -> str:
    inherited = environment if environment is not None else os.environ
    explicit = inherited.get(ACTOR_ENV, "").strip()
    if explicit:
        return explicit
    for harness in HARNESSES:
        marker = harness.environment_marker
        if marker is not None and marker in inherited:
            return harness.id
    return "user"


def client_harness_id(name: str) -> str | None:
    normalized = _normalized_name(name)
    if not normalized:
        return None
    for harness in HARNESSES:
        if normalized in {
            _normalized_name(harness.id),
            _normalized_name(harness.display_name),
            *(_normalized_name(alias) for alias in harness.client_names),
        }:
            return harness.id
    return None


def _normalized_name(name: str) -> str:
    return "".join(character for character in name.casefold() if character.isalnum())


def resolve_executable(running_executable: str | Path) -> str:
    """Never bare: a harness resolves a bare name on its own PATH, which may
    find another lumlflow than the one this process sees first.

    On Windows a console script reports `sys.argv[0]` without its `.exe`, and
    no file sits at that bare path, so the entry would point at nothing and
    read back as broken. The `.exe` next to it is the file to register."""
    path = Path(running_executable)
    if sys.platform == "win32" and not path.suffix:
        with_exe = path.with_name(f"{path.name}.exe")
        if with_exe.is_file():
            path = with_exe
    return str(path.resolve())


def resolve_command(running_executable: str | Path) -> tuple[str, ...]:
    """`python -m lumlflow.flow.daemon` and the like are not commands a harness
    can launch, so this interpreter's own entry point stands in for them."""
    running = Path(running_executable)
    if _is_lumlflow_command(running.name):
        return (resolve_executable(running),)
    interpreter = Path(sys.executable)
    for name in (SERVER_NAME, f"{SERVER_NAME}.exe"):
        sibling = interpreter.with_name(name)
        if sibling.is_file():
            return (resolve_executable(sibling),)
    return (str(interpreter.absolute()), "-m", "lumlflow.cli")


def detected_harnesses(
    *,
    home: Path | None = None,
    platform: str | None = None,
    environment: Mapping[str, str] | None = None,
    search_path: str | None = None,
) -> list[Harness]:
    return [
        harness
        for harness in HARNESSES
        if is_detected(
            harness,
            home=home,
            platform=platform,
            environment=environment,
            search_path=search_path,
        )
    ]


def is_detected(
    harness: Harness,
    *,
    home: Path | None = None,
    platform: str | None = None,
    environment: Mapping[str, str] | None = None,
    search_path: str | None = None,
) -> bool:
    resolved_home = home or Path.home()
    resolved_platform = _platform(platform)
    resolved_environment = environment if environment is not None else os.environ
    path = search_path if search_path is not None else resolved_environment.get("PATH")
    if any(shutil.which(binary, path=path) for binary in harness.binaries):
        return True
    return any(
        resolved is not None and resolved.exists()
        for location in harness.detection_paths
        if (
            resolved := location.resolve(
                home=resolved_home,
                platform=resolved_platform,
                environment=resolved_environment,
            )
        )
        is not None
    )


def desired_entry(
    harness: Harness,
    *,
    executable: str | Sequence[str],
    version: str = __version__,
) -> dict[str, Any]:
    marker = {MANAGED_ENV: version}
    command = _argv(executable)
    if harness.shape == ConfigShape.OPENCODE:
        return {
            "type": harness.stdio_type or "local",
            "command": [*command, "mcp"],
            "environment": marker,
        }
    entry: dict[str, Any] = {"command": command[0], "args": [*command[1:], "mcp"]}
    if harness.stdio_type is not None:
        entry = {"type": harness.stdio_type, **entry}
    entry["env"] = marker
    if harness.tools is not None:
        entry["tools"] = list(harness.tools)
    return entry


def config_snippet(
    harness: Harness,
    *,
    executable: str | Sequence[str],
    version: str = __version__,
) -> str:
    shape = harness.shape or ConfigShape.MCP_SERVERS
    document = _document_with_entry(
        shape, desired_entry(harness, executable=executable, version=version)
    )
    return _serialize(document, shape).decode("utf-8")


def read_config(
    harness: Harness,
    *,
    home: Path | None = None,
    platform: str | None = None,
    environment: Mapping[str, str] | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    config_path = _config_path(
        harness,
        home=home,
        platform=platform,
        environment=environment,
        override=path,
    )
    if not config_path.exists():
        return {}
    return _parse(config_path.read_bytes(), harness.shape, config_path)


def entry_state(
    harness: Harness,
    *,
    executable: str | Sequence[str],
    version: str = __version__,
    home: Path | None = None,
    platform: str | None = None,
    environment: Mapping[str, str] | None = None,
    path: Path | None = None,
    search_path: str | None = None,
) -> EntryState:
    return entry_status(
        harness,
        executable=executable,
        version=version,
        home=home,
        platform=platform,
        environment=environment,
        path=path,
        search_path=search_path,
    ).state


def entry_status(
    harness: Harness,
    *,
    executable: str | Sequence[str],
    version: str = __version__,
    home: Path | None = None,
    platform: str | None = None,
    environment: Mapping[str, str] | None = None,
    path: Path | None = None,
    search_path: str | None = None,
) -> EntryStatus:
    document = read_config(
        harness,
        home=home,
        platform=platform,
        environment=environment,
        path=path,
    )
    section = _section(document, harness.shape, create=False)
    owned = [(name, entry) for name, entry in section.items() if is_owned(name, entry)]
    if not owned:
        return EntryStatus(EntryState.NOT_SET_UP)
    resolved_environment = environment if environment is not None else os.environ
    environment_path = resolved_environment.get("PATH")
    effective_search_path = search_path if search_path is not None else environment_path
    desired = desired_entry(harness, executable=executable, version=version)
    if owned != [(SERVER_NAME, desired)]:
        ours = _locate(_argv(executable)[0], effective_search_path)
        for _, entry in owned:
            other = _other_build(entry, ours, effective_search_path, version)
            if other is not None:
                return EntryStatus(EntryState.OTHER_BUILD, other)
        return EntryStatus(EntryState.OUT_OF_DATE)
    if any(
        not _entry_command_exists(entry, effective_search_path) for _, entry in owned
    ):
        return EntryStatus(EntryState.BROKEN)
    return EntryStatus(EntryState.SET_UP)


def entry_command_path(entry: object, search_path: str | None) -> Path | None:
    command = _entry_command(entry)
    if command is None:
        return None
    located = _locate(command, search_path)
    return located.resolve() if located is not None else None


def write_config(
    harness: Harness,
    *,
    executable: str | Sequence[str],
    version: str = __version__,
    home: Path | None = None,
    platform: str | None = None,
    environment: Mapping[str, str] | None = None,
    path: Path | None = None,
) -> WriteResult:
    config_path = _config_path(
        harness,
        home=home,
        platform=platform,
        environment=environment,
        override=path,
    )
    existing = config_path.read_bytes() if config_path.exists() else None
    desired = desired_entry(harness, executable=executable, version=version)
    rendered = _render_config_update(harness, desired, existing, config_path)
    if rendered is None:
        return WriteResult(path=config_path, changed=False, entry=desired)
    backup = config_path.with_name(f"{config_path.name}.bak")
    if existing is not None and not backup.exists():
        atomic_write_bytes(backup, existing)
    latest = config_path.read_bytes() if config_path.exists() else None
    rendered = _render_config_update(harness, desired, latest, config_path)
    if rendered is None:
        return WriteResult(path=config_path, changed=False, entry=desired)
    atomic_write_bytes(config_path, rendered)
    return WriteResult(path=config_path, changed=True, entry=desired)


def remove_config(
    harness: Harness,
    *,
    home: Path | None = None,
    platform: str | None = None,
    environment: Mapping[str, str] | None = None,
    path: Path | None = None,
) -> WriteResult:
    config_path = _config_path(
        harness,
        home=home,
        platform=platform,
        environment=environment,
        override=path,
    )
    existing = config_path.read_bytes() if config_path.exists() else None
    rendered = _render_config_removal(harness, existing, config_path)
    if rendered is None:
        return WriteResult(path=config_path, changed=False, entry={})
    backup = config_path.with_name(f"{config_path.name}.bak")
    if existing is not None and not backup.exists():
        atomic_write_bytes(backup, existing)
    latest = config_path.read_bytes() if config_path.exists() else None
    rendered = _render_config_removal(harness, latest, config_path)
    if rendered is None:
        return WriteResult(path=config_path, changed=False, entry={})
    atomic_write_bytes(config_path, rendered)
    return WriteResult(path=config_path, changed=True, entry={})


def write_hook(executable: str | Sequence[str], *, home: Path | None = None) -> None:
    hook = {
        "type": "command",
        "command": shlex.join([*_argv(executable), *WRITE_HOOK_VERB]),
    }
    _update_hooks(
        home, lambda event: {"matcher": WRITE_HOOK_MATCHERS[event], "hooks": [hook]}
    )


def remove_hook(*, home: Path | None = None) -> None:
    _update_hooks(home, lambda event: None)


def _update_hooks(
    home: Path | None, ours: Callable[[str], dict[str, Any] | None]
) -> None:
    path = (home or Path.home()) / ".claude" / "settings.json"
    # A settings file managed as a link is updated where it points, so the
    # link keeps following the person's managed copy.
    if path.is_symlink():
        path = path.resolve()
    try:
        document = json.loads(path.read_bytes()) if path.exists() else {}
    except ValueError as error:
        raise HarnessConfigError(f"`{path}` is not valid JSON") from error
    hooks = document.get("hooks", {}) if isinstance(document, dict) else None
    if not isinstance(hooks, dict):
        raise HarnessConfigError(f"`{path}` has unexpected hooks")
    hooks = dict(hooks)
    for event in WRITE_HOOK_MATCHERS:
        groups = hooks.pop(event, [])
        if not isinstance(groups, list):
            raise HarnessConfigError(f"`{path}` has unexpected {event} hooks")
        groups = [
            kept for group in groups if (kept := _without_ours(group)) is not None
        ]
        if (group := ours(event)) is not None:
            groups.append(group)
        if groups:
            hooks[event] = groups
    updated = {key: value for key, value in document.items() if key != "hooks"}
    if hooks:
        updated["hooks"] = hooks
    if updated != document:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(path, (json.dumps(updated, indent=2) + "\n").encode())


def _without_ours(group: object) -> object:
    """A matcher group without lumlflow's command, or None when that command
    was all it held. The person's commands and the group's settings stay."""
    hooks = group.get("hooks") if isinstance(group, dict) else None
    if not isinstance(group, dict) or not isinstance(hooks, list):
        return group
    theirs = [hook for hook in hooks if not _our_hook(hook)]
    if len(theirs) == len(hooks):
        return group
    return {**group, "hooks": theirs} if theirs else None


def _our_hook(hook: object) -> bool:
    return (
        isinstance(hook, dict)
        and str(hook.get("command", "")).endswith(shlex.join(WRITE_HOOK_VERB))
        and SERVER_NAME in str(hook.get("command", ""))
    )


def is_owned(name: str, entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    env = entry.get("env") or entry.get("environment")
    if isinstance(env, dict) and MANAGED_ENV in env:
        return True
    return name == SERVER_NAME and _is_lumlflow_command(_entry_command(entry))


def _config_path(
    harness: Harness,
    *,
    home: Path | None,
    platform: str | None,
    environment: Mapping[str, str] | None,
    override: Path | None,
) -> Path:
    if harness.shape is None:
        raise HarnessConfigError(
            f"{harness.display_name} is detect-only; paste the snippet in "
            f"{harness.config_hint}"
        )
    config_path = override or harness.config_path(
        home=home, platform=platform, environment=environment
    )
    if config_path is None:
        raise HarnessConfigError(
            f"{harness.display_name} has no verified user-level config on this platform"
        )
    return config_path


def _parse(
    raw: bytes,
    shape: ConfigShape | None,
    path: Path,
) -> dict[str, Any]:
    try:
        text = raw.decode("utf-8")
        if shape == ConfigShape.TOML:
            parsed = tomllib.loads(text)
        elif shape in {ConfigShape.OPENCODE, ConfigShape.VSCODE_SERVERS}:
            parsed = json.loads(_strip_trailing_commas(_strip_json_comments(text)))
        else:
            parsed = json.loads(text)
    except (
        UnicodeDecodeError,
        ValueError,
        json.JSONDecodeError,
        tomllib.TOMLDecodeError,
    ) as error:
        raise HarnessConfigError(
            f"cannot update {path}: the config file does not parse"
        ) from error
    if not isinstance(parsed, dict):
        raise HarnessConfigError(
            f"cannot update {path}: the config root is not a table"
        )
    return parsed


def _render_config_update(
    harness: Harness,
    desired: dict[str, Any],
    existing: bytes | None,
    path: Path,
) -> bytes | None:
    document = _parse(existing, harness.shape, path) if existing is not None else {}
    section = _section(document, harness.shape, create=True)
    owned = [(name, entry) for name, entry in section.items() if is_owned(name, entry)]
    if owned == [(SERVER_NAME, desired)]:
        return None
    if SERVER_NAME in section and not is_owned(SERVER_NAME, section[SERVER_NAME]):
        raise HarnessConfigError(
            f"cannot set up {harness.display_name}: `{SERVER_NAME}` already names "
            f"an unmanaged server in {path}"
        )
    for name, _entry in owned:
        del section[name]
    section[SERVER_NAME] = desired
    return _serialize(document, harness.shape)


def _render_config_removal(
    harness: Harness,
    existing: bytes | None,
    path: Path,
) -> bytes | None:
    if existing is None:
        return None
    document = _parse(existing, harness.shape, path)
    section = _section(document, harness.shape, create=False)
    owned = [name for name, entry in section.items() if is_owned(name, entry)]
    if not owned:
        return None
    for name in owned:
        del section[name]
    return _serialize(document, harness.shape)


def _strip_json_comments(text: str) -> str:
    output: list[str] = []
    index = 0
    in_string = False
    escaped = False
    while index < len(text):
        char = text[index]
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            output.append(char)
            index += 1
            continue
        next_char = text[index + 1] if index + 1 < len(text) else ""
        if char == "/" and next_char == "/":
            output.extend((" ", " "))
            index += 2
            while index < len(text) and text[index] not in "\r\n":
                output.append(" ")
                index += 1
            continue
        if char == "/" and next_char == "*":
            output.extend((" ", " "))
            index += 2
            while index < len(text):
                if text[index : index + 2] == "*/":
                    output.extend((" ", " "))
                    index += 2
                    break
                output.append(text[index] if text[index] in "\r\n" else " ")
                index += 1
            else:
                raise ValueError("unterminated JSON comment")
            continue
        output.append(char)
        index += 1
    return "".join(output)


def _strip_trailing_commas(text: str) -> str:
    output: list[str] = []
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            output.append(char)
            continue
        if char == ",":
            next_index = index + 1
            while next_index < len(text) and text[next_index].isspace():
                next_index += 1
            if next_index < len(text) and text[next_index] in "}]":
                continue
        output.append(char)
    return "".join(output)


def _section(
    document: dict[str, Any],
    shape: ConfigShape | None,
    *,
    create: bool,
) -> dict[str, Any]:
    if shape is None:
        raise HarnessConfigError("this harness has no writable config shape")
    key = "mcp_servers" if shape == ConfigShape.TOML else str(shape.value)
    value = document.get(key)
    if value is None and create:
        value = {}
        document[key] = value
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise HarnessConfigError(f"the `{key}` config value is not a table")
    return value


def _document_with_entry(shape: ConfigShape, entry: dict[str, Any]) -> dict[str, Any]:
    key = "mcp_servers" if shape == ConfigShape.TOML else shape.value
    return {key: {SERVER_NAME: entry}}


def _serialize(document: dict[str, Any], shape: ConfigShape | None) -> bytes:
    if shape == ConfigShape.TOML:
        return tomli_w.dumps(document).encode("utf-8")
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _entry_command(entry: object) -> str | None:
    if not isinstance(entry, dict):
        return None
    command = entry.get("command")
    if isinstance(command, str):
        return command
    if isinstance(command, list) and command and isinstance(command[0], str):
        return command[0]
    return None


def _is_lumlflow_command(command: str | None) -> bool:
    if command is None:
        return False
    return command.replace("\\", "/").rsplit("/", 1)[-1].lower() in {
        "lumlflow",
        "lumlflow.exe",
    }


def _entry_command_exists(entry: object, search_path: str | None) -> bool:
    command = _entry_command(entry)
    return command is not None and _locate(command, search_path) is not None


def _argv(executable: str | Sequence[str]) -> tuple[str, ...]:
    if isinstance(executable, str):
        return (executable,)
    return tuple(executable)


def _has_separator(command: str) -> bool:
    return Path(command).is_absolute() or "/" in command or "\\" in command


def _locate(command: str, search_path: str | None) -> Path | None:
    if _has_separator(command):
        return Path(command) if Path(command).is_file() else None
    found = shutil.which(command, path=search_path)
    return Path(found) if found is not None else None


def _same_file(first: Path, second: Path) -> bool:
    try:
        return os.path.samefile(first.resolve(), second.resolve())
    except OSError:
        return False


def _other_build(
    entry: object, ours: Path | None, search_path: str | None, version: str
) -> OtherBuild | None:
    """The marker says which version wrote the entry, not which one it runs, so
    the version comes from the install the command lives in when it can. A bare
    name resolves on the harness's PATH, not ours, so only its marker counts."""
    command = _entry_command(entry)
    if ours is None or command is None:
        return None
    marker = _entry_marker(entry)
    if not _has_separator(command):
        return None if marker == version else OtherBuild(path=command, version=marker)
    theirs = _locate(command, search_path)
    if theirs is None or _same_build(theirs, ours):
        return None
    environment = _build_directory(theirs)
    installed = _installed_version(environment) if environment is not None else None
    if installed is None and marker != version:
        installed = marker
    return OtherBuild(path=str(theirs.resolve()), version=installed)


def _same_build(first: Path, second: Path) -> bool:
    if _same_file(first, second):
        return True
    first_build = _build_directory(first)
    second_build = _build_directory(second)
    if first_build is None or second_build is None:
        return False
    try:
        return os.path.samefile(first_build, second_build)
    except OSError:
        return False


def _build_directory(command: Path) -> Path | None:
    """Where the interpreter lives, unresolved: a virtualenv's python is a
    symlink to a shared base interpreter, so resolving it would merge builds."""
    interpreter = (
        _shebang_interpreter(command) if _is_lumlflow_command(command.name) else command
    )
    if interpreter is None or not interpreter.name.lower().startswith("python"):
        return None
    return Path(os.path.abspath(interpreter)).parent


def _shebang_interpreter(script: Path) -> Path | None:
    try:
        with script.open("rb") as handle:
            first = handle.readline(1024)
    except OSError:
        return None
    if not first.startswith(b"#!"):
        return None
    words = first[2:].decode("utf-8", errors="replace").split()
    return Path(words[0]) if words else None


def _installed_version(build: Path) -> str | None:
    found = {
        candidate.name.removeprefix(f"{SERVER_NAME}-").removesuffix(".dist-info")
        for root, pattern in (
            (build.parent, f"lib/python*/site-packages/{SERVER_NAME}-*.dist-info"),
            (build.parent, f"Lib/site-packages/{SERVER_NAME}-*.dist-info"),
            (build, f"Lib/site-packages/{SERVER_NAME}-*.dist-info"),
        )
        for candidate in root.glob(pattern)
    }
    return found.pop() if len(found) == 1 else None


def _entry_marker(entry: object) -> str | None:
    if not isinstance(entry, dict):
        return None
    env = entry.get("env") or entry.get("environment")
    marker = env.get(MANAGED_ENV) if isinstance(env, dict) else None
    return marker if isinstance(marker, str) else None


class HarnessService:
    def __init__(
        self,
        running_executable: str | Path | None = None,
        *,
        state_directory: Path | None = None,
        home: Path | None = None,
        platform: str | None = None,
        environment: Mapping[str, str] | None = None,
        search_path: str | None = None,
    ) -> None:
        inherited = os.environ.get(DAEMON_EXECUTABLE_ENV)
        self._running_executable = running_executable or inherited or sys.argv[0]
        self._state_directory = state_directory
        self._home = home
        self._platform = platform
        self._environment = dict(environment) if environment is not None else None
        self._search_path_override = search_path
        self._detected: tuple[Harness, ...] | None = None
        self._errors: dict[str, str] = {}
        self._replaced: dict[str, OtherBuild] = {}
        self._lock = threading.RLock()

    @property
    def consent_path(self) -> Path:
        if self._state_directory is not None:
            return self._state_directory / CONSENT_RECORD_NAME
        from lumlflow.flow.daemon import workspace

        return workspace.state_dir() / CONSENT_RECORD_NAME

    def has_consent(self, harness_id: str) -> bool:
        with self._lock:
            return harness_id in self._read_preferences().consented

    def sync(self) -> list[dict[str, Any]]:
        with self._lock:
            preferences = self._read_preferences()
            self._sync(preferences)
            return [
                self._describe(harness, preferences)
                for harness in self._detected_harnesses()
            ]

    def list_harnesses(self) -> list[dict[str, Any]]:
        return self.sync()

    def owned_entries(self) -> list[dict[str, Any]]:
        with self._lock:
            owned: list[dict[str, Any]] = []
            for harness in HARNESSES:
                if not self._can_setup(harness):
                    continue
                try:
                    status = self._entry_status(harness)
                    entry = self._owned_entry(harness)
                except (HarnessConfigError, OSError):
                    continue
                if status.state not in {
                    EntryState.SET_UP,
                    EntryState.OUT_OF_DATE,
                    EntryState.BROKEN,
                    EntryState.OTHER_BUILD,
                }:
                    continue
                config_path = self._config_path(harness)
                assert config_path is not None
                bare = _entry_command(entry)
                command: Path | str | None = (
                    bare
                    if bare is not None and not _has_separator(bare)
                    else entry_command_path(entry, self._search_path())
                )
                owned.append(
                    {
                        "id": harness.id,
                        "display_name": harness.display_name,
                        "state": str(status.state),
                        "config_path": str(config_path),
                        "command_path": str(command) if command else None,
                        "this_build": None
                        if isinstance(command, str)
                        else status.state != EntryState.OTHER_BUILD
                        and command is not None,
                        "other_build": _other_build_fields(status.other_build),
                    }
                )
            return owned

    def setup(self, harness_id: str, *, consent: bool) -> dict[str, Any]:
        with self._lock:
            harness = self._detected_harness(harness_id)
            if not self._can_setup(harness):
                raise HarnessConfigError(
                    f"{harness.display_name} is detect-only; paste the snippet in "
                    f"{harness.config_hint}"
                )
            preferences = self._read_preferences()
            if harness.id not in preferences.consented and not consent:
                config_path = self._config_path(harness)
                raise ConsentRequired(
                    f"{harness.display_name} was not changed: allow lumlflow "
                    f"to update {config_path} first"
                )
            self._errors.pop(harness.id, None)
            self._replaced.pop(harness.id, None)
            try:
                replaced = self._entry_status(harness).other_build
                write_config(
                    harness,
                    executable=self.command,
                    home=self._home,
                    platform=self._platform,
                    environment=self._environment,
                )
                if harness.id == WRITE_HOOK_HARNESS:
                    write_hook(self.command, home=self._home)
            except (HarnessConfigError, OSError) as error:
                self._errors[harness.id] = str(error)
                return self._describe(harness, preferences)
            if replaced is not None:
                self._replaced[harness.id] = replaced
            if harness.id not in preferences.consented:
                preferences.consented.add(harness.id)
                preferences.removed.discard(harness.id)
                self._write_preferences(preferences)
            return self._describe(harness, preferences)

    def remove(self, harness_id: str) -> dict[str, Any]:
        with self._lock:
            harness = self._detected_harness(harness_id)
            if not self._can_setup(harness):
                raise HarnessConfigError(
                    f"{harness.display_name} has no lumlflow-owned entry to remove"
                )
            preferences = self._read_preferences()
            self._errors.pop(harness.id, None)
            try:
                remove_config(
                    harness,
                    home=self._home,
                    platform=self._platform,
                    environment=self._environment,
                )
                if harness.id == WRITE_HOOK_HARNESS:
                    remove_hook(home=self._home)
            except (HarnessConfigError, OSError) as error:
                self._errors[harness.id] = str(error)
                return self._describe(harness, preferences)
            preferences.consented.discard(harness.id)
            preferences.removed.discard(harness.id)
            self._write_preferences(preferences)
            return self._describe(harness, preferences)

    @property
    def command(self) -> tuple[str, ...]:
        return resolve_command(self._running_executable)

    def _sync(self, preferences: _Preferences) -> None:
        """Another build's entry is only reported: two installs rewriting it on
        every daemon start would fight over the user's config."""
        self._errors.clear()
        self._replaced.clear()
        for harness in self._detected_harnesses():
            if (
                harness.id not in preferences.consented
                or harness.id in preferences.removed
                or not self._can_setup(harness)
            ):
                continue
            try:
                state = self._entry_status(harness).state
                if state == EntryState.OUT_OF_DATE:
                    write_config(
                        harness,
                        executable=self.command,
                        home=self._home,
                        platform=self._platform,
                        environment=self._environment,
                    )
                # Installs set up before the hook existed get it here.
                if harness.id == WRITE_HOOK_HARNESS and state in {
                    EntryState.SET_UP,
                    EntryState.OUT_OF_DATE,
                }:
                    write_hook(self.command, home=self._home)
            except (HarnessConfigError, OSError) as error:
                self._errors[harness.id] = str(error)

    def _describe(self, harness: Harness, preferences: _Preferences) -> dict[str, Any]:
        consented = harness.id in preferences.consented
        error = self._errors.get(harness.id)
        state = EntryState.NOT_SET_UP
        other_build: OtherBuild | None = None
        if self._can_setup(harness):
            try:
                status = self._entry_status(harness)
                state, other_build = status.state, status.other_build
            except (HarnessConfigError, OSError) as failure:
                error = error or str(failure)
                state = EntryState.OUT_OF_DATE if consented else EntryState.NOT_SET_UP
        if harness.id in preferences.removed:
            state = EntryState.REMOVED_BY_YOU
        elif consented and state == EntryState.NOT_SET_UP and error is None:
            state = EntryState.REMOVED_BY_YOU

        can_setup = self._can_setup(harness)
        action: str | None = None
        if can_setup and state in {EntryState.OUT_OF_DATE, EntryState.OTHER_BUILD}:
            action = "update"
        elif can_setup and state in {
            EntryState.NOT_SET_UP,
            EntryState.REMOVED_BY_YOU,
        }:
            action = "setup"
        config_path = self._config_path(harness)
        shown_path = (
            str(config_path) if config_path is not None else harness.config_hint
        )
        consent_required = can_setup and not consented
        return {
            "id": harness.id,
            "display_name": harness.display_name,
            "state": str(state),
            "config_path": shown_path,
            "snippet": config_snippet(harness, executable=self.command),
            "command": shlex.join(self.command),
            "other_build": _other_build_fields(other_build),
            "replaced_build": _other_build_fields(self._replaced.get(harness.id)),
            "can_setup": can_setup,
            "action": action,
            "consent_required": consent_required,
            "consent_prompt": (
                f"Allow lumlflow to update {shown_path} and keep its entry current?"
                if consent_required
                else None
            ),
            "post_write_hint": harness.post_write_hint,
            "shell": harness.shell,
            "shell_hint": (
                "also works without setup: run `lumlflow guide` in it"
                if harness.shell
                else None
            ),
            "error": error,
        }

    def _entry_status(self, harness: Harness) -> EntryStatus:
        return entry_status(
            harness,
            executable=self.command,
            home=self._home,
            platform=self._platform,
            environment=self._environment,
            search_path=self._search_path(),
        )

    def _owned_entry(self, harness: Harness) -> object:
        document = read_config(
            harness,
            home=self._home,
            platform=self._platform,
            environment=self._environment,
        )
        section = _section(document, harness.shape, create=False)
        return next(
            (entry for name, entry in section.items() if is_owned(name, entry)),
            None,
        )

    def _detected_harnesses(self) -> tuple[Harness, ...]:
        if self._detected is None:
            self._detected = tuple(
                detected_harnesses(
                    home=self._home,
                    platform=self._platform,
                    environment=self._environment,
                    search_path=self._search_path(),
                )
            )
        return self._detected

    def _detected_harness(self, harness_id: str) -> Harness:
        harness = harness_by_id(harness_id)
        if harness not in self._detected_harnesses():
            raise HarnessConfigError(
                f"agent harness `{harness_id}` is not detected on this machine"
            )
        return harness

    def _config_path(self, harness: Harness) -> Path | None:
        return harness.config_path(
            home=self._home,
            platform=self._platform,
            environment=self._environment,
        )

    def _can_setup(self, harness: Harness) -> bool:
        return harness.writer is not None and self._config_path(harness) is not None

    def _search_path(self) -> str | None:
        if self._search_path_override is not None:
            return self._search_path_override
        environment = self._environment if self._environment is not None else os.environ
        return environment.get("PATH")

    def _read_preferences(self) -> _Preferences:
        path = self.consent_path
        if not path.exists():
            return _Preferences(consented=set(), removed=set())
        try:
            document = json.loads(path.read_text("utf-8"))
            consented = document["consented"]
            removed = document["removed"]
        except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError) as error:
            raise HarnessConfigError(
                f"cannot read agent setup consent from {path}"
            ) from error
        if not (
            isinstance(consented, list)
            and all(isinstance(value, str) for value in consented)
            and isinstance(removed, list)
            and all(isinstance(value, str) for value in removed)
        ):
            raise HarnessConfigError(f"cannot read agent setup consent from {path}")
        return _Preferences(consented=set(consented), removed=set(removed))

    def _write_preferences(self, preferences: _Preferences) -> None:
        body = json.dumps(
            {
                "consented": sorted(preferences.consented),
                "removed": sorted(preferences.removed),
            },
            indent=2,
            sort_keys=True,
        ).encode("utf-8")
        atomic_write_bytes(self.consent_path, body + b"\n")
        self.consent_path.chmod(0o600)


def _other_build_fields(other: OtherBuild | None) -> dict[str, Any] | None:
    if other is None:
        return None
    return {"path": other.path, "version": other.version}


def _platform(platform: str | None) -> Platform:
    value = platform or sys.platform
    if value.startswith("win") or value.startswith("cygwin"):
        return "win32"
    if value == "darwin":
        return "darwin"
    return "linux"
