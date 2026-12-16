import logging
import os
import stat
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml
from pydantic import ValidationError

from lumlflow.flow.atomic import (
    atomic_write_bytes,
    fsync_dir,
    replace_retry,
    staged_bytes,
)
from lumlflow.flow.errors import (
    FlowAlreadyExists,
    FlowError,
    FlowNotFound,
    FlowOpenElsewhere,
)
from lumlflow.flow.ids import new_ulid
from lumlflow.flow.store.branches import MAIN_BRANCH, Branches, is_settled
from lumlflow.flow.store.cas import Cas
from lumlflow.flow.store.index import INDEX_SCHEMA_VERSION, Index, is_annotation
from lumlflow.flow.store.journal import Journal, JournalMoved
from lumlflow.flow.store.models import (
    AUTO_ACTOR,
    JOURNAL_SCHEMA_VERSION,
    Adopted,
    AgentBegin,
    AgentEnd,
    BranchCreated,
    CellAccepted,
    CellRemoved,
    CellsOrdered,
    EnvChanged,
    FlagSet,
    FlowInit,
    FlowManifest,
    Op,
    Rewound,
    RunRecorded,
    SelectionSet,
    Transaction,
    WorkspaceCodeChanged,
)
from lumlflow.flow.store.owner import OwnerLock, held_here, read_owner

logger = logging.getLogger(__name__)

FLOW_SUFFIX = ".flow"
STORE_DIRNAME = ".lumlflow"
CELLS_DIRNAME = "cells"
MANIFEST_NAME = "flow.yaml"
JOURNAL_NAME = "journal.jsonl"
INDEX_NAME = "store.sqlite"

_CAS_AREAS = ("objects", "values", "previews", "logs")
_STORE_SUBDIRS = (*_CAS_AREAS, "kernel", "worktrees")

_ABSENT = object()

_CLOUD_MARKER_FILES = {".dropbox": "Dropbox", ".dropbox.cache": "Dropbox"}
_CLOUD_DIR_NAMES = {
    "dropbox": "Dropbox",
    "icloud drive": "iCloud Drive",
    "com~apple~clouddocs": "iCloud Drive",
    "google drive": "Google Drive",
}


class FlowStore:
    def __init__(
        self,
        flow_dir: Path,
        manifest: FlowManifest,
        journal: Journal,
        index: Index,
        owner: OwnerLock | None = None,
    ) -> None:
        self.flow_dir = flow_dir
        # This process's hold on the store: no other lumlflow writes it.
        self.owner = owner
        self.store_dir = store_dir(flow_dir)
        self.manifest = manifest
        self.journal = journal
        self.index = index
        self.objects = Cas(self.store_dir / "objects")
        self.values = Cas(self.store_dir / "values")
        self.previews = Cas(self.store_dir / "previews")
        self.logs = Cas(self.store_dir / "logs")
        self.branches = Branches(self)
        self.warnings: list[str] = []
        self.listeners: list[Callable[[Transaction], None]] = []
        self._lock = threading.Lock()
        self._next_step = index.last_step + 1
        self._index_stale = False
        self._manifest_on_disk = _manifest_bytes(flow_dir)
        self._manifest_base = manifest.model_dump(mode="json")
        self._importing_order = False
        self._pending_order: tuple[str, dict[str, str]] | None = None
        # Set once the journal moved on behind this store's back: nothing more
        # is written through it, or its steps would go backwards.
        self._fenced: FlowOpenElsewhere | None = None

    @classmethod
    def init(
        cls, flow_dir: Path, *, name: str | None = None, actor: str = "user"
    ) -> "FlowStore":
        flow_dir = flow_dir.resolve()
        if store_dir(flow_dir).exists():
            raise FlowAlreadyExists(f"{flow_dir} already holds a flow store")
        _scaffold(flow_dir)
        owner = OwnerLock.acquire(store_dir(flow_dir))
        try:
            # Two lumlflows initialising one notebook at once: the loser of
            # the lock finds the winner's journal.
            if (store_dir(flow_dir) / JOURNAL_NAME).exists():
                raise FlowAlreadyExists(f"{flow_dir} already holds a flow store")
            manifest = (
                _read_manifest(flow_dir)
                if manifest_path(flow_dir).exists()
                else FlowManifest(flow_id=new_ulid(), name=name or flow_name(flow_dir))
            )
            _write_manifest(flow_dir, manifest)
            journal = Journal(store_dir(flow_dir) / JOURNAL_NAME)
            journal.ensure()
            store = cls(
                flow_dir,
                manifest,
                journal,
                Index(store_dir(flow_dir) / INDEX_NAME),
                owner,
            )
        except BaseException:
            owner.release()
            raise
        provider = detect_cloud_sync(flow_dir)
        if provider is not None:
            store.warnings.append(
                f"this flow lives in a {provider} folder. the store and the "
                "file watcher are unreliable on cloud-synced storage"
            )
        if _git_repo_root(flow_dir) is not None:
            _ensure_gitignore(flow_dir)
        main = BranchCreated(branch_id=new_ulid(), name=MAIN_BRANCH)
        store.commit(
            [FlowInit(flow_id=manifest.flow_id, name=manifest.name), main],
            intent=f"created flow {manifest.name}",
            actor=actor,
            branch=main.branch_id,
        )
        return store

    @classmethod
    def open(cls, flow_dir: Path) -> "FlowStore":
        flow_dir = flow_dir.resolve()
        if not store_dir(flow_dir).is_dir():
            raise FlowNotFound(f"no flow at {flow_dir}")
        # Before anything is read or repaired: only the owner touches the store.
        owner = OwnerLock.acquire(store_dir(flow_dir))
        try:
            manifest = _read_manifest(flow_dir)
            _scaffold(flow_dir)
            journal = Journal(store_dir(flow_dir) / JOURNAL_NAME)
            journal.repair()
            _validate_journal_version(flow_dir, journal)
            index = _open_index(store_dir(flow_dir) / INDEX_NAME, journal)
            return cls(flow_dir, manifest, journal, index, owner)
        except BaseException:
            owner.release()
            raise

    @property
    def next_step(self) -> int:
        return self._next_step

    def commit(
        self,
        ops: Sequence[Op],
        *,
        intent: str,
        actor: str,
        branch: str | None = None,
        offline: bool = False,
    ) -> Transaction:
        if not intent.strip():
            raise ValueError("every transaction carries an intent")
        with self._lock:
            if self._fenced is not None:
                raise self._fenced
            if self._index_stale:
                self._resync_index()
            transaction = self._settle(
                Transaction(
                    step=self._next_step,
                    ts=datetime.now(UTC).isoformat(),
                    actor=actor,
                    intent=intent,
                    offline=offline,
                    branch=branch,
                    ops=list(ops),
                )
            )
            try:
                self.journal.check_tail(transaction.step)
            except JournalMoved as moved:
                self._fenced = _moved_elsewhere(self.store_dir, moved)
                raise self._fenced from moved
            try:
                self.journal.append(transaction)
            except BaseException:
                self._next_step = self.journal.last_step() + 1
                raise
            self._next_step += 1
            try:
                self.index.apply(transaction)
            except Exception:
                # The journal already holds the line, so nothing is lost. But an
                self._index_stale = True
                raise
            if _moves_root_order(transaction, self.index):
                try:
                    self._mirror_root_order()
                except Exception:
                    logger.exception("could not mirror the root lane's order")
        self._announce(transaction)
        return transaction

    def _announce(self, transaction: Transaction) -> None:
        for listener in self.listeners:
            try:
                listener(transaction)
            except Exception:
                logger.exception("flow-store listener failed")

    def _settle(self, draft: Transaction) -> Transaction:
        if draft.branch is None or is_annotation(draft):
            return draft
        # A reorder adds no step, so it must not become the lane's checkpoint.
        if all(isinstance(op, CellsOrdered) for op in draft.ops):
            return draft
        with self.index.probe(draft) as ahead:
            settled = is_settled(ahead, draft.branch)
        return draft.model_copy(update={"settled": True}) if settled else draft

    def _resync_index(self) -> None:
        path = self.store_dir / INDEX_NAME
        self.index.close()
        Index.discard(path)
        self.index = Index(path)
        self.index.rebuild(self.journal.replay())
        self._index_stale = False

    def refresh_manifest(self) -> None:
        """Fold edits made to `flow.yaml` behind the store's back (a `git pull`,
        a hand edit) into the in-memory manifest.

        A three-way merge against the copy last read or written: a key the store
        has not changed since takes the disk's value, a key it has changed keeps
        its own, so neither side's edit is lost.

        Once lane orders are fixed, `order` there mirrors the root lane: an
        outside change to it lands on the root lane as a reorder, committed
        once. While the root lane stands behind its newest step the import
        waits, so it neither lands on an old step nor gets lost.
        """
        if self._importing_order:
            return
        on_disk = _manifest_bytes(self.flow_dir)
        if on_disk is not None and on_disk != self._manifest_on_disk:
            theirs = _parse_manifest(manifest_path(self.flow_dir), on_disk)
            theirs_payload = theirs.model_dump(mode="json")
            base_order = self._manifest_base.get("order")
            merged = _merge3(
                self._manifest_base,
                self.manifest.model_dump(mode="json"),
                theirs_payload,
            )
            self.manifest = FlowManifest.model_validate(merged)
            self._manifest_on_disk = on_disk
            self._manifest_base = theirs_payload
            if self.index.lane_orders_fixed():
                imported = self._imported_root_order(
                    base_order, theirs_payload.get("order")
                )
                if imported is not None:
                    self._pending_order = _fold_pending(self._pending_order, imported)
        self._import_pending_order()

    def _import_pending_order(self) -> None:
        if self._pending_order is None:
            return
        branch_id, orders = self._pending_order
        if self.index.head_step(branch_id) < self.index.newest_step(branch_id):
            return
        self._pending_order = None
        self._importing_order = True
        try:
            self.commit(
                [CellsOrdered(branch_id=branch_id, orders=orders)],
                intent="order from flow.yaml",
                actor="user",
                branch=branch_id,
            )
        finally:
            self._importing_order = False

    def save_manifest(self) -> None:
        self.refresh_manifest()
        self._sync_manifest_cells()
        if not self.index.lane_orders_fixed():
            self._drop_unselected_order_entries()
        body = _manifest_body(self.manifest)
        if body == self._manifest_on_disk:
            return
        atomic_write_bytes(manifest_path(self.flow_dir), body)
        self._manifest_on_disk = body
        self._manifest_base = self.manifest.model_dump(mode="json")

    def effective_order(self, branch_id: str) -> dict[str, Decimal]:
        """Where each cell of one lane sits: its own key, else its creation step.
        The root lane also reads flow.yaml before the creation step.

        Until the flow's lane orders are fixed (an old flow before its first
        open by this version), the flow-wide order it always had stands in.
        """
        if not self.index.lane_orders_fixed():
            legacy = self._legacy_effective_order()
            return {
                uid: legacy[uid]
                for uid in self.index.selections(branch_id)
                if uid in legacy
            }
        born = self.index.creation_steps()
        fallback = {
            uid: Decimal(born[uid])
            for uid in self.index.selections(branch_id)
            if uid in born
        }
        own: dict[str, object] = dict(self.index.orders(branch_id))
        root = self.index.root_branch()
        if root is not None and root.branch_id == branch_id:
            # flow.yaml mirrors this lane, so it is this lane's own order too:
            # a fresh clone accepts its cells after the fixing and finds their
            # places there. No other lane reads it, so nothing leaks across.
            own = {**(self.manifest.order or {}), **own}
        return _resolve_order(fallback, own)

    def _legacy_effective_order(self) -> dict[str, Decimal]:
        """The flow-wide order of every selected cell, as flows kept it before
        each lane had its own. Only the one-off fixing reads it."""
        born = self.index.creation_steps()
        fallback = {
            uid: Decimal(born[uid]) for uid in self._selected_uids() if uid in born
        }
        return _resolve_order(fallback, self.manifest.order or {})

    def order_before(
        self, anchor_uid: str, *, branch_id: str, excluding_uid: str | None = None
    ) -> str:
        effective, upper = self._order_anchor(anchor_uid, branch_id, excluding_uid)
        lower = max(
            (key for key in effective.values() if key < upper),
            default=Decimal(0),
        )
        if lower >= upper:
            raise FlowError("the anchor's order must be later than the first step")
        return _order_text(_exact_midpoint(lower, upper))

    def order_after(
        self, anchor_uid: str, *, branch_id: str, excluding_uid: str | None = None
    ) -> str:
        effective, lower = self._order_anchor(anchor_uid, branch_id, excluding_uid)
        upper = min((key for key in effective.values() if key > lower), default=None)
        if upper is None:
            upper = Decimal(self.next_step)
        if upper <= lower:
            raise FlowError("the anchor's order must be earlier than the next step")
        return _order_text(_exact_midpoint(lower, upper))

    def orders_at_end(self, uids: Sequence[str], *, branch_id: str) -> dict[str, str]:
        """Keys that place cells new to the lane after all of its cells, in the
        order of `uids`."""
        lower = max(self.effective_order(branch_id).values(), default=Decimal(0))
        upper = max(Decimal(self.next_step), lower + 1)
        orders: dict[str, str] = {}
        for uid in uids:
            lower = _exact_midpoint(lower, upper)
            orders[uid] = _order_text(lower)
        return orders

    def _order_anchor(
        self, anchor_uid: str, branch_id: str, excluding_uid: str | None
    ) -> tuple[dict[str, Decimal], Decimal]:
        effective = self.effective_order(branch_id)
        if excluding_uid is not None:
            effective.pop(excluding_uid, None)
        if anchor_uid not in effective:
            raise FlowError("the anchor is no longer selected on this lane")
        return effective, effective[anchor_uid]

    def fix_lane_orders(self) -> list[CellsOrdered]:
        """One `fill_only` op per lane, archived ones too, holding the order the
        lane shows today. Empty when the flow's lane orders are already fixed."""
        if self.index.lane_orders_fixed():
            return []
        legacy = self._legacy_effective_order()
        return [
            CellsOrdered(
                branch_id=branch.branch_id,
                orders={
                    uid: _order_text(legacy[uid])
                    for uid in self.index.selections(branch.branch_id)
                    if uid in legacy
                },
                fill_only=True,
            )
            for branch in self.index.branches()
        ]

    def ensure_lane_orders_fixed(self) -> None:
        """Give every lane its own copy of its order, once per flow.

        Run when a session opens the flow. It writes the journal even when
        nobody reorders anything, so an older lumlflow cannot open the flow
        afterwards.
        """
        ops = self.fix_lane_orders()
        if not ops:
            return
        self.commit(ops, intent="fixed lane orders", actor=AUTO_ACTOR)
        self._mirror_root_order()

    def _mirror_root_order(self) -> None:
        """Keep `order` in flow.yaml equal to the root lane's order, so a flow
        shared through git carries it. Writes only when it changed."""
        if not self.index.lane_orders_fixed():
            return
        root = self.index.root_branch()
        if root is None:
            return
        mirrored: dict[str, object] = {
            uid: _order_text(key)
            for uid, key in sorted(
                self.effective_order(root.branch_id).items(),
                key=lambda item: (item[1], item[0]),
            )
        }
        # Cells flow.yaml lists but the store has not accepted yet (a fresh
        # clone, before cells/ is read) keep the place flow.yaml gives them.
        known = set(self.index.creation_steps())
        for uid in set(self.manifest.cells.values()) - known:
            pending = (self.manifest.order or {}).get(uid)
            if pending is not None:
                mirrored[uid] = str(pending)
        if self.manifest.order == (mirrored or None):
            return
        self.manifest.order = mirrored or None
        self._write_manifest_now()

    def _write_manifest_now(self) -> None:
        """Write the in-memory manifest without folding the disk in first:
        `save_manifest` refreshes, and a refresh may import, which commits."""
        body = _manifest_body(self.manifest)
        if body == self._manifest_on_disk:
            return
        atomic_write_bytes(manifest_path(self.flow_dir), body)
        self._manifest_on_disk = body
        self._manifest_base = self.manifest.model_dump(mode="json")

    def _imported_root_order(
        self, base: object, theirs: object
    ) -> tuple[str, dict[str, str]] | None:
        """The root-lane keys an outside edit of flow.yaml changed, if any."""
        if not isinstance(theirs, dict):
            return None
        root = self.index.root_branch()
        if root is None:
            return None
        before = base if isinstance(base, dict) else {}
        selected = self.index.selections(root.branch_id)
        changed: dict[str, str] = {}
        for uid, value in theirs.items():
            if value == before.get(uid):
                continue
            key = _order_decimal(value)
            if uid not in selected or key is None:
                logger.info("flow.yaml order: ignored `%s: %s`", uid, value)
                continue
            changed[str(uid)] = _order_text(key)
        return (root.branch_id, changed) if changed else None

    def _selected_uids(self) -> set[str]:
        return {
            uid
            for branch in self.index.branches()
            for uid in self.index.selections(branch.branch_id)
        }

    def _sync_manifest_cells(self) -> None:
        known = set(self.index.creation_steps())
        selected: dict[str, set[str]] = {}
        for slug, uid in self.index.selected_slugs():
            selected.setdefault(slug, set()).add(uid)

        synced: dict[str, str] = {}
        for slug, uid in self.manifest.cells.items():
            candidates = selected.pop(slug, None)
            if candidates:
                synced[slug] = uid if uid in candidates else min(candidates)
            elif uid not in known:
                synced[slug] = uid
        for slug, candidates in selected.items():
            synced[slug] = min(candidates)
        self.manifest.cells = synced

    def _drop_unselected_order_entries(self) -> None:
        if self.manifest.order is None:
            return
        selected = self._selected_uids()
        known = set(self.index.creation_steps())
        rebuilding = set(self.manifest.cells.values()) - known
        self.manifest.order = {
            uid: key
            for uid, key in self.manifest.order.items()
            if uid in selected or uid in rebuilding
        } or None

    def close(self) -> None:
        try:
            self.index.close()
        finally:
            if self.owner is not None:
                self.owner.release()


def _moved_elsewhere(directory: Path, moved: JournalMoved) -> FlowOpenElsewhere:
    owner = read_owner(directory) if not held_here(directory) else {}
    return FlowOpenElsewhere(
        "This notebook was changed by another lumlflow while it was open here "
        f"(its journal already reaches step {moved.tail}). Nothing more is "
        "written from here: close the notebook and open it again.",
        owner=owner,
    )


@dataclass(frozen=True)
class JournalRepair:
    # Where the journal as it was is kept; None when it needed no repair.
    backup: Path | None
    # Every entry the repaired journal no longer holds, in the order they were.
    dropped: list[Transaction]
    # True when the repair had to cut the journal short: everything after
    # `kept_through` is gone from it, not only the entries that stepped back.
    truncated: bool = False
    # The last step the repaired journal holds.
    kept_through: int = 0
    # The lane the repaired journal has checked out: the next open reads its
    # cells and flow.yaml back from disk.
    checked_out: str = ""
    # The other lanes the dropped entries created or changed. Those changes
    # live only in the store, so they are now only in the backup.
    lost_lanes: list[str] = field(default_factory=list)
    # Some dropped entries name no lane, so they may have changed other lanes.
    lost_unknown: bool = False

    @property
    def message(self) -> str:
        if self.backup is None:
            return "the journal needs no repair"
        count = len(self.dropped)
        entries = f"{count} journal entr{'ies' if count != 1 else 'y'}"
        were = "were" if count != 1 else "was"
        if self.truncated:
            told = (
                f"The journal now ends at step {self.kept_through}: {entries} "
                f"after it {were} left out, because the two lumlflows' entries "
                f"depend on each other. Lane {self.checked_out} is checked out, so "
                "its cells and flow.yaml are read back from disk when the notebook "
                "opens: only their history after that step is lost."
            )
        else:
            told = (
                f"{entries} that stepped backwards (written by a second "
                f"lumlflow) {were} left out."
            )
        lost = self._lost_lanes_sentence()
        if lost:
            told = f"{told} {lost}"
        return f"{told} The original journal is kept at {self.backup}."

    def _lost_lanes_sentence(self) -> str:
        changes = (
            f"changes after step {self.kept_through}"
            if self.truncated
            else "changes in those entries"
        )
        if self.lost_lanes:
            if len(self.lost_lanes) == 1:
                lanes = f"Lane {self.lost_lanes[0]} is"
                their = "its"
            else:
                names = ", ".join(self.lost_lanes[:-1])
                lanes = f"Lanes {names} and {self.lost_lanes[-1]} are"
                their = "their"
            told = f"{lanes} not checked out, so {their} {changes} are only in "
            told += "the backup file."
            if self.lost_unknown:
                told += (
                    " Some left-out entries name no lane and may hold changes "
                    "to other lanes too."
                )
            return told
        if self.lost_unknown:
            return (
                "Some left-out entries name no lane, so they may hold changes to "
                "lanes other than the checked-out one: those are only in the "
                "backup file."
            )
        return ""


def repair_journal(flow_dir: Path) -> JournalRepair:
    """Make a journal whose steps go backwards readable again.

    Two lumlflows writing one notebook each count steps from their own
    counter, so their lines interleave and some step backwards. The lines of
    both writers end up on either side of the cut, so no single chain is
    known to hold together; the repair tries, keeping the first that replays:

    1. every line that steps forward, the ones that step backwards left out
       (the most history), unless a kept line names an id only a left-out
       one defines;
    2. the journal up to the first line that steps backwards;
    3. the longest start of that which replays.

    The flow's creation entry always replays, so a journal `Journal.replay`
    calls repairable always comes out whole. The original is kept beside it as
    `journal.jsonl.corrupt-<time>` before anything is written. The index is
    rebuilt on the next open, and that open's reconciliation takes `cells/`
    and `flow.yaml` as they are on disk for the checked-out lane, so for that
    lane what the dropped lines held is read back from there: what is lost is
    history, not code. Other lanes, and edits made on them, live only in the
    store: what the dropped lines did to them is only in the backup, and
    `JournalRepair.lost_lanes` names them.

    Never runs under an open store, here or in another lumlflow.
    """
    flow_dir = flow_dir.resolve()
    directory = store_dir(flow_dir)
    if not directory.is_dir():
        raise FlowNotFound(f"no flow at {flow_dir}")
    owner = OwnerLock.acquire(directory, sole=True)
    try:
        journal = Journal(directory / JOURNAL_NAME)
        entries = journal.entries()
        backwards = _first_backwards(entries)
        if backwards is None:
            # A torn trailing line is the next open's to drop, as always.
            return JournalRepair(backup=None, dropped=[])
        kept, truncated = _repaired(entries, backwards)
        original = os.stat(journal.path)
        backup = _back_up(journal.path, journal.path.read_bytes(), original)
        with staged_bytes(journal.path, b"".join(line for line, _ in kept)) as staged:
            _access_like(staged, original)
            replace_retry(staged, journal.path)
        fsync_dir(journal.path.parent)
        Index.discard(directory / INDEX_NAME)
        held = {id(entry) for _, entry in kept}
        dropped = [entry for _, entry in entries if id(entry) not in held]
        checked_out, lost_lanes, lost_unknown = _lanes_lost(kept, dropped)
        return JournalRepair(
            backup=backup,
            dropped=dropped,
            truncated=truncated,
            kept_through=kept[-1][1].step,
            checked_out=checked_out,
            lost_lanes=lost_lanes,
            lost_unknown=lost_unknown,
        )
    finally:
        owner.release()


# Ops that change no lane: an entry holding only these loses nothing a lane has.
_LANELESS_OPS = (
    FlowInit,
    WorkspaceCodeChanged,
    EnvChanged,
    FlagSet,
    AgentBegin,
    AgentEnd,
)


def _lanes_lost(
    kept: list[tuple[bytes, Transaction]], dropped: list[Transaction]
) -> tuple[str, list[str], bool]:
    """The checked-out lane's name, the names of the other lanes the dropped
    entries created or changed, and whether some dropped entry names no lane."""
    index = Index.in_memory()
    try:
        for _, entry in kept:
            index.apply(entry)
        names = {branch.branch_id: branch.name for branch in index.branches()}
        flow_id = next(
            (
                op.flow_id
                for _, entry in kept
                for op in entry.ops
                if isinstance(op, FlowInit)
            ),
            None,
        )
        bound = index.worktree_branch(flow_id) if flow_id is not None else None
        root = index.root_branch()
        checked_out = bound or (root.branch_id if root is not None else None)
    finally:
        index.close()
    for entry in dropped:
        for op in entry.ops:
            if isinstance(op, BranchCreated):
                names.setdefault(op.branch_id, op.name)
    lost: list[str] = []
    unknown = False
    for entry in dropped:
        lanes = {entry.branch} if entry.branch is not None else set()
        lanes.update(
            branch_id
            for op in entry.ops
            if isinstance(branch_id := getattr(op, "branch_id", None), str)
        )
        if not lanes:
            if not all(isinstance(op, _LANELESS_OPS) for op in entry.ops):
                unknown = True
            continue
        for lane in lanes:
            if lane != checked_out and lane not in lost:
                lost.append(lane)
    checked_name = names.get(checked_out, checked_out) if checked_out else "main"
    return checked_name, [names.get(lane, lane) for lane in lost], unknown


def _first_backwards(entries: list[tuple[bytes, Transaction]]) -> int | None:
    previous_step = 0
    for position, (_, entry) in enumerate(entries):
        if entry.step <= previous_step:
            return position
        previous_step = entry.step
    return None


def _repaired(
    entries: list[tuple[bytes, Transaction]], backwards: int
) -> tuple[list[tuple[bytes, Transaction]], bool]:
    """What the repaired journal holds, and whether it was cut short."""
    forward: list[tuple[bytes, Transaction]] = []
    for line, entry in entries:
        if not forward or entry.step > forward[-1][1].step:
            forward.append((line, entry))
    held = {id(entry) for _, entry in forward}
    left_out = [entry for _, entry in entries if id(entry) not in held]
    if _replays(forward) and not _needs_left_out(forward, left_out):
        return forward, False
    replayable = _replayable_start(entries[:backwards])
    if replayable == 0:
        raise FlowError(
            "the journal could not be repaired, and was left as it is: even its "
            "first entry, the one that creates the flow, does not replay"
        )
    return entries[:replayable], True


def _needs_left_out(
    kept: list[tuple[bytes, Transaction]], left_out: list[Transaction]
) -> bool:
    """Whether a kept entry names an id that only a left-out entry defines.

    Replay takes some dangling ids (a version's `parent_version_id`, for one),
    so a candidate that replays can still lean on a line it leaves out. The
    ids a journal defines are the flow's, the lanes', the cells', the
    versions' and the runs'; all are ULIDs, so any string anywhere in a kept
    entry (field values and mapping keys alike, which covers parents,
    selections, adoptions, run inputs, memo hits, lane parents and the
    entry's own lane) that equals one only a left-out entry defines is such a
    reference. Ids a kept entry defines too are not counted: a left-out run
    record or version of a kept cell does not leave the cell missing.
    """
    only_left_out = set().union(*(_defined_ids(entry) for entry in left_out))
    if not only_left_out:
        return False
    for _, entry in kept:
        only_left_out -= _defined_ids(entry)
    for _, entry in kept:
        if named := _strings_in(entry.model_dump()) & only_left_out:
            logger.info(
                "journal repair: step %s names %s, defined only in a left-out entry",
                entry.step,
                sorted(named),
            )
            return True
    return False


def _defined_ids(entry: Transaction) -> set[str]:
    ids: set[str] = set()
    for op in entry.ops:
        match op:
            case FlowInit():
                ids.add(op.flow_id)
            case BranchCreated():
                ids.add(op.branch_id)
            case CellAccepted():
                ids.update((op.uid, op.version_id))
            case RunRecorded():
                ids.add(op.mat_id)
    return ids


def _strings_in(value: object) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return set().union(
            *(_strings_in(key) | _strings_in(item) for key, item in value.items())
        )
    if isinstance(value, list | tuple):
        return set().union(*(_strings_in(item) for item in value))
    return set()


def _replays(entries: list[tuple[bytes, Transaction]]) -> bool:
    return _replayable_start(entries) == len(entries)


def _replayable_start(entries: list[tuple[bytes, Transaction]]) -> int:
    """How many of `entries`, from the first, an empty index takes."""
    index = Index.in_memory()
    try:
        for position, (_, entry) in enumerate(entries):
            try:
                index.apply(entry)
            except Exception:
                logger.info(
                    "journal repair: step %s does not replay", entry.step, exc_info=True
                )
                return position
        return len(entries)
    finally:
        index.close()


def _back_up(journal: Path, data: bytes, original: os.stat_result) -> Path:
    """Write `data` to a new `<journal>.corrupt-<time>` beside the journal.
    The name is only ever created, never opened: whatever the notebook
    arrived with there, a link above all, is passed over for the next name."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    candidate = journal.with_name(f"{journal.name}.corrupt-{stamp}")
    attempt = 1
    while True:
        try:
            descriptor = os.open(candidate, flags, 0o600)
            break
        except FileExistsError:
            attempt += 1
            candidate = journal.with_name(f"{journal.name}.corrupt-{stamp}-{attempt}")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            _access_like(handle.fileno(), original)
            os.fsync(handle.fileno())
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise
    return candidate


def _access_like(target: int | Path, original: os.stat_result) -> None:
    """Give a file written in place of `original` its mode and, where this
    account can, its group, so a shared notebook's group keeps its access.
    A file left in another group gets no group bits: they would go to it."""
    if sys.platform == "win32":
        return
    mode = stat.S_IMODE(original.st_mode) & 0o777
    if os.stat(target).st_gid != original.st_gid:
        try:
            os.chown(target, -1, original.st_gid)
        except OSError:
            pass  # Not a member of the journal's group.
        if os.stat(target).st_gid != original.st_gid:
            mode &= ~0o070
    os.chmod(target, mode)


def store_dir(flow_dir: Path) -> Path:
    return flow_dir / STORE_DIRNAME


def manifest_path(flow_dir: Path) -> Path:
    return flow_dir / MANIFEST_NAME


def flow_name(flow_dir: Path) -> str:
    name = flow_dir.name
    return name[: -len(FLOW_SUFFIX)] if name.endswith(FLOW_SUFFIX) else name


def detect_cloud_sync(path: Path) -> str | None:
    for parent in (path, *path.parents):
        for marker, provider in _CLOUD_MARKER_FILES.items():
            if (parent / marker).exists():
                return provider
        name = parent.name.lower()
        if name in _CLOUD_DIR_NAMES:
            return _CLOUD_DIR_NAMES[name]
        if name.startswith("onedrive"):
            return "OneDrive"
    return None


def _scaffold(flow_dir: Path) -> None:
    (flow_dir / CELLS_DIRNAME).mkdir(parents=True, exist_ok=True)
    for name in _STORE_SUBDIRS:
        (store_dir(flow_dir) / name).mkdir(parents=True, exist_ok=True)
    for name in _CAS_AREAS:
        Cas(store_dir(flow_dir) / name).ensure()


def _open_index(path: Path, journal: Journal) -> Index:
    index = Index(path)
    journal_step = journal.last_step()
    if index.schema_version != INDEX_SCHEMA_VERSION or index.last_step > journal_step:
        index.close()
        Index.discard(path)
        index = Index(path)
        index.rebuild(journal.replay())
        return index
    for transaction in journal.since(index.last_step):
        index.apply(transaction)
    return index


def _validate_journal_version(flow_dir: Path, journal: Journal) -> None:
    for transaction in journal.replay():
        for op in transaction.ops:
            if not isinstance(op, FlowInit):
                continue
            stored = op.schema_version
            if stored > JOURNAL_SCHEMA_VERSION:
                raise FlowError(
                    f"journal schema version {stored} is newer than this lumlflow's "
                    f"version {JOURNAL_SCHEMA_VERSION}"
                )
            if stored < JOURNAL_SCHEMA_VERSION:
                raise FlowError(
                    f"journal schema version {stored} is older than this lumlflow's "
                    f"version {JOURNAL_SCHEMA_VERSION}; delete {store_dir(flow_dir)}/ "
                    "and re-initialise it from cells/ and flow.yaml"
                )


def _read_manifest(flow_dir: Path) -> FlowManifest:
    path = manifest_path(flow_dir)
    if not path.exists():
        raise FlowNotFound(f"no flow at {flow_dir}")
    return _parse_manifest(path, path.read_bytes())


def _parse_manifest(path: Path, body: bytes) -> FlowManifest:
    try:
        return FlowManifest.model_validate(yaml.safe_load(body.decode("utf-8")))
    except (yaml.YAMLError, ValidationError, UnicodeDecodeError) as error:
        raise FlowError(f"{path} is unreadable") from error


def _manifest_bytes(flow_dir: Path) -> bytes | None:
    try:
        return manifest_path(flow_dir).read_bytes()
    except FileNotFoundError:
        return None


def _write_manifest(flow_dir: Path, manifest: FlowManifest) -> None:
    atomic_write_bytes(manifest_path(flow_dir), _manifest_body(manifest))


def _manifest_body(manifest: FlowManifest) -> bytes:
    payload = manifest.model_dump(mode="json")
    if payload.get("order") is None:
        payload.pop("order", None)
    return yaml.safe_dump(payload, sort_keys=False).encode("utf-8")


def _merge3(base: object, ours: object, theirs: object) -> object:
    if ours == base:
        return theirs
    if theirs == base or not (
        isinstance(base, dict) and isinstance(ours, dict) and isinstance(theirs, dict)
    ):
        return ours
    merged: dict[object, object] = {}
    for key in {**base, **ours, **theirs}:
        value = _merge3(
            base.get(key, _ABSENT), ours.get(key, _ABSENT), theirs.get(key, _ABSENT)
        )
        if value is not _ABSENT:
            merged[key] = value
    return merged


_ROOT_ORDER_OPS = (
    CellsOrdered,
    Rewound,
    Adopted,
    CellRemoved,
    CellAccepted,
    SelectionSet,
)


def _fold_pending(
    pending: tuple[str, dict[str, str]] | None, imported: tuple[str, dict[str, str]]
) -> tuple[str, dict[str, str]]:
    if pending is None or pending[0] != imported[0]:
        return imported
    return imported[0], {**pending[1], **imported[1]}


def _moves_root_order(transaction: Transaction, index: Index) -> bool:
    if transaction.branch is None or not any(
        isinstance(op, _ROOT_ORDER_OPS) for op in transaction.ops
    ):
        return False
    root = index.root_branch()
    return root is not None and root.branch_id == transaction.branch


def _resolve_order(
    fallback: dict[str, Decimal], raw: dict[str, object]
) -> dict[str, Decimal]:
    """Each cell's key from `raw`, else its fallback. Keys that collide drop
    back to the fallback until no two cells share a place."""
    mapped = {
        uid: key
        for uid in fallback
        if (key := _order_decimal(raw.get(uid))) is not None
    }
    while True:
        effective = {uid: mapped.get(uid, created) for uid, created in fallback.items()}
        collisions: dict[Decimal, list[str]] = {}
        for uid, key in effective.items():
            collisions.setdefault(key, []).append(uid)
        invalid = {
            uid
            for uids in collisions.values()
            if len(uids) > 1
            for uid in uids
            if uid in mapped
        }
        if not invalid:
            return effective
        for uid in invalid:
            mapped.pop(uid)


def _order_decimal(value: object) -> Decimal | None:
    try:
        key = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return key if key.is_finite() else None


def _exact_midpoint(lower: Decimal, upper: Decimal) -> Decimal:
    lower_tuple = lower.as_tuple()
    upper_tuple = upper.as_tuple()
    exponent = min(int(lower_tuple.exponent), int(upper_tuple.exponent))

    def scaled(value: Decimal) -> int:
        parts = value.as_tuple()
        coefficient = int("".join(str(digit) for digit in parts.digits) or "0")
        if parts.sign:
            coefficient = -coefficient
        return coefficient * 10 ** (int(parts.exponent) - exponent)

    # Coefficient arithmetic keeps the midpoint exact regardless of the active
    coefficient = (scaled(lower) + scaled(upper)) * 5
    sign = int(coefficient < 0)
    digits = tuple(int(digit) for digit in str(abs(coefficient))) or (0,)
    return Decimal((sign, digits, exponent - 1))


def order_text(value: Decimal) -> str:
    return _order_text(value)


def _order_text(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"", "-0"} else text


def _git_repo_root(path: Path) -> Path | None:
    for parent in (path, *path.parents):
        if (parent / ".git").exists():
            return parent
    return None


def _ensure_gitignore(flow_dir: Path) -> None:
    target = flow_dir / ".gitignore"
    entry = f"{STORE_DIRNAME}/"
    text = target.read_text("utf-8") if target.exists() else ""
    if any(line.strip() in (entry, STORE_DIRNAME) for line in text.splitlines()):
        return
    if text and not text.endswith("\n"):
        text += "\n"
    atomic_write_bytes(target, f"{text}{entry}\n".encode())
