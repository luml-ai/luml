"""Which agents are connected, before any of them has touched a flow.

An MCP client announces itself on the handshake (`agent.hello`) over a
connection of its own, and is here for as long as that connection is open and
it has not gone quiet. Nothing of it is written to a journal: presence is what
the daemon can see right now, not something that happened to a flow.

A connected agent is reported only where its working directory says it works:
in a folder that holds its directory, or — for a harness known to start in its
project — in a folder below its directory within the same git repository. Where
the agent's directory is the harness's own and says nothing of the project
(Claude Desktop, JetBrains AI), it is not reported at all, and a directory at or
above the home folder never pairs with what lies below it. The one exception
is a notebook the agent has itself written to: there it is reported wherever it
runs.
"""

import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from lumlflow.flow.daemon import harnesses
from lumlflow.flow.errors import FlowError
from lumlflow.flow.store.flowstore import _git_repo_root

_SHORT = 200
_NAME = 64
_PATH = 4096
_WHOLE_LIMIT = 2**53

Record = dict[str, Any]

_NUMBERED = re.compile(r"^(.*\S) (\d+)$")


def hello_record(params: dict[str, Any]) -> Record:
    """The announcement as the daemon keeps it, or a refusal naming the field."""
    cwd = _text(params, "cwd", limit=_PATH, required=True)
    if not Path(cwd).is_absolute():
        raise FlowError("`cwd` must be an absolute path")
    return {
        "actor": _text(params, "actor", limit=_SHORT, required=True),
        "label": _text(params, "label", limit=_SHORT, required=True),
        "harness": _text(params, "harness", limit=_NAME) or None,
        "client": _text(params, "client", limit=_SHORT) or None,
        "client_version": _text(params, "client_version", limit=_NAME) or None,
        "pid": _whole(params, "pid"),
        "ppid": _whole(params, "ppid"),
        "cwd": cwd,
        "started_at": _whole(params, "started_at"),
    }


def in_directory(records: Iterable[Record], directory: Path) -> list[Record]:
    """The agents that can reach `directory`: working in it or below it, or in
    a folder above it within its git repository."""
    return _reaching(records, directory.resolve(), directory.resolve())


def for_flow(
    records: Iterable[Record],
    flow: Path,
    workspace: Path,
    *,
    worked: Callable[[str], bool] | None = None,
) -> list[Record]:
    """The agents that can reach the notebook at `flow`.

    One working in the notebook's folder or below it, and one known to work in
    its project from a folder that holds the notebook within the notebook's git
    repository — an agent started at the repository root pairs with a notebook
    kept in a subfolder of it. The directory is given relative to the
    notebook's folder either way.

    An agent that has already written to this notebook (`worked` answers for
    its actor) is reported wherever it runs: started in the home folder, it is
    still this notebook's agent. Its directory is not given.
    """
    records = list(records)
    shown = _reaching(records, workspace.resolve(), flow.resolve())
    if worked is None:
        return shown
    seen = {row["actor"] for row in shown}
    for record in records:
        actor = record["actor"]
        if actor in seen or not _cwd_is_project(record.get("harness")):
            continue
        if worked(actor):
            seen.add(actor)
            shown.append(_row(record, ""))
    return _ordered(shown)


def session_name(label: str) -> str | None:
    """The harness's display name for a session label, keeping the number the
    daemon adds to tell two sessions of one harness apart."""
    name = _display_name(harnesses.client_harness_id(label))
    if name is not None:
        return name
    numbered = _NUMBERED.match(label)
    if numbered is None:
        return None
    name = _display_name(harnesses.client_harness_id(numbered[1]))
    return f"{name} {numbered[2]}" if name is not None else None


def _reaching(records: Iterable[Record], root: Path, target: Path) -> list[Record]:
    repo: Path | None = None
    looked = False
    shown: list[Record] = []
    for record in records:
        harness_id = record.get("harness")
        cwd = Path(record["cwd"]).resolve()
        if cwd.is_relative_to(root):
            if _cwd_is_project(harness_id):
                shown.append(_row(record, cwd.relative_to(root).as_posix()))
            continue
        if not target.is_relative_to(cwd) or not _known_project(harness_id):
            continue
        if not looked:
            repo, looked = _git_repo_root(target), True
        if repo is not None and cwd.is_relative_to(repo) and not _holds_home(cwd):
            shown.append(_row(record, Path(os.path.relpath(cwd, root)).as_posix()))
    return _ordered(shown)


def _holds_home(directory: Path) -> bool:
    try:
        home = Path.home().resolve()
    except RuntimeError:
        return directory == Path(directory.anchor)
    return home.is_relative_to(directory)


def _cwd_is_project(harness_id: str | None) -> bool:
    if not harness_id:
        return True
    try:
        return harnesses.harness_by_id(harness_id).cwd_is_project is True
    except FlowError:
        return True


def _known_project(harness_id: str | None) -> bool:
    if not harness_id:
        return False
    try:
        return harnesses.harness_by_id(harness_id).cwd_is_project is True
    except FlowError:
        return False


def _row(record: Record, cwd: str) -> Record:
    harness_id = record.get("harness")
    return {
        "actor": record["actor"],
        "label": record["label"],
        "harness": harness_id,
        "harness_name": _display_name(harness_id),
        "started_at": record["started_at"],
        "cwd": cwd,
    }


def _display_name(harness_id: str | None) -> str | None:
    if not harness_id:
        return None
    try:
        return harnesses.harness_by_id(harness_id).display_name
    except FlowError:
        return None


def _ordered(rows: list[Record]) -> list[Record]:
    return sorted(rows, key=lambda row: (row["started_at"], row["actor"]))


def _text(
    params: dict[str, Any], name: str, *, limit: int, required: bool = False
) -> str:
    value = params.get(name)
    if value is None or value == "":
        if required:
            raise FlowError(f"`agent.hello` needs `{name}`")
        return ""
    if not isinstance(value, str):
        raise FlowError(f"`{name}` must be text")
    value = value.strip()
    if required and not value:
        raise FlowError(f"`agent.hello` needs `{name}`")
    if len(value) > limit:
        raise FlowError(f"`{name}` is longer than {limit} characters")
    return value


def _whole(params: dict[str, Any], name: str) -> int:
    value = params.get(name)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value < _WHOLE_LIMIT
    ):
        raise FlowError(f"`{name}` must be a whole number")
    return value
