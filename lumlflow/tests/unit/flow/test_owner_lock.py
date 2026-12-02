import json
import os
import shutil
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from lumlflow.flow.errors import FlowError, FlowOpenElsewhere, JournalCorruption
from lumlflow.flow.store import owner as owner_module
from lumlflow.flow.store.flowstore import FlowStore, repair_journal
from lumlflow.flow.store.journal import Journal
from lumlflow.flow.store.models import AgentBegin
from lumlflow.flow.store.owner import (
    OWNER_LOCK_NAME,
    OwnerLock,
    held_here,
    read_owner,
)

from tests.helpers.owner import Owner

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


@pytest.fixture
def flow_dir(tmp_path: Path) -> Path:
    flow_dir = tmp_path / "dd.flow"
    FlowStore.init(flow_dir).close()
    return flow_dir


@pytest.fixture
def owner(flow_dir: Path) -> Iterator[Owner]:
    held = Owner(flow_dir)
    try:
        yield held
    finally:
        held.stop()


def _steps(flow_dir: Path) -> list[int]:
    return [entry.step for entry in Journal(_journal(flow_dir)).replay()]


def _journal(flow_dir: Path) -> Path:
    return flow_dir / ".lumlflow" / "journal.jsonl"


class TestOneWriterPerNotebook:
    def test_a_second_process_is_refused_and_writes_nothing(
        self, flow_dir: Path, owner: Owner
    ) -> None:
        before = _journal(flow_dir).read_bytes()

        with pytest.raises(FlowOpenElsewhere) as refused:
            FlowStore.open(flow_dir)

        assert "already open in another lumlflow" in str(refused.value)
        assert refused.value.owner["pid"] == owner.process.pid
        assert f"pid {owner.process.pid}" in str(refused.value)
        assert _journal(flow_dir).read_bytes() == before
        assert not held_here(flow_dir / ".lumlflow")

    def test_the_lock_is_let_go_of_on_close(self, flow_dir: Path, owner: Owner) -> None:
        owner.close_store()

        store = FlowStore.open(flow_dir)
        store.commit([AgentBegin(actor="a", label="a")], intent="here", actor="a")
        store.close()

        assert _steps(flow_dir) == [1, 2]

    def test_a_killed_owner_leaves_a_lock_file_that_blocks_nobody(
        self, flow_dir: Path, owner: Owner
    ) -> None:
        owner.kill()

        assert (flow_dir / ".lumlflow" / OWNER_LOCK_NAME).exists()
        store = FlowStore.open(flow_dir)
        store.close()

    def test_init_of_a_notebook_held_elsewhere_is_refused(
        self, flow_dir: Path, owner: Owner
    ) -> None:
        with pytest.raises(FlowError):
            FlowStore.init(flow_dir)

    def test_the_owner_writes_who_it_is(self, flow_dir: Path) -> None:
        store = FlowStore.open(flow_dir)
        try:
            details = read_owner(flow_dir / ".lumlflow")
        finally:
            store.close()

        assert details["pid"] == os.getpid()
        assert {"host", "state_dir", "executable", "version"} <= set(details)


class TestWithinOneProcess:
    def test_two_stores_share_the_lock_until_both_close(self, flow_dir: Path) -> None:
        first = FlowStore.open(flow_dir)
        second = FlowStore.open(flow_dir)
        first.close()
        first.close()

        assert held_here(flow_dir / ".lumlflow")
        second.close()
        assert not held_here(flow_dir / ".lumlflow")

    def test_a_store_behind_the_journal_refuses_to_step_backwards(
        self, flow_dir: Path
    ) -> None:
        fresh = FlowStore.open(flow_dir)
        stale = FlowStore.open(flow_dir)
        fresh.commit([AgentBegin(actor="a", label="a")], intent="first", actor="a")

        for _ in range(2):
            with pytest.raises(FlowOpenElsewhere, match="changed by another"):
                stale.commit(
                    [AgentBegin(actor="b", label="b")], intent="stale", actor="b"
                )

        assert _steps(flow_dir) == [1, 2]
        fresh.commit([AgentBegin(actor="a", label="a")], intent="next", actor="a")
        assert _steps(flow_dir) == [1, 2, 3]
        fresh.close()
        stale.close()


class TestRepair:
    @pytest.fixture
    def broken(self, tmp_path: Path) -> Path:
        """The notebook two lumlflows left behind in LM-1126: the stale one's
        `order from flow.yaml` lines step back to 4 and 5."""
        journal = FIXTURES / "journal_steps_backwards.jsonl"
        flow_id = json.loads(journal.read_bytes().splitlines()[0])["ops"][0]["flow_id"]
        flow_dir = tmp_path / "dd.flow"
        (flow_dir / ".lumlflow").mkdir(parents=True)
        (flow_dir / "flow.yaml").write_text(
            yaml.safe_dump({"flow_id": flow_id, "name": "dd"})
        )
        shutil.copy(journal, _journal(flow_dir))
        return flow_dir

    def test_the_broken_notebook_does_not_open(self, broken: Path) -> None:
        with pytest.raises(JournalCorruption, match="steps backwards") as refused:
            FlowStore.open(broken)

        assert refused.value.repairable
        assert not held_here(broken / ".lumlflow")

    def test_repair_drops_the_lines_that_step_backwards(self, broken: Path) -> None:
        original = _journal(broken).read_bytes()

        repaired = repair_journal(broken)

        assert [(entry.step, entry.intent) for entry in repaired.dropped] == [
            (4, "order from flow.yaml"),
            (5, "order from flow.yaml"),
        ]
        assert repaired.backup is not None
        assert repaired.backup.name.startswith("journal.jsonl.corrupt-")
        assert repaired.backup.read_bytes() == original
        assert not repaired.truncated
        assert repaired.kept_through == 6
        assert "2 journal entries that stepped backwards" in repaired.message
        assert str(repaired.backup) in repaired.message
        assert _steps(broken) == [1, 2, 3, 4, 5, 6]
        store = FlowStore.open(broken)
        try:
            assert store.next_step == 7
        finally:
            store.close()

    def test_a_whole_journal_needs_no_repair(self, flow_dir: Path) -> None:
        before = _journal(flow_dir).read_bytes()

        repaired = repair_journal(flow_dir)

        assert repaired.backup is None
        assert repaired.dropped == []
        assert _journal(flow_dir).read_bytes() == before

    def test_repair_waits_for_no_open_store(self, broken: Path) -> None:
        repair_journal(broken)
        store = FlowStore.open(broken)
        try:
            with pytest.raises(FlowError, match="close the notebook first"):
                repair_journal(broken)
        finally:
            store.close()

    def test_repair_of_a_notebook_held_elsewhere_is_refused(self, broken: Path) -> None:
        repair_journal(broken)
        held = Owner(broken)
        try:
            with pytest.raises(FlowOpenElsewhere):
                repair_journal(broken)
        finally:
            held.stop()

    def test_the_backup_is_taken_before_a_torn_tail_is_cut(self, broken: Path) -> None:
        with _journal(broken).open("ab") as handle:
            handle.write(b'{"step": 9, "ops"')
        original = _journal(broken).read_bytes()

        repaired = repair_journal(broken)

        assert repaired.backup is not None
        assert repaired.backup.read_bytes() == original
        assert _steps(broken) == [1, 2, 3, 4, 5, 6]

    @pytest.mark.skipif(os.name == "nt", reason="POSIX links")
    def test_a_link_at_the_backup_name_is_not_followed(
        self, broken: Path, tmp_path: Path
    ) -> None:
        original = _journal(broken).read_bytes()
        outside = tmp_path / "outside.jsonl"
        now = datetime.now(UTC)
        for seconds in range(10):
            stamp = (now + timedelta(seconds=seconds)).strftime("%Y%m%dT%H%M%SZ")
            link = _journal(broken).with_name(f"journal.jsonl.corrupt-{stamp}")
            link.symlink_to(outside)

        repaired = repair_journal(broken)

        assert not outside.exists()
        assert repaired.backup is not None
        assert not repaired.backup.is_symlink()
        assert repaired.backup.read_bytes() == original

    @pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
    def test_the_repaired_journal_keeps_its_mode(self, broken: Path) -> None:
        _journal(broken).chmod(0o664)
        (broken / ".lumlflow").chmod(0o775)

        repaired = repair_journal(broken)

        assert _journal(broken).stat().st_mode & 0o777 == 0o664
        assert repaired.backup is not None
        assert repaired.backup.stat().st_mode & 0o777 == 0o664

    @pytest.mark.skipif(os.name == "nt", reason="POSIX groups")
    def test_the_repaired_journal_keeps_its_group(self, broken: Path) -> None:
        other = next((g for g in os.getgroups() if g != os.getgid()), None)
        if other is None:
            pytest.skip("needs a second group")
        os.chown(broken / ".lumlflow", -1, os.getgid())
        os.chown(_journal(broken), -1, other)
        _journal(broken).chmod(0o664)

        repair_journal(broken)

        status = _journal(broken).stat()
        assert (status.st_gid, status.st_mode & 0o777) == (other, 0o664)

    @pytest.mark.skipif(os.name == "nt", reason="POSIX groups")
    def test_a_journal_whose_group_cannot_be_kept_loses_the_group_bits(
        self, broken: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        other = next((g for g in os.getgroups() if g != os.getgid()), None)
        if other is None:
            pytest.skip("needs a second group")
        os.chown(broken / ".lumlflow", -1, os.getgid())
        os.chown(_journal(broken), -1, other)
        _journal(broken).chmod(0o664)

        def refused(*_: object) -> None:
            raise PermissionError("not a member")

        monkeypatch.setattr(os, "chown", refused)
        repair_journal(broken)

        status = _journal(broken).stat()
        assert (status.st_gid, status.st_mode & 0o777) == (os.getgid(), 0o604)

    def test_a_kept_line_that_needs_a_dropped_one_cuts_the_journal_short(
        self, broken: Path
    ) -> None:
        """Both writers on one counter: the second cell is accepted at a step
        that goes back (dropped), then selected at the next one (kept), so the
        forward lines alone do not replay."""
        entries = _fixture_entries()
        accepted = entries[6] | {"step": 5, "ops": [entries[6]["ops"][0]]}
        selected = entries[6] | {"step": 6, "ops": [entries[6]["ops"][1]]}
        _write_journal(broken, [*entries[:5], accepted, selected])

        repaired = repair_journal(broken)

        assert repaired.truncated
        assert repaired.kept_through == 5
        assert [entry.step for entry in repaired.dropped] == [5, 6]
        assert "now ends at step 5: 2 journal entries after it" in repaired.message
        assert "Lane main is checked out" in repaired.message
        assert repaired.lost_lanes == []
        assert "backup file" not in repaired.message
        assert _steps(broken) == [1, 2, 3, 4, 5]
        FlowStore.open(broken).close()

    def test_a_cut_that_drops_another_lane_names_it(self, broken: Path) -> None:
        """The review's case: a lane is created and a cell added on it after
        the cut. Only the checked-out lane comes back from disk."""
        entries = _fixture_entries()
        accepted = entries[6] | {"step": 5, "ops": [entries[6]["ops"][0]]}
        selected = entries[6] | {"step": 6, "ops": [entries[6]["ops"][1]]}
        lane = "01M8NT4WG8NN0NQH8DW9MNTX99"
        created = entries[0] | {
            "step": 7,
            "branch": lane,
            "intent": "created lane exp",
            "ops": [
                {
                    "op": "branch_created",
                    "branch_id": lane,
                    "name": "exp",
                    "parent_branch_id": entries[0]["ops"][1]["branch_id"],
                    "fork_step": 6,
                }
            ],
        }
        gamma = _cell_on(entries[6], step=8, lane=lane, slug="gamma")
        _write_journal(broken, [*entries[:5], accepted, selected, created, gamma])

        repaired = repair_journal(broken)

        assert repaired.truncated
        assert repaired.kept_through == 5
        assert repaired.checked_out == "main"
        assert repaired.lost_lanes == ["exp"]
        assert not repaired.lost_unknown
        assert (
            "Lane main is checked out, so its cells and flow.yaml are read back "
            "from disk when the notebook opens" in repaired.message
        )
        assert (
            "Lane exp is not checked out, so its changes after step 5 are only "
            "in the backup file." in repaired.message
        )
        store = FlowStore.open(broken)
        try:
            assert [branch.name for branch in store.index.branches()] == ["main"]
        finally:
            store.close()

    def test_a_backward_line_on_another_lane_names_it(self, broken: Path) -> None:
        entries = _fixture_entries()
        lane = "01M8NT4WG8NN0NQH8DW9MNTX99"
        created = entries[0] | {
            "step": 6,
            "branch": lane,
            "intent": "created lane exp",
            "ops": [
                {
                    "op": "branch_created",
                    "branch_id": lane,
                    "name": "exp",
                    "parent_branch_id": entries[0]["ops"][1]["branch_id"],
                    "fork_step": 5,
                }
            ],
        }
        gamma = _cell_on(entries[6], step=4, lane=lane, slug="gamma")
        _write_journal(broken, [*entries[:5], created, gamma])

        repaired = repair_journal(broken)

        assert not repaired.truncated
        assert [entry.step for entry in repaired.dropped] == [4]
        assert repaired.lost_lanes == ["exp"]
        assert (
            "Lane exp is not checked out, so its changes in those entries are "
            "only in the backup file." in repaired.message
        )

    def test_a_dropped_line_that_names_no_lane_is_told(self, broken: Path) -> None:
        entries = _fixture_entries()
        accepted = entries[6] | {
            "step": 4,
            "branch": None,
            "ops": [entries[6]["ops"][0]],
        }
        _write_journal(broken, [*entries[:5], accepted])

        repaired = repair_journal(broken)

        assert repaired.lost_lanes == []
        assert repaired.lost_unknown
        assert "Some left-out entries name no lane" in repaired.message

    def test_a_kept_version_whose_parent_was_left_out_cuts_the_journal_short(
        self, broken: Path
    ) -> None:
        """The verifier's c2: a backward line accepts a ghost cell's first
        version, and a kept line accepts the next one on top of it. Replay
        takes the dangling parent, so only the integrity check catches it."""
        entries = _fixture_entries()
        ghost = _cell_on(entries[6], step=5, lane=entries[4]["branch"], slug="ghost")
        first_uid = ghost["ops"][0]["uid"]
        first_version = ghost["ops"][0]["version_id"]
        ghost["ops"] = ghost["ops"][:1]
        second_version = "01M8NT52NFT163TKR7VXVC0007"
        on_top = entries[6] | {
            "step": 7,
            "intent": "edited ghost",
            "ops": [
                ghost["ops"][0]
                | {"version_id": second_version, "parent_version_id": first_version}
            ],
        }
        _write_journal(broken, [*entries[:5], ghost, entries[6], on_top])

        repaired = repair_journal(broken)

        assert repaired.truncated
        assert [entry.step for entry in repaired.dropped] == [5, 6, 7]
        assert _steps(broken) == [1, 2, 3, 4, 5]
        kept = _journal(broken).read_text()
        for dropped_id in (first_uid, first_version, second_version):
            assert dropped_id not in kept
        FlowStore.open(broken).close()

    def test_a_start_that_does_not_replay_is_cut_back_to_one_that_does(
        self, broken: Path
    ) -> None:
        entries = _fixture_entries()
        selected = entries[6] | {"step": 6, "ops": [entries[6]["ops"][1]]}
        accepted = entries[6] | {"step": 6, "ops": [entries[6]["ops"][0]]}
        _write_journal(broken, [*entries[:5], selected, accepted])

        repaired = repair_journal(broken)

        assert repaired.truncated
        assert [entry.step for entry in repaired.dropped] == [6, 6]
        assert _steps(broken) == [1, 2, 3, 4, 5]
        FlowStore.open(broken).close()

    def test_a_journal_without_its_creation_entry_is_not_offered_a_repair(
        self, broken: Path
    ) -> None:
        entries = _fixture_entries()
        selected = entries[6] | {"step": 1, "ops": [entries[6]["ops"][1]]}
        _write_journal(broken, [selected, entries[0]])
        original = _journal(broken).read_bytes()

        with pytest.raises(JournalCorruption, match="steps backwards") as refused:
            FlowStore.open(broken)
        assert not refused.value.repairable
        with pytest.raises(FlowError, match="could not be repaired"):
            repair_journal(broken)

        assert _journal(broken).read_bytes() == original
        assert list(_journal(broken).parent.glob("journal.jsonl.corrupt-*")) == []

    def test_nothing_in_this_process_opens_a_notebook_under_repair(
        self, broken: Path
    ) -> None:
        repairing = OwnerLock.acquire(broken / ".lumlflow", sole=True)
        try:
            with pytest.raises(FlowOpenElsewhere, match="being repaired"):
                FlowStore.open(broken)
        finally:
            repairing.release()
        assert not held_here(broken / ".lumlflow")


def _fixture_entries() -> list[dict[str, Any]]:
    journal = FIXTURES / "journal_steps_backwards.jsonl"
    return [json.loads(line) for line in journal.read_bytes().splitlines()]


def _cell_on(
    template: dict[str, Any], *, step: int, lane: str, slug: str
) -> dict[str, Any]:
    """`template`'s cell-adding entry, as a new cell `slug` added on `lane`."""
    uid = f"01M8NT52NFT163TKR7VXVA{step:04d}"
    version = f"01M8NT52NFT163TKR7VXVB{step:04d}"
    accepted, selected = template["ops"]
    return template | {
        "step": step,
        "branch": lane,
        "intent": f"added {slug}",
        "ops": [
            accepted | {"uid": uid, "version_id": version, "slug": slug},
            selected | {"branch_id": lane, "uid": uid, "version_id": version},
        ],
    }


def _write_journal(flow_dir: Path, entries: list[dict[str, Any]]) -> None:
    _journal(flow_dir).write_text(
        "".join(json.dumps(entry) + "\n" for entry in entries)
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX links and modes")
class TestASuppliedLockEntry:
    def _lock(self, flow_dir: Path) -> Path:
        return flow_dir / ".lumlflow" / OWNER_LOCK_NAME

    def test_a_linked_lock_leaves_the_file_it_points_at_alone(
        self, flow_dir: Path, tmp_path: Path
    ) -> None:
        mine = tmp_path / "mine.txt"
        mine.write_text("nothing of the notebook's\n")
        self._lock(flow_dir).unlink()
        self._lock(flow_dir).symlink_to(mine)

        with pytest.raises(FlowError, match="not a lumlflow lock file"):
            FlowStore.open(flow_dir)

        assert mine.read_text() == "nothing of the notebook's\n"
        assert not held_here(flow_dir / ".lumlflow")
        assert read_owner(flow_dir / ".lumlflow") == {}

    def test_a_link_to_nothing_creates_nothing(
        self, flow_dir: Path, tmp_path: Path
    ) -> None:
        self._lock(flow_dir).unlink()
        self._lock(flow_dir).symlink_to(tmp_path / "absent.txt")

        with pytest.raises(FlowError, match="not a lumlflow lock file"):
            FlowStore.open(flow_dir)

        assert not (tmp_path / "absent.txt").exists()

    def test_a_link_to_nothing_creates_nothing_without_nofollow(
        self, flow_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Windows has no O_NOFOLLOW."""
        monkeypatch.setattr(owner_module, "_NOFOLLOW", 0)
        self._lock(flow_dir).unlink()
        self._lock(flow_dir).symlink_to(tmp_path / "absent.txt")

        with pytest.raises(FlowError, match="not a lumlflow lock file"):
            FlowStore.open(flow_dir)

        assert not (tmp_path / "absent.txt").exists()
        self._lock(flow_dir).unlink()
        FlowStore.open(flow_dir).close()
        FlowStore.open(flow_dir).close()
        assert read_owner(flow_dir / ".lumlflow")["pid"] == os.getpid()

    def test_a_second_name_for_another_file_is_not_written_over(
        self, flow_dir: Path, tmp_path: Path
    ) -> None:
        mine = tmp_path / "mine.txt"
        mine.write_text("nothing of the notebook's\n")
        self._lock(flow_dir).unlink()
        os.link(mine, self._lock(flow_dir))

        with pytest.raises(FlowError, match="not a lumlflow lock file"):
            FlowStore.open(flow_dir)

        assert mine.read_text() == "nothing of the notebook's\n"

    def test_a_file_that_holds_something_else_is_not_written_over(
        self, flow_dir: Path
    ) -> None:
        self._lock(flow_dir).write_text("not an owner record\n")

        with pytest.raises(FlowError, match="not a lumlflow lock file"):
            FlowStore.open(flow_dir)

        assert self._lock(flow_dir).read_text() == "not an owner record\n"
        assert not held_here(flow_dir / ".lumlflow")

    def test_the_refusal_keeps_no_hold_so_a_mended_notebook_opens(
        self, flow_dir: Path, tmp_path: Path
    ) -> None:
        self._lock(flow_dir).unlink()
        self._lock(flow_dir).symlink_to(tmp_path / "absent.txt")
        with pytest.raises(FlowError):
            FlowStore.open(flow_dir)

        self._lock(flow_dir).unlink()
        FlowStore.open(flow_dir).close()

        assert read_owner(flow_dir / ".lumlflow")["pid"] == os.getpid()

    def test_a_group_writable_store_gets_a_group_writable_lock(
        self, flow_dir: Path
    ) -> None:
        self._lock(flow_dir).unlink()
        (flow_dir / ".lumlflow").chmod(0o2775)
        before = os.umask(0o022)
        try:
            FlowStore.open(flow_dir).close()
        finally:
            os.umask(before)

        assert self._lock(flow_dir).stat().st_mode & 0o777 == 0o664

    def test_a_lock_an_older_lumlflow_left_is_opened_up_to_the_group(
        self, flow_dir: Path
    ) -> None:
        self._lock(flow_dir).chmod(0o644)
        (flow_dir / ".lumlflow").chmod(0o775)

        FlowStore.open(flow_dir).close()

        assert self._lock(flow_dir).stat().st_mode & 0o777 == 0o664

    def test_a_private_store_keeps_a_private_lock(self, flow_dir: Path) -> None:
        self._lock(flow_dir).unlink()
        (flow_dir / ".lumlflow").chmod(0o700)

        FlowStore.open(flow_dir).close()

        assert self._lock(flow_dir).stat().st_mode & 0o777 == 0o600

    def test_a_private_file_that_is_no_lock_is_not_opened_up_to_the_group(
        self, flow_dir: Path
    ) -> None:
        self._lock(flow_dir).write_text("not an owner record\n")
        self._lock(flow_dir).chmod(0o600)
        (flow_dir / ".lumlflow").chmod(0o775)

        with pytest.raises(FlowError, match="not a lumlflow lock file"):
            FlowStore.open(flow_dir)

        assert self._lock(flow_dir).stat().st_mode & 0o777 == 0o600

    def _store_in_another_group(self, flow_dir: Path) -> int:
        """A shared store whose group is not the lock's: the lock was made by
        an account whose own group differs, in a store without setgid."""
        other = next((g for g in os.getgroups() if g != os.getgid()), None)
        if other is None:
            pytest.skip("needs a second group")
        os.chown(self._lock(flow_dir), -1, os.getgid())
        os.chown(flow_dir / ".lumlflow", -1, other)
        (flow_dir / ".lumlflow").chmod(0o775)
        return other

    def test_the_lock_takes_the_group_of_the_store(self, flow_dir: Path) -> None:
        group = self._store_in_another_group(flow_dir)

        FlowStore.open(flow_dir).close()

        status = self._lock(flow_dir).stat()
        assert status.st_gid == group
        assert status.st_mode & 0o777 == 0o664

    def test_a_lock_left_in_another_group_is_not_opened_up_to_it(
        self, flow_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._store_in_another_group(flow_dir)

        def refused(*_: object) -> None:
            raise PermissionError("not a member")

        monkeypatch.setattr(owner_module.os, "fchown", refused)
        FlowStore.open(flow_dir).close()

        status = self._lock(flow_dir).stat()
        assert status.st_gid == os.getgid()
        assert status.st_mode & 0o070 == 0
