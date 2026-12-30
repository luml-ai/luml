import asyncio
import contextlib
import logging
import os
import shutil
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any, Literal, get_args

from lumlflow.flow.daemon import (
    envs,
    files,
    handoff,
    harnesses,
    presence,
    queries,
    workspace,
)
from lumlflow.flow.daemon.file_watcher import FileWatcher, Sessions
from lumlflow.flow.daemon.hub import FlowSession, Hub
from lumlflow.flow.daemon.projections import Projection
from lumlflow.flow.daemon.workspace import FlowRef
from lumlflow.flow.dsl import loader, portable, scaffold
from lumlflow.flow.dsl.accept import PLACEHOLDER_SLUG, AcceptedCell, Batch
from lumlflow.flow.dsl.portable import PortableCell
from lumlflow.flow.errors import (
    CellClaimed,
    EditConflict,
    FlowError,
    FlowNotFound,
    FlowOpenElsewhere,
    LaneMoved,
    NotAFile,
    ValueNotStored,
)
from lumlflow.flow.ids import new_ulid
from lumlflow.flow.scheduler.planner import Plan, Preflight, reading_order, split_target
from lumlflow.flow.scheduler.queue import RunOutcome
from lumlflow.flow.store import gc
from lumlflow.flow.store.flowstore import FlowStore, store_dir
from lumlflow.flow.store.index import MaterializationRow, VersionRow
from lumlflow.flow.store.models import (
    AgentBegin,
    AgentEnd,
    CellsOrdered,
    OutputRecord,
    Reactivity,
)

_FENCED = frozenset(
    {
        "cells.new",
        "cells.edit",
        "cells.edit_many",
        "cells.reorder",
        "cells.delete",
        "cells.eager",
        "run",
        "adopt",
        "rename",
        "checkpoint",
    }
)
_OBSERVES = _FENCED | {"context", "rewind"}
# The fenced method this call passed the fence for: waiting for the workspace
# scan lets a rewind in, so the fence is checked again once the scan is done.
_fenced_call: ContextVar[str | None] = ContextVar("fenced_call", default=None)

CLAIM_IDLE_S = 180.0

KERNEL_IDLE_ENV = "LUMLFLOW_KERNEL_IDLE_S"
SESSION_IDLE_ENV = "LUMLFLOW_SESSION_IDLE_S"
KERNEL_IDLE_S = 30 * 60.0
SESSION_IDLE_S = 60 * 60.0

logger = logging.getLogger(__name__)

_TOUCHES = frozenset(
    {
        "cells.new",
        "cells.edit",
        "cells.reorder",
        "cells.delete",
        "cells.eager",
        "rename",
        "adopt",
        "run",
    }
)


@dataclass(eq=False)
class _PendingRun:
    """A run still waiting for its scan, before it reaches the queue."""

    flow: str
    branch: str
    abandoned: bool = False


@dataclass
class _Claim:
    flow: str
    branch: str
    branch_id: str
    slug: str
    actor: str
    label: str
    since: float
    last: float

    def row(self) -> dict[str, Any]:
        return {
            "actor": self.actor,
            "label": self.label,
            "slug": self.slug,
            "branch": self.branch,
            "branch_id": self.branch_id,
            "since": int(self.since * 1000),
            "last": int(self.last * 1000),
        }


Method = Callable[[dict[str, Any]], Awaitable[Any]]
AttachmentCheck = Callable[[str], dict[str, Any]]
Leases = set[tuple[str | None, str, str]]
LeaseCheck = Callable[[], Leases]
PresenceCheck = Callable[[], list[dict[str, Any]]]

_IMPORT_PASSES = 2


class Api:
    def __init__(
        self,
        hub: Hub,
        *,
        directory: Path | None = None,
        stop: Callable[[], None] | None = None,
        attachments: AttachmentCheck | None = None,
        leases: LeaseCheck | None = None,
        revoke_lease: Callable[[str, str], None] | None = None,
        file_sessions: Callable[[], Sessions] | None = None,
        file_activity: Callable[[object, str], None] | None = None,
        present: PresenceCheck | None = None,
        instance_id: str = "",
        harness_service: harnesses.HarnessService | None = None,
    ) -> None:
        self.hub = hub
        self.directory = (directory or Path.cwd()).resolve()
        self.instance_id = instance_id
        self.web: str | None = None
        self._stop = stop
        self._attachments = attachments
        self._leases = leases
        self._revoke_lease = revoke_lease
        self._present = present
        self._harnesses = harness_service or harnesses.HarnessService()
        # Upload jobs in flight. A task nothing references may be collected
        # mid-upload; the set holds each until its done callback drops it.
        self._uploads: set[asyncio.Task[None]] = set()
        self._lane_seen: dict[tuple[str, str, str], int] = {}
        self._moved_by: dict[tuple[str, str], str] = {}
        self._claims: dict[tuple[str, str, str], _Claim] = {}
        self.pending_runs: list[_PendingRun] = []
        self.clock: Callable[[], float] = time.time
        self.file_watcher = FileWatcher(
            file_sessions or dict,
            lambda: self.clock(),
            CLAIM_IDLE_S,
            heard=file_activity,
        )
        self.kernel_idle_s = _idle_seconds(KERNEL_IDLE_ENV, KERNEL_IDLE_S)
        self.session_idle_s = _idle_seconds(SESSION_IDLE_ENV, SESSION_IDLE_S)
        self.methods: dict[str, Method] = {
            "ping": self.ping,
            "status": self.status,
            "gc.sweep": self.gc_sweep,
            "context": self.context,
            "tree": self.tree,
            "graph": self.graph,
            "diff": self.diff,
            "ui.attach": self.ui_attach,
            "workspace.list": self.workspace_list,
            "workspace.file": self.workspace_file,
            "agents.harnesses": self.agents_harnesses,
            "agents.setup": self.agents_setup,
            "agents.remove": self.agents_remove,
            "agents.present": self.agents_present,
            "flow.init": self.flow_init,
            "flow.open": self.flow_open,
            "flow.checkout": self.flow_checkout,
            "flow.delete": self.flow_delete,
            "flow.rename": self.flow_rename,
            "flow.move": self.flow_move,
            "file.rename": self.file_rename,
            "file.move": self.file_move,
            "file.delete": self.file_delete,
            "file.mkdir": self.file_mkdir,
            "file.create": self.file_create,
            "file.read_text": self.file_read_text,
            "file.write_text": self.file_write_text,
            "file.agent_wrote": self.file_agent_wrote,
            "flow.duplicate": self.flow_duplicate,
            "flow.repair": self.flow_repair,
            "flows.open": self.flows_open,
            "cells.list": self.cells_list,
            "cells.show": self.cells_show,
            "cells.logs": self.cells_logs,
            "cells.new": self.cells_new,
            "cells.reorder": self.cells_reorder,
            "cells.edit": self.cells_edit,
            "cells.edit_many": self.cells_edit_many,
            "cells.delete": self.cells_delete,
            "cells.eager": self.cells_eager,
            "asset.preview": self.asset_preview,
            "asset.page": self.asset_page,
            "asset.download": self.asset_download,
            "file.inspect": self.file_inspect,
            "file.publish": self.file_publish,
            "asset.publish": self.asset_publish,
            "experiment.read": self.experiment_read,
            "experiment.publish": self.experiment_publish,
            "experiment.models": self.experiment_models,
            "export": self.export,
            "import": self.import_cells,
            "fork": self.fork,
            "switch": self.switch,
            "rewind": self.rewind,
            "checkpoint": self.checkpoint,
            "adopt": self.adopt,
            "archive": self.archive,
            "rename": self.rename,
            "agent.begin": self.agent_begin,
            "agent.end": self.agent_end,
            "agent.hello": self.agent_hello,
            "agent.payload": self.agent_payload,
            "settings.get": self.settings_get,
            "settings.set": self.settings_set,
            "env.status": self.env_status,
            "run": self.run,
            "preflight": self.preflight,
            "cancel": self.cancel,
            "kernel.restart": self.kernel_restart,
            "journal.since": self.journal_since,
            "shutdown.if_idle": self.shutdown_if_idle,
            "shutdown": self.shutdown,
        }

    async def ping(self, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "workspace": str(self.directory),
            "pid": os.getpid(),
            "instance_id": self.instance_id,
            "web": self.web,
            "running": self.hub.running(),
        }

    async def status(self, params: dict[str, Any]) -> dict[str, Any]:
        directory = self._directory(params)
        interpreter = envs.describe(directory)
        actor = _actor(params)
        if params.get("flow"):
            ref = self.resolve(_flow_name(params), directory=directory)
            flows = [await self._flow_status(ref, actor=actor)]
        else:
            flows = [
                await self._listed_status(ref, actor=actor)
                for ref in self.hub.reported(directory)
            ]
        return {
            "workspace": str(directory),
            "pid": os.getpid(),
            "python": {
                "path": str(interpreter.python),
                "source": interpreter.source,
            },
            "flows": flows,
            "open_flows": self._open_flows(),
            "active": self._active_totals(),
        }

    def _open_flows(self) -> list[dict[str, Any]]:
        """Every flow this daemon has open, wherever it lies. The workspace
        is a listing filter, so a flow opened from another directory would
        otherwise be counted in `active` and named nowhere."""
        return [
            {
                "flow": session.ref.name,
                "path": session.ref.address,
                "lane": session.branch,
                "kernel": session.kernel.state,
            }
            for session in sorted(
                self.hub.opened(), key=lambda session: str(session.ref.path)
            )
        ]

    async def flows_open(self, params: dict[str, Any]) -> dict[str, Any]:
        directory = self._directory(params)
        return {
            "directory": str(directory),
            "flows": [
                self._open_flow(session, directory)
                for session in sorted(
                    self.hub.opened(), key=lambda session: str(session.ref.path)
                )
            ],
            "totals": self._active_totals(),
        }

    async def gc_sweep(self, params: dict[str, Any]) -> dict[str, Any]:
        directory = self._directory(params)
        flows: list[dict[str, Any]] = []
        for ref in self.hub.reported(directory):
            session = self.hub.attached(ref.path)
            if session is None and not store_dir(ref.path).is_dir():
                continue
            try:
                store = (
                    session.store if session is not None else FlowStore.open(ref.path)
                )
            except FlowOpenElsewhere:
                # Its owner's to sweep: values it is writing may look orphaned.
                continue
            try:
                report = gc.sweep(store)
            finally:
                if session is None:
                    store.close()
            flows.append(
                {
                    "flow": ref.name,
                    "path": ref.address,
                    "collected": report.collected,
                    "freed_bytes": report.freed_bytes,
                    "kept": report.kept,
                }
            )
        return {
            "directory": str(directory),
            "flows": flows,
            "collected": sum(int(flow["collected"]) for flow in flows),
            "freed_bytes": sum(int(flow["freed_bytes"]) for flow in flows),
            "kept": sum(int(flow["kept"]) for flow in flows),
        }

    async def context(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        interpreter = envs.describe(session.workspace_dir)
        return queries.context(session, branch) | {
            "python": {
                "path": str(interpreter.python),
                "source": interpreter.source,
            }
        }

    async def tree(self, params: dict[str, Any]) -> dict[str, Any]:
        session, _ = await self._read(params)
        return queries.tree(session, leased=self._leased_actors(session)) | {
            "present_agents": self.present_for(session)
        }

    async def graph(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        around = params.get("around")
        return queries.graph(
            session,
            branch,
            around=str(around) if around else None,
            depth=_number(
                params.get("depth") or queries.DEFAULT_DEPTH, int, name="depth"
            ),
        )

    async def diff(self, params: dict[str, Any]) -> dict[str, Any]:
        session, _ = await self._read(params)
        return queries.diff(
            session, [str(name) for name in params.get("branches") or []]
        )

    async def ui_attach(self, params: dict[str, Any]) -> dict[str, Any]:
        directory = self._directory(params)
        self.hub.check_available(directory)
        return {"directory": str(directory)}

    async def workspace_list(self, params: dict[str, Any]) -> dict[str, Any]:
        directory = self._directory(params)
        offset = params.get("offset", 0)
        limit = params.get("limit", 2000)
        show_hidden = params.get("show_hidden", False)
        if type(offset) is not int or offset < 0:
            raise FlowError("`offset` must be a nonnegative integer")
        if type(limit) is not int or limit < 1:
            raise FlowError("`limit` must be a positive integer")
        if not isinstance(show_hidden, bool):
            raise FlowError("`show_hidden` must be a boolean")
        end = offset + min(limit, 2000)
        listing = self.hub.listing(directory, show_hidden=show_hidden)
        folder_start = len(listing.flows)
        file_start = folder_start + len(listing.folders)
        total = file_start + len(listing.files)
        folders = listing.folders[
            max(0, offset - folder_start) : max(0, end - folder_start)
        ]
        listed = listing.files[max(0, offset - file_start) : max(0, end - file_start)]
        store = self.hub.tracker.store_path

        def marked(row: dict[str, Any], path: Path) -> dict[str, Any]:
            # The file list offers no rename, move or delete for these.
            if files.in_tracker_store(store, path):
                row["read_only"] = True
            return row

        page = {
            "directory": str(directory),
            "flows": [
                marked(
                    {
                        "name": ref.name,
                        "path": ref.address,
                        "relative_path": ref.relpath,
                        "is_symlink": ref.path.is_symlink(),
                    },
                    ref.path,
                )
                for ref in listing.flows[offset:end]
            ],
            "folders": [
                marked(row, p)
                for p in folders
                if (row := workspace.entry_row(p, file=False))
            ],
            "files": [
                marked(row, p)
                for p in listed
                if (row := workspace.entry_row(p, file=True))
            ],
            "total": total,
            "next_offset": end if end < total else None,
        }
        if directory.resolve().is_relative_to(store):
            page["read_only"] = True  # Nothing can be created in the store either.
        return page

    async def workspace_file(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            path = files.ordinary_entry(params.get("path", ""), strict=False)
        except NotAFile:
            return {"file": None}
        row = workspace.entry_row(path, file=True)
        if row is not None:
            row["path"] = params["path"]
            if files.in_tracker_store(self.hub.tracker.store_path, path):
                row["read_only"] = True
        return {"file": row}

    def sync_agents(self) -> list[dict[str, Any]]:
        return self._harnesses.sync()

    async def agents_harnesses(self, params: dict[str, Any]) -> dict[str, Any]:
        return {"harnesses": self._harnesses.list_harnesses()}

    async def agents_present(self, params: dict[str, Any]) -> dict[str, Any]:
        directory = self._directory(params)
        return {
            "directory": str(directory),
            "agents": presence.in_directory(self._present_records(), directory),
        }

    async def agents_setup(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._harnesses.setup(
            str(params.get("harness") or params.get("id") or ""),
            consent=bool(params.get("consent")),
        )

    async def agents_remove(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._harnesses.remove(
            str(params.get("harness") or params.get("id") or "")
        )

    async def flow_init(self, params: dict[str, Any]) -> dict[str, Any]:
        name = str(params.get("name") or "")
        session = await self.hub.init_flow(self._directory(params), name)
        return await self._flow_brief(session) | {
            "warnings": list(session.store.warnings)
        }

    async def flow_open(self, params: dict[str, Any]) -> dict[str, Any]:
        ref = self.resolve(_flow_name(params), directory=self._directory(params))
        # The UI is told at once; Hub.open itself would wait for the operation.
        self.hub.check_available(ref.path)
        session = await self.hub.open(ref, actor=_actor(params))
        session.experiment_states.clear()
        if params.get("worktree", True):
            await self.hub.quiesce(session, actor=_actor(params))
            if session.worktree.bound() is None:
                session.worktree.checkout(actor=_actor(params))
        return await self._flow_status(ref, actor=_actor(params))

    async def flow_checkout(self, params: dict[str, Any]) -> dict[str, Any]:
        actor = _actor(params)
        session = await self._session(params, actor=actor)
        await self.hub.quiesce(session, actor=actor)
        projection = session.worktree.checkout(
            params.get("branch"),
            actor=actor,
            intent=params.get("intent"),
        )
        return await self._flow_brief(session) | _projection(projection)

    def _mutation_flow(self, params: dict[str, Any]) -> FlowRef:
        name = params.get("flow")
        if name is not None and (not isinstance(name, str) or not name or "\0" in name):
            raise FlowError("a notebook name or path is required")
        with files.os_errors():
            return self.resolve(name, directory=self._directory(params))

    async def flow_delete(self, params: dict[str, Any]) -> dict[str, Any]:
        ref = self._mutation_flow(params)
        await self.hub.delete_flow(ref, close_open=params.get("close_open", False))
        return {"deleted": ref.name, "path": ref.address}

    async def flow_repair(self, params: dict[str, Any]) -> dict[str, Any]:
        ref = self._mutation_flow(params)
        repaired = await self.hub.repair_flow(ref)
        return {
            "flow": ref.name,
            "path": ref.address,
            "repaired": repaired.backup is not None,
            "backup": str(repaired.backup) if repaired.backup else None,
            "truncated": repaired.truncated,
            "kept_through": repaired.kept_through,
            "checked_out": repaired.checked_out,
            "lost_lanes": repaired.lost_lanes,
            "lost_unknown": repaired.lost_unknown,
            "message": repaired.message,
            "dropped": [
                {"step": entry.step, "actor": entry.actor, "intent": entry.intent}
                for entry in repaired.dropped
            ],
        }

    async def flow_rename(self, params: dict[str, Any]) -> dict[str, Any]:
        ref = self._mutation_flow(params)
        renamed = await self.hub.rename_flow(
            ref,
            files.valid_name(params.get("name")),
            close_open=params.get("close_open", False),
        )
        return {"renamed": renamed.name, "path": renamed.address, "from": ref.address}

    async def flow_move(self, params: dict[str, Any]) -> dict[str, Any]:
        address = files.absolute_path(params.get("flow", params.get("path")))
        with files.os_errors():
            ref = self.resolve(str(address))
        destination = files.directory_path(params.get("destination", ""))
        target = FlowRef(ref.name, destination / ref.path.name, ref.path.name)
        moved = await self.hub.move_flow(
            ref,
            target,
            close_open=params.get("close_open", False),
        )
        return {"moved": moved.name, "path": moved.address, "from": ref.address}

    async def file_rename(self, params: dict[str, Any]) -> dict[str, Any]:
        source = files.item_path(params.get("path", ""))
        target = files.target_path(
            source.parent,
            params.get("name", ""),
            directory=not source.is_symlink() and source.is_dir(),
        )
        return await self._change_path(source, target, params)

    async def file_move(self, params: dict[str, Any]) -> dict[str, Any]:
        source = files.item_path(params.get("path", ""))
        destination = files.directory_path(params.get("destination", ""))
        return await self._change_path(source, destination / source.name, params)

    async def file_delete(self, params: dict[str, Any]) -> dict[str, Any]:
        source = files.item_path(params.get("path", ""))
        return await self._change_path(source, None, params)

    async def _change_path(
        self, source: Path, target: Path | None, params: dict[str, Any]
    ) -> dict[str, Any]:
        await self.hub.change_path(
            source,
            target,
            close_open=params.get("close_open", False),
            written=self.file_watcher.prepare_move(source)
            if target is not None
            else None,
        )
        return {"path": str(target or source)}

    async def file_create(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._create_entry(params, folder=False)

    async def file_mkdir(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._create_entry(params, folder=True)

    async def file_read_text(self, params: dict[str, Any]) -> dict[str, Any]:
        target = files.text_target(params.get("path", ""))
        self.hub.check_available(target)
        text, info, revision = await asyncio.to_thread(files.read_text, target)
        return {
            "text": text,
            "target": str(target),
            "mtime_ns": str(info.st_mtime_ns),
            "revision": revision,
        }

    async def file_write_text(self, params: dict[str, Any]) -> dict[str, Any]:
        target = files.text_target(
            params.get("path", ""), self.file_watcher.check_write
        )
        self.hub.check_available(target)
        files.check_tracker_store(self.hub.tracker.store_path, target)
        # Keep the check and replacement in one event-loop turn so another RPC
        # cannot split the save.
        info, revision = files.write_text(
            target,
            params.get("text"),
            params.get("mtime_ns"),
            params.get("revision"),
            check_lock=self.file_watcher.check_write,
            force=params.get("force", False),
        )
        return {"mtime_ns": str(info.st_mtime_ns), "revision": revision}

    async def file_agent_wrote(self, params: dict[str, Any]) -> dict[str, Any]:
        harness_pid = str(params.get("harness_pid", ""))
        if "shell" in params:
            self.file_watcher.agent_shell(
                harness_pid,
                params["shell"] == "start",
                str(params.get("call") or ""),
            )
            return {}
        with files.os_errors():
            target = files.regular_file(params.get("path", "")).resolve(strict=True)
            self.file_watcher.agent_wrote(target, harness_pid)
        return {}

    def _create_entry(self, params: dict[str, Any], *, folder: bool) -> dict[str, Any]:
        target = files.target_path(
            files.directory_path(params.get("directory", "")),
            params.get("name", ""),
            directory=folder,
        )
        self.hub.check_available(target)
        files.check_tracker_store(self.hub.tracker.store_path, target)
        files.create(target, folder=folder)
        return {"path": str(target)}

    async def flow_duplicate(self, params: dict[str, Any]) -> dict[str, Any]:
        actor = _actor(params)
        session = await self._session(params, actor=actor)
        await self.hub.quiesce(session, actor=actor)
        duplicated = await self.hub.duplicate_flow(
            session.ref, str(params.get("name") or "")
        )
        return {"flow": duplicated.name, "path": duplicated.address}

    async def cells_list(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        return queries.cells(
            session,
            branch,
            unsynced=bool(params.get("unsynced")),
            include_uid=True,
        )

    async def cells_show(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        return queries.show(session, branch, str(params.get("slug") or ""))

    async def cells_logs(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        return queries.logs(session, branch, str(params.get("slug") or ""))

    async def cells_delete(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        actor = _actor(params)
        result = session.store.branches.delete(
            str(params.get("slug") or ""),
            branch=branch,
            actor=actor,
            intent=params.get("intent"),
        )
        if result.dangling:
            session.acceptance.reaccept(result.dangling, branch=branch, actor=actor)
        session.store.save_manifest()
        return {
            "slug": result.slug,
            "branch": branch,
            "dangling": result.dangling,
        } | _projection(self._reproject(session, branch))

    async def cells_eager(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        here = queries.read(session, branch)
        slug = str(params.get("slug") or "")
        uid = here.uid_of(slug)
        on = bool(params.get("eager"))
        settings = session.store.manifest.settings
        kept = [other for other in settings.eager if other != uid]
        settings.eager = [*kept, uid] if on else kept
        session.store.save_manifest()
        session.reactor.arm()
        return {"flow": session.ref.name, "branch": branch, "slug": slug, "eager": on}

    async def cells_new(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        raw_slug = params.get("slug")
        if raw_slug is None:
            slug = _placeholder_slug(session)
        else:
            slug = portable.new_cell_name(str(raw_slug))
        output_mode = params.get("outputs")
        if output_mode not in (None, "all"):
            raise FlowError("`outputs` must be `all` when given")
        provided_source = params.get("source")
        anchor_name = str(params.get("after") or params.get("anchor") or "")
        if not anchor_name and provided_source:
            copied_uid = loader.parse(str(provided_source)).uid
            branch_id = session.store.branches.get(branch).branch_id
            original = session.store.index.slice_versions(branch_id).get(
                copied_uid or ""
            )
            if original is not None:
                anchor_name = original.slug
        anchor = queries.head(session, branch, anchor_name) if anchor_name else None
        branch_id = session.store.branches.get(branch).branch_id
        uid = new_ulid() if anchor is not None else None
        order_ops: list[CellsOrdered] = []
        if anchor is not None and uid is not None:
            order_ops = [
                *session.store.fix_lane_orders(),
                CellsOrdered(
                    branch_id=branch_id,
                    orders={
                        uid: session.store.order_after(anchor.uid, branch_id=branch_id)
                    },
                ),
            ]
        source = provided_source or _scaffold(session, params, slug=slug, branch=branch)
        accepted = session.acceptance.accept_source(
            slug,
            str(source),
            branch=branch,
            actor=_actor(params),
            intent=params.get("intent") or f"added {slug}",
            uid=uid,
            fresh=True,
            order_ops=order_ops,
        )
        _rebind(session, {accepted.uid}, branch=branch, actor=_actor(params))
        return self._edited(session, accepted, branch=branch)

    async def cells_reorder(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        before = str(params.get("before") or "").strip()
        after = str(params.get("after") or "").strip()
        if bool(before) == bool(after):
            raise FlowError("moving a cell needs exactly one of `before` or `after`")

        moved = queries.head(session, branch, str(params.get("slug") or ""))
        neighbour = queries.head(session, branch, before or after)
        if moved.uid == neighbour.uid:
            raise FlowError(f"`{moved.slug}` cannot be moved beside itself")

        index = session.store.index
        branch_id = session.store.branches.get(branch).branch_id
        if moved.uid not in index.selections(branch_id):
            raise FlowError(f"`{moved.slug}` is not on `{branch}`")
        head, newest = index.head_step(branch_id), index.newest_step(branch_id)
        if head < newest:
            # A reorder adds no step, so it cannot move the lane on the way an
            # edit does; made here it would vanish on the way back to `newest`.
            raise FlowError(
                f"`{branch}` stands at step {head}, behind its newest step "
                f"{newest}. Reordering cells there would be lost; start a new "
                f"lane from here or rewind to step {newest}"
            )

        # The key is computed outside the store's lock. Nothing is awaited
        # between here and the commit, so no other change lands in between.
        if before:
            order_key = session.store.order_before(
                neighbour.uid, branch_id=branch_id, excluding_uid=moved.uid
            )
        else:
            order_key = session.store.order_after(
                neighbour.uid, branch_id=branch_id, excluding_uid=moved.uid
            )
        versions = index.slice_versions(branch_id)
        _validate_reorder_topology(
            versions,
            moved,
            Decimal(order_key),
            session.store.effective_order(branch_id),
            branch,
        )

        side = "before" if before else "after"
        session.store.commit(
            [
                *session.store.fix_lane_orders(),
                CellsOrdered(branch_id=branch_id, orders={moved.uid: order_key}),
            ],
            intent=f"moved {moved.slug} {side} {neighbour.slug} on {branch}",
            actor=_actor(params),
            branch=branch_id,
        )
        self.hub.push_state(session, "order_changed")
        return {
            "slug": moved.slug,
            "uid": moved.uid,
            "branch": branch,
            "order": order_key,
        }

    async def cells_edit(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        return self._edit_cell(session, branch, params, react=True)

    async def cells_edit_many(self, params: dict[str, Any]) -> dict[str, Any]:
        edits = params.get("edits")
        if (
            not edits
            or not isinstance(edits, list)
            or not all(isinstance(edit, dict) for edit in edits)
        ):
            raise FlowError("expected a nonempty list of cell edits")
        session = await self._session(params, actor=_actor(params))
        branch = _branch(session, params)
        # A pending sweep can wake up while the workspace scan is in progress.
        session.reactor.defer(branch)
        await self._quiesce(session, params | {"branch": branch})
        saved = []
        # No await between commits: a sweep cannot see a partially saved lane.
        # The caller requests the run separately once it confirms every save.
        try:
            for edit in edits:
                change = edit | {"actor": _actor(params)}
                saved.append(self._edit_cell(session, branch, change, react=False))
        except Exception as error:
            if not isinstance(error, FlowError):
                logger.exception("could not save cell edits")
            return {
                "saved": saved,
                "error": {"kind": type(error).__name__, "message": str(error)},
            }
        finally:
            session.reactor.defer(branch)
        return {"saved": saved}

    def _edit_cell(
        self, session: FlowSession, branch: str, params: dict[str, Any], *, react: bool
    ) -> dict[str, Any]:
        slug = str(params.get("slug") or "")
        source = str(params.get("source") or "")
        if not source.strip():
            raise FlowError(f"`{slug}` cannot be edited with empty source")
        head = queries.head(session, branch, slug)
        base = params.get("base")
        if base and base != head.definition_hash and not params.get("force"):
            raise EditConflict(
                f"`{slug}` has a newer version than this edit started from. "
                "overwrite it, or save this edit to a new lane",
                slug=slug,
                branch=branch,
                base=str(base),
                head=head.definition_hash,
                head_author=head.author,
            )
        accepted = session.acceptance.accept_source(
            slug,
            source,
            branch=branch,
            actor=_actor(params),
            intent=params.get("intent") or f"edited {slug}",
            uid=head.uid,
        )
        _rebind(session, {accepted.uid}, branch=branch, actor=_actor(params))
        return self._edited(
            session,
            accepted,
            branch=branch,
            react=react,
        )

    async def asset_preview(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        return queries.asset(session, branch, _target(params))

    async def asset_page(self, params: dict[str, Any]) -> dict[str, Any]:
        session, _, slug, output, record = await self.stored_output(params)
        value_ref = record.value_ref
        assert value_ref is not None
        page = await session.kernel.page(
            value_ref, record.kind, dict(params.get("query") or {})
        )
        return {"slug": slug, "output": output, "kind": record.kind, "page": page}

    async def asset_download(self, params: dict[str, Any]) -> dict[str, Any]:
        session, _, slug, output, record = await self.stored_output(params)
        destination = Path(str(params.get("to") or "")).expanduser()
        if not destination.is_absolute():
            raise FlowError("`to` must be an absolute path for `asset.download`")
        if destination.is_dir():
            destination = destination / f"{slug}.{output}"
        force = params.get("force") is True
        if (destination.exists() or destination.is_symlink()) and not force:
            raise FlowError(
                f"`{destination}` already exists. use `--force` to overwrite it"
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        value_ref = record.value_ref
        assert value_ref is not None
        shutil.copyfile(session.store.values.path(value_ref), destination)
        return {
            "slug": slug,
            "output": output,
            "kind": record.kind,
            "size": record.size,
            "path": str(destination),
        }

    async def file_inspect(self, params: dict[str, Any]) -> dict[str, Any]:
        from lumlflow.flow.daemon.archives import inspect_archive, luml_file

        path = luml_file(params.get("path", ""))
        return await asyncio.to_thread(
            inspect_archive,
            path,
            include_graph=params.get("include_graph", True) is True,
        )

    async def file_publish(self, params: dict[str, Any]) -> dict[str, Any]:
        from lumlflow.flow.daemon.archives import luml_file

        path = luml_file(params.get("path", ""))
        form = _publish_form(params)
        with (
            files.os_errors(),
            tempfile.NamedTemporaryFile(suffix=".luml", delete=False) as snapshot,
        ):
            bundle = Path(snapshot.name)
        try:
            with files.os_errors():
                await files.finish_operation(
                    asyncio.to_thread(shutil.copyfile, path, bundle)
                )
            job_id = self._start_upload(bundle, form, cleanup=[bundle])
        except BaseException:
            bundle.unlink(missing_ok=True)
            raise
        return {"job_id": job_id}

    async def asset_publish(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch, slug, output, record = await self.stored_output(params)
        here = queries.read(session, branch)
        uid = here.uid_of(slug)
        version = here.versions[uid]
        if version.manifest.produces[output].type != "model":
            raise FlowError(
                f"`{slug}.{output}` is not declared as a model. only outputs "
                "declared `model` are published to LUML"
            )
        form = _publish_form(params)
        bundle, packaged = await self._package_model(
            session, here.mats[uid], slug, output, record
        )
        try:
            job_id = self._start_upload(bundle, form, cleanup=[bundle])
        except Exception:
            bundle.unlink(missing_ok=True)
            raise
        return {
            "flow": session.ref.name,
            "branch": branch,
            "slug": slug,
            "output": output,
            "job_id": job_id,
            "flavor": packaged.get("flavor"),
            "size": packaged.get("size"),
        }

    async def experiment_read(self, params: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(queries.experiment, self.hub.tracker, params)

    async def experiment_publish(self, params: dict[str, Any]) -> dict[str, Any]:
        """Publish a cell's experiment together with its models.

        Its models are the ones linked to the experiment in the tracker, as on
        the Experiments page. A cell that returns its models as `model`
        outputs instead of logging them has none linked, so those outputs
        stand in. `upload_type` picks among them exactly as the Experiments
        page does: `auto` embeds the experiment into a lone model, and
        otherwise sends every model plus the experiment on its own.
        """

        from lumlflow.handlers.luml.artifacts import upload_plan
        from lumlflow.schemas.luml import UploadType

        session, branch = await self._read(params)
        here = queries.read(session, branch)
        slug, output, _ = queries.locate(here, _target(params))
        uid = here.uid_of(slug)
        produces = here.versions[uid].manifest.produces
        if produces[output].type != "experiment":
            raise FlowError(
                f"`{slug}.{output}` is not declared as an experiment. only "
                "outputs declared `experiment` are published with this call"
            )
        try:
            upload_type = UploadType(str(params.get("upload_type") or "auto"))
        except ValueError:
            raise FlowError(
                "`upload_type` must be one of "
                + ", ".join(f"`{kind.value}`" for kind in UploadType)
            ) from None
        embed_experiment = params.get("embed_experiment") is True
        form = _publish_form(params)
        tracker = queries.asset(session, branch, f"{slug}.{output}")["tracker"]
        if tracker is None or tracker["state"] != "ok":
            raise FlowError(
                f"`{slug}.{output}` has not been tracked yet. run the cell first"
            )
        from lumlflow.api.luml import artifact_handler

        linked = [
            model.name
            for model in await asyncio.to_thread(
                artifact_handler.tracker.get_models, tracker["id"]
            )
        ]
        mat = here.mats.get(uid)
        outputs = {} if linked or not mat else _model_outputs(here.versions[uid], mat)
        plan = upload_plan(upload_type, embed_experiment, len(linked or outputs))
        bundles: list[tuple[Path, str]] = []
        try:
            for model, record in outputs.items() if plan.models else []:
                assert mat is not None
                bundle, _ = await self._package_model(session, mat, slug, model, record)
                bundles.append((bundle, f"{slug}.{model}"))
            job_id = self._start_experiment_upload(
                bundles,
                {
                    **form,
                    "upload_type": upload_type,
                    "embed_experiment": embed_experiment,
                    "include_ancestors": params.get("include_ancestors") is True,
                    "experiment_id": tracker["id"],
                },
            )
        except Exception:
            for bundle, _ in bundles:
                bundle.unlink(missing_ok=True)
            raise
        return {
            "flow": session.ref.name,
            "branch": branch,
            "slug": slug,
            "output": output,
            "job_id": job_id,
            "models": (linked or [name for _, name in bundles]) if plan.models else [],
            "experiment_id": tracker["id"],
        }

    async def experiment_models(self, params: dict[str, Any]) -> dict[str, Any]:
        """List stored sizes or package one model for a history upload."""
        key = str(params["experiment_id"])
        requested = params.get("model")
        session = await self._session(params)
        index = session.store.index
        mat = index.experiment_materialization(key)
        if mat is not None and (version := index.version(mat.version_id)) is not None:
            outputs = _model_outputs(version, mat)
            if requested is None:
                return {
                    f"{version.slug}.{name}": record.size
                    for name, record in outputs.items()
                }
            for name, record in outputs.items():
                if requested == f"{version.slug}.{name}":
                    path, _ = await self._package_model(
                        session, mat, version.slug, name, record
                    )
                    return {"path": str(path)}
        if requested is not None:
            raise ValueNotStored(f"Model {requested} is no longer available")
        return {}

    async def _package_model(
        self,
        session: FlowSession,
        mat: MaterializationRow,
        slug: str,
        output: str,
        record: OutputRecord,
    ) -> tuple[Path, dict[str, Any]]:
        value_ref = record.value_ref
        if value_ref is None:
            raise ValueNotStored(_unstored(slug, output, True))
        # Named inside the daemon's own temp dir: the kernel writes it, the
        # uploader reads it, and it is gone once the job has ended. One dot
        # only: the LUML client reads the format as what follows the first.
        prefix = f"{slug}_{output}-".replace(".", "_")
        handle, bundle = tempfile.mkstemp(prefix=prefix, suffix=".luml")
        os.close(handle)
        destination = Path(bundle)
        try:
            packaged = await session.kernel.export_model(
                value_ref,
                record.kind,
                destination=destination,
                samples=queries.training_frames(session, mat),
            )
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return destination, packaged

    def _start_upload(
        self, bundle: Path, form: dict[str, Any], *, cleanup: list[Path]
    ) -> str:
        from lumlflow.api.luml import artifact_handler
        from lumlflow.schemas.luml import ArtifactIn, UploadFileForm

        upload = UploadFileForm(
            file_path=str(bundle),
            organization_id=str(form["organization_id"]),
            orbit_id=str(form["orbit_id"]),
            collection_id=str(form["collection_id"]),
            artifact=ArtifactIn.model_validate(form["artifact"]),
        )
        return self._spawn_upload(
            lambda job_id: artifact_handler.upload_file(upload, job_id), cleanup
        )

    def _start_experiment_upload(
        self, bundles: list[tuple[Path, str]], form: dict[str, Any]
    ) -> str:
        from lumlflow.api.luml import artifact_handler
        from lumlflow.schemas.luml import UploadArtifactForm

        upload = UploadArtifactForm.model_validate(form)
        return self._spawn_upload(
            lambda job_id: artifact_handler.upload_model_files(upload, job_id, bundles),
            [bundle for bundle, _ in bundles],
        )

    def _spawn_upload(self, upload: Callable[[str], None], cleanup: list[Path]) -> str:
        from lumlflow.api.luml import progress_store

        job_id = str(uuid.uuid4())
        progress_store.create(job_id)

        async def send() -> None:
            try:
                await asyncio.to_thread(upload, job_id)
            finally:
                for path in cleanup:
                    path.unlink(missing_ok=True)

        task = asyncio.create_task(send())
        self._uploads.add(task)
        task.add_done_callback(self._uploads.discard)
        return job_id

    async def stored_output(
        self, params: dict[str, Any]
    ) -> tuple[FlowSession, str, str, str, OutputRecord]:
        session, branch = await self._read(params)
        here = queries.read(session, branch)
        slug, output, record = queries.locate(here, _target(params))
        if record is None or record.value_ref is None:
            mat = here.mats.get(here.uid_of(slug))
            failed = mat is not None and mat.state != "succeeded"
            raise ValueNotStored(
                _unstored(slug, output, record is not None, failed=failed)
            )
        return session, branch, slug, output, record

    async def export(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        return queries.export(session, branch)

    async def import_cells(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        actor = _actor(params)
        carried = portable.read(str(params.get("source") or ""))
        _one_cell_per_identity(carried)
        batch = Batch()
        accepted = _accept_carried(session, carried, batch, branch=branch, actor=actor)
        if batch.ops:
            session.store.commit(
                batch.ops,
                intent=params.get("intent")
                or f"imported {portable.counted(len(carried))}",
                actor=actor,
                branch=session.store.branches.get(branch).branch_id,
            )
            session.store.save_manifest()
            rewire = sorted(
                {
                    uid
                    for accepted_cell in batch.accepted
                    for uid in accepted_cell.rewire
                }
            )
            if rewire:
                self._rewire(session, rewire, branch=branch, actor=actor)
            _rebind(
                session,
                {accepted_cell.uid for accepted_cell in batch.accepted},
                branch=branch,
                actor=actor,
            )
        return {
            "flow": session.ref.name,
            "branch": branch,
            "cells": [{"slug": cell.slug, "flags": _flags(cell)} for cell in accepted],
        } | _projection(self._reproject(session, branch))

    async def fork(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        parent = str(params.get("from_branch") or branch)
        created = session.store.branches.fork(
            str(params.get("name") or ""),
            from_branch=parent,
            actor=_actor(params),
            intent=params.get("intent"),
        )
        return {
            "branch": created.name,
            "from_branch": parent,
            "forked_at_step": created.fork_step,
            "parent_step": created.parent_step,
            "cells": len(session.store.index.selections(created.branch_id)),
        }

    async def archive(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        archived = session.store.branches.archive(
            str(params.get("branch") or branch),
            actor=_actor(params),
            intent=params.get("intent"),
        )
        return {"branch": archived.name, "archived": archived.archived}

    async def rename(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        actor = _actor(params)
        old = portable.cell_name(str(params.get("slug") or "")).casefold()
        new = portable.new_cell_name(str(params.get("to") or ""))
        head = queries.head(session, branch, old)
        branch_id = session.store.branches.get(branch).branch_id
        canonical = new.casefold()
        if any(
            uid != head.uid and version.slug.casefold() == canonical
            for uid, version in session.store.index.slice_versions(branch_id).items()
        ):
            raise FlowError(f"a cell named `{canonical}` already exists on `{branch}`")
        accepted = session.acceptance.accept_source(
            new,
            session.store.objects.get(head.raw_source_ref).decode("utf-8"),
            branch=branch,
            actor=actor,
            intent=params.get("intent") or f"renamed {old} to {new}",
            uid=head.uid,
        )
        rewired = self._rewire(session, accepted.rewire, branch=branch, actor=actor)
        _rebind(
            session, {accepted.uid} | set(accepted.rewire), branch=branch, actor=actor
        )
        return {
            "slug": accepted.slug,
            "renamed_from": old,
            "branch": branch,
            "rewired": rewired,
        } | _projection(self._reproject(session, branch))

    async def env_status(self, params: dict[str, Any]) -> dict[str, Any]:
        return await self._env(self._directory(params))

    async def switch(self, params: dict[str, Any]) -> dict[str, Any]:
        actor = _actor(params)
        session = await self._session(params, actor=actor)
        await self.hub.quiesce(session, actor=actor)
        projection = session.worktree.checkout(
            str(params.get("branch") or ""),
            actor=actor,
            intent=params.get("intent"),
        )
        return await self._flow_brief(session) | _projection(projection)

    async def rewind(self, params: dict[str, Any]) -> dict[str, Any]:
        actor = _actor(params)
        session = await self._session(params, actor=actor)
        await self.hub.quiesce(session, actor=actor)
        branch = _branch(session, params)
        result = session.store.branches.rewind(
            branch,
            to_step=_number(params.get("to_step") or 0, int, name="to_step"),
            actor=actor,
            intent=params.get("intent"),
        )
        # Nothing between the rewind line and leaving may yield: a run settling
        # in that gap would land on the lane and move it forward again.
        session.queue.abandon(branch)
        session.store.save_manifest()
        moved = session.store.branches.get(branch)
        self._moved_by[(session.ref.address, moved.branch_id)] = actor
        self._release_where(
            session,
            lambda claim: claim.branch_id == moved.branch_id,
        )
        return (
            await self._flow_brief(session)
            | {
                "rewound_branch": result.branch,
                "to_step": result.to_step,
                "cells": len(result.selections),
            }
            | _projection(self._reproject(session, branch, react=False))
        )

    async def checkpoint(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        intent = str(params.get("intent") or "").strip()
        if not intent:
            raise FlowError("a checkpoint needs a one-line intent")
        step = (
            _number(params["step"], int, name="step")
            if params.get("step") is not None
            else None
        )
        try:
            marked = session.store.branches.checkpoint(
                branch, step=step, actor=_actor(params), intent=intent
            )
        except ValueError as refused:
            raise FlowError(str(refused)) from refused
        return {
            "branch": branch,
            "step": marked.step,
            "intent": marked.mark,
            "ts": marked.ts,
            "settled": marked.settled,
        }

    async def adopt(self, params: dict[str, Any]) -> dict[str, Any]:
        actor = _actor(params)
        session, branch = await self._read(params)
        force = bool(params.get("force"))
        result = session.store.branches.adopt(
            str(params.get("slug") or ""),
            from_branch=str(params.get("from_branch") or ""),
            to_branch=branch,
            force=force,
            actor=actor,
            intent=params.get("intent"),
        )
        reaccepted = session.acceptance.reaccept(
            uids=result.reaccept, branch=branch, actor=actor
        )
        rewired = self._rewire(session, result.rewire, branch=branch, actor=actor)
        consumers = _rebind(
            session,
            {result.uid} | set(result.rewire),
            branch=branch,
            actor=actor,
        )
        landed_slug = reaccepted[0].slug if reaccepted else result.slug
        return {
            "slug": landed_slug,
            "branch": branch,
            "rebound": [accepted.slug for accepted in reaccepted]
            + rewired
            + [accepted.slug for accepted in consumers],
        } | _projection(self._reproject(session, branch))

    async def agent_begin(self, params: dict[str, Any]) -> dict[str, Any]:
        session = await self._session(params)
        label = str(params.get("label") or params.get("actor") or "agent")
        actor = str(params.get("actor") or label)
        if params.get("lease"):
            label = self._distinct_label(session, label, actor=actor)
        await self.hub.quiesce(session)
        session.store.commit(
            [AgentBegin(actor=actor, label=label)],
            intent=params.get("intent") or f"{label} started working",
            actor=actor,
        )
        self._announce_agents(session)
        return {
            "flow": session.ref.address,
            "actor": actor,
            "label": label,
            "leased": bool(params.get("lease")),
        }

    async def agent_end(
        self, params: dict[str, Any], *, revoke_lease: bool = True
    ) -> dict[str, Any]:
        actor = str(params.get("actor") or "")
        session = await self._session(
            params,
            actor=actor if actor not in {"", "user"} else None,
        )
        sessions = session.store.index.agent_sessions()
        registered = next(
            (found for found in sessions if found.actor == actor),
            sessions[0] if actor in {"", "user"} and len(sessions) == 1 else None,
        )
        if registered is None:
            raise FlowError("no agent session is registered here")
        await self.hub.quiesce(session, tier="live", actor=registered.actor)
        session.store.commit(
            [AgentEnd(actor=registered.actor, label=registered.label)],
            intent=params.get("intent") or f"{registered.label} finished",
            actor=registered.actor,
        )
        if revoke_lease and self._revoke_lease is not None:
            self._revoke_lease(session.ref.address, registered.actor)
        self._announce_agents(session)
        return {
            "flow": session.ref.address,
            "actor": registered.actor,
            "label": registered.label,
        }

    async def agent_hello(self, params: dict[str, Any]) -> dict[str, Any]:
        """An MCP client saying it is connected. The socket keeps it: what is
        checked here is only that the announcement is one it can keep."""
        presence.hello_record(params)
        return {"ok": True}

    async def agent_payload(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        return handoff.payload(
            session,
            branch=branch,
            slug=_named(params.get("slug")),
        )

    async def settings_get(self, params: dict[str, Any]) -> dict[str, Any]:
        session = await self._session(params, actor=_actor(params))
        return _settings_report(session)

    async def settings_set(self, params: dict[str, Any]) -> dict[str, Any]:
        session = await self._session(params, actor=_actor(params))
        settings = session.store.manifest.settings
        reactivity = params.get("reactivity")
        threshold = params.get("eager_cost_threshold_s")
        if reactivity is not None:
            settings.reactivity = _one_of(
                reactivity, get_args(Reactivity), "reactivity"
            )
        if threshold is not None:
            settings.eager_cost_threshold_s = _number(
                threshold, float, name="eager_cost_threshold_s"
            )
        if reactivity is not None or threshold is not None:
            session.store.save_manifest()
            session.reactor.arm()
        return _settings_report(session)

    async def run(self, params: dict[str, Any]) -> dict[str, Any]:
        session = await self._session(params, actor=_actor(params))
        branch = _branch(session, params)
        pending = _PendingRun(flow=session.ref.address, branch=branch)
        self.pending_runs.append(pending)
        try:
            # The lane checked out may change during the scan; the fence holds
            # the run to the lane it will run on.
            await self._quiesce(session, params | {"branch": branch})
        finally:
            self.pending_runs.remove(pending)
        target = _named(params.get("target"))
        if pending.abandoned:
            result = _abandoned_run(branch, target)
        elif target is None:
            result = await self._run_leaves(session, branch, params)
        else:
            outcome = await session.queue.submit(
                target,
                branch=branch,
                actor=_actor(params),
                force=bool(params.get("force")),
            )
            result = _outcome(outcome)
        session.touch()
        session.reactor.resume(branch)
        session.reactor.arm()
        return {"path": session.ref.address} | result

    async def _run_leaves(
        self, session: FlowSession, branch: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        targets = _leaves(session, branch)
        plans: list[Plan] = []
        unplanned: list[dict[str, str]] = []
        for target in targets:
            try:
                plan = session.planner.plan(target, branch=branch)
                session.queue.check(plan)
            except FlowError as failure:
                unplanned.append({"target": target, "error": str(failure)})
                continue
            plans.append(plan)

        outcome = (
            await session.queue.submit_plan(
                session.planner.merge(plans),
                actor=_actor(params),
                force=bool(params.get("force")),
                keep_going=True,
            )
            if plans
            else RunOutcome(branch=branch, target="")
        )
        return {
            "branch": branch,
            "target": ", ".join(targets),
            "targets": targets,
            "executed": list(outcome.executed),
            "cached": list(outcome.cached),
            "pruned": list(outcome.pruned),
            "failed": outcome.failed,
            "failures": list(outcome.failures),
            "unplanned": unplanned,
            "abandoned": outcome.abandoned,
        }

    async def preflight(self, params: dict[str, Any]) -> dict[str, Any]:
        session, branch = await self._read(params)
        targets = _targets(params)
        return _preflight(session.planner.preflight(*targets, branch=branch))

    async def cancel(self, params: dict[str, Any]) -> dict[str, Any]:
        session = await self._session(params, actor=_actor(params))
        branch = _branch(session, params)
        left = session.queue.abandon(branch)
        pending = [
            run
            for run in self.pending_runs
            if run.flow == session.ref.address
            and run.branch == branch
            and not run.abandoned
        ]
        for run in pending:
            run.abandoned = True
        return {
            "branch": branch,
            "left": left.left + len(pending),
            "stopped": left.stopped,
            "awaiting": left.awaiting,
        }

    async def kernel_restart(self, params: dict[str, Any]) -> dict[str, Any]:
        session = await self._session(params, actor=_actor(params))
        handshake = await session.kernel.restart()
        session.kernel_epoch_step = session.store.next_step
        session.reactor.arm()
        return {
            "flow": session.ref.name,
            "kernel": await _kernel(session, handshake),
        }

    async def journal_since(self, params: dict[str, Any]) -> dict[str, Any]:
        session = await self._session(params, actor=_actor(params))
        entries = [
            entry.model_dump(mode="json")
            for entry in session.store.journal.since(
                _number(params.get("cursor") or 0, int, name="cursor")
            )
        ]
        return {
            "flow": session.ref.name,
            "path": session.ref.address,
            "cursor": session.store.next_step - 1,
            "transactions": entries,
        }

    async def shutdown(self, params: dict[str, Any]) -> dict[str, Any]:
        if self._stop is not None:
            self._stop()
        return {"stopping": True}

    async def shutdown_if_idle(self, params: dict[str, Any]) -> dict[str, Any]:
        path = str(params.get("path") or "")
        attached = self._attachments(path) if self._attachments is not None else {}
        if any(attached.values()):
            return {"stopping": False, "attached": attached}
        if self._stop is not None:
            self._stop()
        return {"stopping": True, "attached": attached}

    def resolve(self, name: str | None, *, directory: Path | None = None) -> FlowRef:
        directory = directory or self.directory
        if name is not None and not Path(name).is_absolute() and not _nested(name):
            here = self.hub.lookup(name, directory)
            if here is not None:
                return here
        try:
            return workspace.select_flow(
                directory, name=name, lister=partial(self.hub.listing, show_hidden=True)
            )
        except FlowNotFound as missing:
            # Never settled on by a bare name: a flow nested in the directory
            # may answer to it too. Naming them hands the caller a path.
            opened = self._open_flows()
            if not opened:
                raise
            listed = ", ".join(
                f"`{flow['path']}` (lane `{flow['lane']}`)" for flow in opened
            )
            raise FlowNotFound(f"{missing}. open flows: {listed}") from missing

    async def sweep_idle(self) -> None:
        """Stop the kernels nothing has used lately, then let go of the flows
        nobody is using at all. A closed flow stays known by name."""
        now = time.monotonic()
        for session in list(self.hub.opened()):
            if self._kernel_idle(session, now):
                try:
                    await session.kernel.stop()
                except Exception:
                    logger.exception(
                        "stopping the idle kernel of `%s` failed", session.ref.address
                    )
            elif self._session_idle(session, now):
                await self.hub.close_session(
                    session,
                    still=lambda held: self._session_idle(held, time.monotonic()),
                )

    def _kernel_idle(self, session: FlowSession, now: float) -> bool:
        kernel = session.kernel
        return bool(
            self.kernel_idle_s
            and kernel.state == "running"
            and not kernel.busy
            and not session.queue.in_flight
            and now - max(session.ran, kernel.used) >= self.kernel_idle_s
        )

    def _session_idle(self, session: FlowSession, now: float) -> bool:
        return bool(
            self.session_idle_s
            and session.kernel.state == "stopped"
            and not session.kernel.busy
            and not session.queue.in_flight
            and now - session.touched >= self.session_idle_s
            and not self._leased_here(session)
            and not _subscribers(session)
        )

    async def _session(
        self,
        params: dict[str, Any],
        *,
        actor: str | None = None,
    ) -> FlowSession:
        ref = self.resolve(_flow_name(params), directory=self._directory(params))
        session = await self.hub.open(ref, actor=actor)
        session.store.refresh_manifest()
        return session

    def _attached_session(self, params: dict[str, Any]) -> FlowSession:
        ref = self.resolve(_flow_name(params), directory=self._directory(params))
        session = self.hub.attached(ref.path)
        if session is None:
            raise FlowNotFound(f"`{ref.name}` is not open")
        session.store.refresh_manifest()
        return session

    async def attach(self, params: dict[str, Any]) -> None:
        """Open the flow a call names before the hooks around it look for it:
        opening scans, so it cannot happen inside them."""
        with contextlib.suppress(FlowError):
            await self._session(params, actor=_actor(params))

    def _directory(self, params: dict[str, Any]) -> Path:
        asked = params.get("directory")
        directory = Path(str(asked)).expanduser().resolve() if asked else self.directory
        if not directory.is_dir():
            raise FlowError(f"there is no directory `{directory}`")
        return directory

    async def _read(self, params: dict[str, Any]) -> tuple[FlowSession, str]:
        session = await self._session(params, actor=_actor(params))
        await self._quiesce(session, params)
        return session, _branch(session, params)

    async def _quiesce(self, session: FlowSession, params: dict[str, Any]) -> None:
        await self.hub.quiesce(session, actor=_actor(params))
        if (fenced := _fenced_call.get()) is not None:
            self.fence(fenced, params)

    async def _flow_status(self, ref: FlowRef, *, actor: str) -> dict[str, Any]:
        return await self._session_status(
            await self.hub.open(ref, actor=actor), actor=actor
        )

    async def _listed_status(self, ref: FlowRef, *, actor: str) -> dict[str, Any]:
        """A flow as a listing reports it: in full if it is open, and only by
        name if not. Listing a directory as wide as a home must not open every
        flow under it."""
        session = self.hub.attached(ref.path)
        if session is not None:
            return await self._session_status(session, actor=actor) | {
                "relative_path": ref.relpath
            }
        return {
            "flow": ref.name,
            "path": ref.address,
            "relative_path": ref.relpath,
            "open": False,
            "kernel": {"state": "stopped"},
        }

    async def _session_status(
        self, session: FlowSession, *, actor: str
    ) -> dict[str, Any]:
        await self.hub.quiesce(session, actor=actor)
        return await self._flow_brief(session) | {
            "open": True,
            "cells": queries.cells(session, session.branch)["cells"],
            "disk_bytes": gc.disk_bytes(session.store),
            "hygiene": queries.hygiene(session),
        }

    def _open_flow(self, session: FlowSession, directory: Path) -> dict[str, Any]:
        path = session.ref.path
        inside = path.is_relative_to(directory)
        return {
            "flow": session.ref.name,
            "path": session.ref.address,
            "relative_path": path.relative_to(directory).as_posix() if inside else None,
            "inside": inside,
            "kernel": session.kernel.state,
            "active_runs": session.queue.in_flight
            + self.waiting_runs(session.ref.address),
            "leased_sessions": self._leased_here(session),
            "stream_subscribers": _subscribers(session),
            "checked_out": session.worktree.bound() is not None,
            "last_activity": datetime.fromtimestamp(session.touched_at, UTC)
            .isoformat()
            .replace("+00:00", "Z"),
        }

    def _active_totals(self) -> dict[str, int]:
        sessions = self.hub.opened()
        return {
            "open_flows": len(sessions),
            "running_kernels": sum(
                1 for session in sessions if session.kernel.state == "running"
            ),
            "active_runs": self.waiting_runs()
            + sum(session.queue.in_flight for session in sessions),
            "leased_sessions": sum(self._leased_here(session) for session in sessions),
        }

    def waiting_runs(self, flow: str | None = None) -> int:
        return sum(
            1
            for run in self.pending_runs
            if not run.abandoned and (flow is None or run.flow == flow)
        )

    def _leased_here(self, session: FlowSession) -> int:
        if self._leases is None:
            return 0
        return sum(1 for flow, _, _ in self._leases() if flow == session.ref.address)

    def _distinct_label(self, session: FlowSession, label: str, *, actor: str) -> str:
        leased = self._leased_actors(session)
        taken = {
            row.label
            for row in session.store.index.agent_sessions()
            if row.actor in leased and row.actor != actor
        }
        if label not in taken:
            return label
        number = 2
        while f"{label} {number}" in taken:
            number += 1
        return f"{label} {number}"

    def _leased_actors(self, session: FlowSession) -> frozenset[str]:
        if self._leases is None:
            return frozenset()
        return frozenset(
            actor
            for flow, actor, _ in self._leases()
            if flow is None or flow == session.ref.address
        )

    def _agent_sessions(self, session: FlowSession) -> list[dict[str, Any]]:
        leased = self._leased_actors(session)
        return queries.agent_sessions(session, leased=leased)

    def _announce_agents(self, session: FlowSession) -> None:
        if session.streams is None:
            return
        session.streams.agents(
            session.ref.address,
            self._agent_sessions(session),
            step=session.store.next_step - 1,
        )

    def announce_agents(self, flow: str | None) -> None:
        if not flow:
            return
        for session in self.hub.opened():
            if session.ref.address == flow:
                self._announce_agents(session)
                return

    def _present_records(self) -> list[dict[str, Any]]:
        return self._present() if self._present is not None else []

    def present_for(self, session: FlowSession) -> list[dict[str, Any]]:
        return presence.for_flow(
            self._present_records(),
            session.ref.path,
            session.workspace_dir,
            worked=session.store.index.actor_wrote,
        )

    def announce_presence(self) -> None:
        for session in self.hub.opened():
            if session.streams is not None:
                session.streams.presence(
                    session.ref.address,
                    self.present_for(session),
                    step=session.store.next_step - 1,
                )

    def fence(self, method: str, params: dict[str, Any]) -> None:
        if method not in _FENCED:
            return
        actor = _actor(params)
        try:
            session = self._attached_session(params)
            branch = _branch(session, params)
            row = session.store.branches.get(branch)
        except FlowError:
            return
        _fenced_call.set(method)
        key = (session.ref.address, actor, row.branch_id)
        standing = session.store.index.head_step(row.branch_id)
        seen = self._lane_seen.get(key)
        if seen is None:
            self._lane_seen[key] = standing
            return
        if row.head_step is None or standing == seen:
            return
        self._lane_seen[key] = standing
        by = self._moved_by.get((session.ref.address, row.branch_id), "somebody")
        raise LaneMoved(
            f"`{branch}` was moved to step {standing} by {by} while you were "
            f"working; you last saw it at step {seen}. Nothing was changed. "
            f"A change now would move `{branch}` on from step {standing} and "
            f"leave the steps after it behind. Call `context` to see where it "
            f"stands. To keep your work apart from that step, start a lane "
            f"with `new-lane` first; to carry on from step {standing}, make "
            f"the same call again.",
            branch=branch,
            to_step=standing,
            by=by,
        )

    def observed(self, method: str, params: dict[str, Any]) -> None:
        if method not in _OBSERVES:
            return
        actor = _actor(params)
        try:
            session = self._attached_session(params)
            row = session.store.branches.get(_branch(session, params))
        except FlowError:
            return
        self._lane_seen[(session.ref.address, actor, row.branch_id)] = (
            session.store.index.head_step(row.branch_id)
        )

    def forget_agent(self, actor: str, *, flow: str | None = None) -> None:
        for key in tuple(self._lane_seen):
            if key[1] == actor and (flow is None or key[0] == flow):
                del self._lane_seen[key]
        for session in self.hub.opened():
            if flow is None or session.ref.address == flow:
                self._release_where(session, lambda claim: claim.actor == actor)

    def claim(self, method: str, params: dict[str, Any], *, label: str) -> None:
        if not _names_a_cell(params):
            return
        actor = _actor(params)
        try:
            session = self._attached_session(params)
            branch = _branch(session, params)
            row = session.store.branches.get(branch)
        except FlowError:
            return
        slug = _cell_named(params, session, row.branch_id)
        if slug is None:
            return
        flow = session.ref.address
        now = self.clock()
        changed = self._expire(flow, now)
        key = (flow, row.branch_id, slug.casefold())
        held = self._claims.get(key)
        if held is not None and held.actor != actor:
            if changed:
                self._announce_claims(session)
            if method not in _TOUCHES:
                return
            left = max(0, int(CLAIM_IDLE_S - (now - held.last)))
            raise CellClaimed(
                f"`{held.slug}` is being worked on by {held.label}. Nothing was "
                f"changed. It frees up when {held.label} moves to another cell, "
                f"disconnects, or leaves it alone for "
                f"{int(CLAIM_IDLE_S // 60)} minutes ({left}s from now if it "
                f"does nothing more with it). Work on another cell meanwhile; "
                f"you can still read this one.",
                slug=held.slug,
                holder=held.actor,
                label=held.label,
            )
        for other, claim in list(self._claims.items()):
            if claim.actor == actor and claim.flow == flow and other != key:
                del self._claims[other]
        if held is None:
            self._claims[key] = _Claim(
                flow=flow,
                branch=branch,
                branch_id=row.branch_id,
                slug=slug,
                actor=actor,
                label=label,
                since=now,
                last=now,
            )
        else:
            held.last = now
        self._announce_claims(session)

    def settled(self, method: str, params: dict[str, Any]) -> None:
        if method not in {"rename", "cells.delete"} or not _names_a_cell(params):
            return
        actor = _actor(params)
        try:
            session = self._attached_session(params)
            row = session.store.branches.get(_branch(session, params))
        except FlowError:
            return
        slug = _cell_named(params, session, row.branch_id)
        if slug is None:
            return
        key = (session.ref.address, row.branch_id, slug.casefold())
        held = self._claims.pop(key, None)
        if held is None or held.actor != actor:
            if held is not None:
                self._claims[key] = held
            return
        if method == "rename" and params.get("to"):
            renamed = portable.new_cell_name(str(params["to"]))
            held.slug = renamed
            self._claims[(key[0], key[1], renamed.casefold())] = held
        self._announce_claims(session)

    def expire_claims(self) -> None:
        self.file_watcher.expire()
        now = self.clock()
        for session in self.hub.opened():
            if self._expire(session.ref.address, now):
                self._announce_claims(session)

    def _expire(self, flow: str, now: float) -> bool:
        lapsed = [
            key
            for key, claim in self._claims.items()
            if claim.flow == flow and now - claim.last >= CLAIM_IDLE_S
        ]
        for key in lapsed:
            del self._claims[key]
        return bool(lapsed)

    def _release_where(
        self, session: FlowSession, released: Callable[[_Claim], bool]
    ) -> None:
        flow = session.ref.address
        dropped = [
            key
            for key, claim in self._claims.items()
            if claim.flow == flow and released(claim)
        ]
        for key in dropped:
            del self._claims[key]
        if dropped:
            self._announce_claims(session)

    def _announce_claims(self, session: FlowSession) -> None:
        if session.streams is None:
            return
        flow = session.ref.address
        session.streams.claims(
            flow,
            [claim.row() for claim in self._claims.values() if claim.flow == flow],
            step=session.store.next_step - 1,
            idle_after_s=CLAIM_IDLE_S,
        )

    def announce_activity(
        self,
        flow: str,
        *,
        actor: str,
        label: str,
        tool: str,
        slug: str | None,
        phase: Literal["started", "ended"],
    ) -> None:
        for session in self.hub.opened():
            if session.ref.address == flow and session.streams is not None:
                session.streams.activity(
                    flow,
                    actor=actor,
                    label=label,
                    tool=tool,
                    slug=slug,
                    phase=phase,
                    step=session.store.next_step - 1,
                )
                return

    def end_activity(self, flow: str, *, actor: str) -> None:
        for session in self.hub.opened():
            if session.ref.address != flow or session.streams is None:
                continue
            active = session.streams.active(flow, actor)
            if active is None:
                return
            session.streams.activity(
                flow,
                actor=actor,
                label=str(active["label"]),
                tool=str(active["tool"]),
                slug=active.get("slug"),
                phase="ended",
                step=session.store.next_step - 1,
            )
            return

    async def _flow_brief(self, session: FlowSession) -> dict[str, Any]:
        sessions = session.store.index.agent_sessions()
        settings = session.store.manifest.settings
        return {
            "flow": session.ref.name,
            "flow_id": session.store.manifest.flow_id,
            "path": session.ref.address,
            "workspace": str(session.workspace_dir),
            "branch": session.branch,
            "checked_out": session.worktree.bound() is not None,
            "agent": sessions[0].label if sessions else None,
            "agent_sessions": self._agent_sessions(session),
            "present_agents": self.present_for(session),
            "kernel": await _kernel(session, session.kernel.handshake),
            "settings": {
                "reactivity": settings.reactivity,
                "eager_cost_threshold_s": settings.eager_cost_threshold_s,
            },
        }

    async def _env(self, directory: Path) -> dict[str, Any]:
        interpreter = envs.describe(directory)
        pinned = envs.packages(directory)
        return {
            "workspace": str(directory),
            "python": {"path": str(interpreter.python), "source": interpreter.source},
            "packages": [
                {"name": name, "version": version}
                for name, version in sorted(pinned.items())
            ],
            "flows": [
                await self._env_flow(session)
                for session in self.hub.opened(here=True, directory=directory)
            ],
        }

    async def _env_flow(self, session: FlowSession) -> dict[str, Any]:
        stale = await session.kernel.env_drift()
        return {
            "flow": session.ref.name,
            "kernel": session.kernel.state,
            "restart_required": bool(stale),
            "behind": stale,
        }

    def _edited(
        self,
        session: FlowSession,
        accepted: AcceptedCell,
        *,
        branch: str,
        react: bool = True,
    ) -> dict[str, Any]:
        written = session.worktree.project_cell(branch=branch)
        if react:
            session.reactor.arm()
        return {
            "slug": accepted.slug,
            "branch": branch,
            "definition_hash": accepted.definition_hash,
            "written_to_files": written,
            "flags": _flags(accepted),
        }

    def _rewire(
        self, session: FlowSession, uids: list[str], *, branch: str, actor: str
    ) -> list[str]:
        renamed = session.acceptance.rewire(uids, branch=branch, actor=actor)
        return [accepted.slug for accepted in renamed]

    def _reproject(
        self, session: FlowSession, branch: str, *, react: bool = True
    ) -> Projection | None:
        # Switching, forking, adopting and deleting all move which versions the
        # branch selects, which is the other half of what a verdict is derived
        # from. Reactivity has a new answer after every one of them. A rewind
        # is the exception: it promises that nothing recomputes, and a sweep
        # that then reused a cached result would move the branch off the step
        # it was just put on.
        if react:
            session.reactor.arm()
        if session.worktree.bound() is None or branch != session.branch:
            return None
        return session.worktree.project(branch)


def _settings_report(session: FlowSession) -> dict[str, Any]:
    settings = session.store.manifest.settings
    return {
        "flow": session.ref.name,
        "settings": {
            "reactivity": settings.reactivity,
            "eager_cost_threshold_s": settings.eager_cost_threshold_s,
        },
    }


def _flags(accepted: AcceptedCell) -> list[dict[str, str | None]]:
    return [{"code": flag.code, "detail": flag.detail} for flag in accepted.flags]


def _validate_reorder_topology(
    versions: dict[str, VersionRow],
    moved: VersionRow,
    order: Decimal,
    effective: dict[str, Decimal],
    branch: str,
) -> None:
    producer_uids = {
        ref.uid
        for ref in moved.manifest.consumes.values()
        if ref.uid is not None and ref.uid != moved.uid and ref.uid in versions
    }
    producers = sorted(
        (versions[uid] for uid in producer_uids), key=lambda version: version.slug
    )
    for producer in producers:
        if effective[producer.uid] >= order:
            raise FlowError(
                f"`{moved.slug}` cannot be placed before its producer "
                f"`{producer.slug}` on `{branch}`"
            )

    consumers = sorted(
        (
            version
            for uid, version in versions.items()
            if uid != moved.uid
            and any(ref.uid == moved.uid for ref in version.manifest.consumes.values())
        ),
        key=lambda version: version.slug,
    )
    for consumer in consumers:
        if effective[consumer.uid] <= order:
            raise FlowError(
                f"`{moved.slug}` cannot be placed after its consumer "
                f"`{consumer.slug}` on `{branch}`"
            )


def _one_cell_per_identity(carried: Sequence[PortableCell]) -> None:
    seen: dict[str, str] = {}
    for cell in carried:
        parsed = loader.parse(cell.source)
        if parsed.uid is None:
            continue
        if parsed.uid in seen:
            written = (
                f"`{cell.slug}` twice"
                if seen[parsed.uid] == cell.slug
                else f"`{seen[parsed.uid]}` and `{cell.slug}` as one cell"
            )
            raise FlowError(
                f"this file holds {written}. a block arrives as a cell of its "
                "own, under its own name, with no `uid` line"
            )
        seen[parsed.uid] = cell.slug


def _rebind(
    session: FlowSession, accepted: set[str], *, branch: str, actor: str
) -> list[AcceptedCell]:
    branch_id = session.store.branches.get(branch).branch_id
    consumers = [
        uid
        for uid, version in session.store.index.slice_versions(branch_id).items()
        if uid not in accepted and version.manifest.consumes
    ]
    reaccepted = session.acceptance.reaccept(uids=consumers, branch=branch, actor=actor)
    return [cell for cell in reaccepted if not cell.unchanged]


def _accept_carried(
    session: FlowSession,
    carried: Sequence[PortableCell],
    batch: Batch,
    *,
    branch: str,
    actor: str,
) -> list[AcceptedCell]:
    landed: list[AcceptedCell] = []
    branch_id = session.store.branches.get(branch).branch_id
    selected = session.store.index.slice_versions(branch_id)
    for _ in range(_IMPORT_PASSES):
        landed, moved = [], False
        for cell in carried:
            source = cell.source
            here = batch.slice_over(selected)
            parsed = loader.parse(source)
            previous = (
                here.get(parsed.uid)
                if parsed.uid is not None
                else next(
                    (version for version in here.values() if version.slug == cell.slug),
                    None,
                )
            )
            if previous is not None:
                stored = session.store.objects.get(previous.raw_source_ref).decode(
                    "utf-8"
                )
                # Block separators normalize endings; keep the stored bytes
                # when that formatting is the only difference.
                if stored.rstrip("\n") == source.rstrip("\n"):
                    source = stored
            accepted = session.acceptance.accept_source(
                cell.slug,
                source,
                branch=branch,
                actor=actor,
                batch=batch,
            )
            landed.append(accepted)
            moved = moved or not accepted.unchanged
        if not moved:
            break
    return landed


async def _kernel(
    session: FlowSession, handshake: dict[str, Any] | None
) -> dict[str, Any]:
    behind = await session.kernel.env_drift()
    state = {
        "state": session.kernel.state,
        "restart_required": bool(behind),
        "behind": behind,
    }
    if handshake is None:
        return state
    return state | {
        "python": handshake.get("python"),
        "kinds": [kind.get("kind") for kind in handshake.get("kinds") or []],
    }


def _abandoned_run(branch: str, target: str | None) -> dict[str, Any]:
    left = _outcome(RunOutcome(branch=branch, target=target or "", abandoned=True))
    if target is None:
        left |= {"targets": [], "failures": [], "unplanned": []}
    return left


def _outcome(outcome: RunOutcome) -> dict[str, Any]:
    return {
        "branch": outcome.branch,
        "target": outcome.target,
        "executed": list(outcome.executed),
        "cached": list(outcome.cached),
        "pruned": list(outcome.pruned),
        "failed": outcome.failed,
        "abandoned": outcome.abandoned,
    }


def _one_of(value: Any, allowed: Sequence[str], called: str) -> Any:
    if str(value) not in allowed:
        raise FlowError(
            f"`{value}` is not a {called}. it is "
            + " or ".join(f"`{word}`" for word in allowed)
        )
    return str(value)


def _number[Number: (int, float)](
    value: Any, kind: type[Number], *, name: str
) -> Number:
    try:
        return kind(value)
    except (TypeError, ValueError, OverflowError) as invalid:
        expected = "an integer" if kind is int else "a number"
        raise FlowError(f"`{name}` must be {expected}") from invalid


def _preflight(preflight: Preflight) -> dict[str, Any]:
    return {
        "branch": preflight.branch,
        "target": preflight.target,
        "cached": list(preflight.cached),
        "recompute": list(preflight.recompute),
        "unknown": list(preflight.unknown),
        "estimate_seconds": preflight.estimate_seconds,
        "reasons": list(preflight.reasons),
    }


def _projection(projection: Projection | None) -> dict[str, Any]:
    if projection is None:
        return {"projected": None}
    return {
        "projected": {
            "written": list(projection.written),
            "removed": list(projection.removed),
        }
    }


def _placeholder_slug(session: FlowSession) -> str:
    prefix = f"{PLACEHOLDER_SLUG}_"
    assigned = [
        int(suffix)
        for slug in session.store.index.version_slugs()
        if slug.startswith(prefix) and (suffix := slug[len(prefix) :]).isdigit()
    ]
    return f"{prefix}{max(assigned, default=0) + 1}"


def _scaffold(
    session: FlowSession, params: dict[str, Any], *, slug: str, branch: str
) -> str:
    after = params.get("after")
    producer = queries.head(session, branch, str(after)) if after else None
    materialization = None
    if producer is not None:
        branch_id = session.store.branches.get(branch).branch_id
        mat_id = session.store.index.baselines(branch_id).get(producer.uid)
        materialization = (
            session.store.index.materialization(mat_id) if mat_id else None
        )
    docstring = params.get("docstring")
    return scaffold.cell_source(
        slug,
        docstring=str(docstring) if docstring else None,
        producer=producer.slug if producer is not None else None,
        outputs=(
            queries.downstream_outputs(
                producer,
                materialization,
                include_all=params.get("outputs") == "all",
            )
            if producer is not None
            else ()
        ),
    )


def _model_outputs(
    version: VersionRow, mat: MaterializationRow
) -> dict[str, OutputRecord]:
    # A failed run may have recorded only some of its declared outputs.
    return {
        name: mat.outputs[name]
        for name, spec in version.manifest.produces.items()
        if spec.type == "model" and name in mat.outputs
    }


def _unstored(
    slug: str, output: str, materialized: bool, *, failed: bool = False
) -> str:
    if failed and not materialized:
        return (
            f"nothing is stored for `{slug}.{output}`: `{slug}` failed its last "
            "run. fix it and run it again"
        )
    if not materialized:
        return f"nothing is stored for `{slug}.{output}` yet. run `{slug}` first"
    return (
        f"`{slug}.{output}` is declared not to persist, so lumlflow never "
        f"stored its value. run `{slug}` again to materialize it"
    )


def _subscribers(session: FlowSession) -> int:
    if session.streams is None:
        return 0
    return session.streams.subscribers(session.ref.address)


def _idle_seconds(variable: str, default: float) -> float:
    raw = os.environ.get(variable)
    if not raw:
        return default
    try:
        seconds = float(raw)
    except ValueError:
        logger.warning("`%s` is not a number of seconds: %r", variable, raw)
        return default
    return max(0.0, seconds)


def _flow_name(params: dict[str, Any]) -> str | None:
    name = params.get("flow")
    return str(name) if name else None


def _names_a_cell(params: dict[str, Any]) -> bool:
    return bool(params.get("slug") or params.get("target"))


def _cell_named(
    params: dict[str, Any], session: FlowSession, branch_id: str
) -> str | None:
    if slug := params.get("slug"):
        return str(slug).strip() or None
    target = str(params.get("target") or "").strip()
    if not target:
        return None
    versions = session.store.index.slice_versions(branch_id)
    slugs = {version.slug for version in versions.values()}
    cell, _ = split_target(target, slugs)
    return cell or None


def _nested(name: str) -> bool:
    return len(Path(name.strip("/")).parts) > 1


def _named(value: Any) -> str | None:
    return str(value) if value else None


def _actor(params: dict[str, Any]) -> str:
    return str(params.get("actor") or "user")


def _branch(session: FlowSession, params: dict[str, Any]) -> str:
    branch = params.get("branch")
    return str(branch) if branch else session.branch


def _leaves(session: FlowSession, branch: str) -> list[str]:
    here = queries.read(session, branch)
    consumed = {
        ref.uid
        for version in here.versions.values()
        for ref in version.manifest.consumes.values()
        if ref.uid in here.versions
    }
    return [
        here.versions[uid].slug
        for uid in reading_order(here.versions)
        if uid not in consumed and here.versions[uid].manifest.classification != "note"
    ]


def _publish_form(params: dict[str, Any]) -> dict[str, Any]:
    from pydantic import ValidationError

    from lumlflow.schemas.luml import ArtifactIn

    destination = ("organization_id", "orbit_id", "collection_id")
    missing = [
        key
        for key in destination
        if not isinstance(params.get(key), str) or not params[key].strip()
    ]
    if missing:
        raise FlowError(
            "publishing to LUML needs " + ", ".join(f"`{key}`" for key in missing)
        )
    try:
        artifact = ArtifactIn.model_validate(params.get("artifact", {}), strict=True)
    except ValidationError as failure:
        raise FlowError("invalid artifact name, description or tags") from failure
    if not artifact.name or not artifact.name.strip():
        raise FlowError("publishing to LUML needs `artifact.name`")
    return {key: params[key] for key in destination} | {
        "artifact": {
            "name": artifact.name.strip(),
            "description": artifact.description or None,
            "tags": artifact.tags or [],
        }
    }


def _target(params: dict[str, Any]) -> str:
    target = params.get("target")
    if not target:
        raise FlowError("name a cell to run, as `slug` or `slug.output`")
    return str(target)


def _targets(params: dict[str, Any]) -> list[str]:
    named = [str(name) for name in params.get("targets") or [] if str(name).strip()]
    return named or [_target(params)]
