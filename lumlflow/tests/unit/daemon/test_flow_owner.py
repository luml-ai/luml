import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from lumlflow.flow.errors import FlowOpenElsewhere, JournalCorruption
from lumlflow.flow.store.flowstore import FlowStore

from tests.helpers.daemon import daemon_api, make_workspace, source_of
from tests.helpers.owner import Owner

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def _journal(flow_dir: Path) -> Path:
    return flow_dir / ".lumlflow" / "journal.jsonl"


async def test_a_notebook_open_in_another_lumlflow_is_refused(tmp_path: Path) -> None:
    flow_dir = tmp_path / "dd.flow"
    FlowStore.init(flow_dir).close()
    before = _journal(flow_dir).read_bytes()
    manifest = (flow_dir / "flow.yaml").read_bytes()
    owner = Owner(flow_dir)
    try:
        async with daemon_api(tmp_path) as api:
            with pytest.raises(FlowOpenElsewhere, match="already open in another"):
                await api.flow_open({"flow": str(flow_dir)})
            assert api.hub.attached(flow_dir) is None
        assert _journal(flow_dir).read_bytes() == before
        assert (flow_dir / "flow.yaml").read_bytes() == manifest

        owner.close_store()
        async with daemon_api(tmp_path) as api:
            opened = await api.flow_open({"flow": str(flow_dir)})
        assert opened is not None
    finally:
        owner.stop()


async def test_a_journal_that_steps_backwards_is_repaired_then_opens(
    tmp_path: Path,
) -> None:
    journal = FIXTURES / "journal_steps_backwards.jsonl"
    flow_id = json.loads(journal.read_bytes().splitlines()[0])["ops"][0]["flow_id"]
    flow_dir = tmp_path / "dd.flow"
    (flow_dir / ".lumlflow").mkdir(parents=True)
    (flow_dir / "cells").mkdir()
    (flow_dir / "flow.yaml").write_text(
        yaml.safe_dump({"flow_id": flow_id, "name": "dd"})
    )
    shutil.copy(journal, _journal(flow_dir))

    async with daemon_api(tmp_path) as api:
        with pytest.raises(JournalCorruption) as refused:
            await api.flow_open({"flow": str(flow_dir)})
        assert refused.value.repairable

        repaired = await api.flow_repair({"flow": str(flow_dir)})
        assert repaired["repaired"] is True
        assert repaired["truncated"] is False
        assert [entry["step"] for entry in repaired["dropped"]] == [4, 5]
        assert repaired["backup"] in repaired["message"]
        assert Path(repaired["backup"]).read_bytes() == journal.read_bytes()

        await api.flow_open({"flow": str(flow_dir)})
        again = await api.flow_repair({"flow": str(flow_dir)})
        assert again["repaired"] is False


NOTE = """
class Note:
    \"\"\"A note.\"\"\"
"""


@pytest.mark.parametrize(
    "split",
    [
        # Accepted at a step that goes back, selected at the next one: the
        # forward lines alone do not replay, the journal before them does.
        pytest.param(("accepted", -1, "selected", 0), id="up-to-the-first-backward"),
        # Selected before it is accepted: the journal before the first line
        # that goes back does not replay either, a shorter start does.
        pytest.param(("selected", 0, "accepted", 0), id="longest-replayable-start"),
    ],
)
async def test_a_repair_that_cuts_history_keeps_the_cells_on_disk(
    tmp_path: Path, split: tuple[str, int, str, int]
) -> None:
    root = make_workspace(tmp_path / "project")
    flow_dir = root / "churn.flow"
    async with daemon_api(root) as api:
        await api.flow_open({"flow": "churn"})
        await api.cells_new({"flow": "churn", "slug": "first", "source": NOTE})
        await api.cells_new(
            {"flow": "churn", "slug": "second", "source": NOTE + "# two\n"}
        )
    on_disk = {slug: source_of(flow_dir, slug) for slug in ("first", "second")}
    entries = [
        json.loads(line) for line in _journal(flow_dir).read_bytes().splitlines()
    ]
    *before, second = entries
    assert second["intent"] == "added second"
    parts: dict[str, Any] = {
        "accepted": [second["ops"][0]],
        "selected": [second["ops"][1]],
    }
    first_part, first_shift, last_part, last_shift = split
    _journal(flow_dir).write_text(
        "".join(
            json.dumps(entry) + "\n"
            for entry in [
                *before,
                second
                | {"ops": parts[first_part], "step": second["step"] + first_shift},
                second | {"ops": parts[last_part], "step": second["step"] + last_shift},
            ]
        )
    )

    async with daemon_api(root) as api:
        with pytest.raises(JournalCorruption) as refused:
            await api.flow_open({"flow": "churn"})
        assert refused.value.repairable

        repaired = await api.flow_repair({"flow": "churn"})
        assert repaired["repaired"] is True
        assert repaired["truncated"] is True
        assert len(repaired["dropped"]) == 2
        assert "2 journal entries after it were left out" in repaired["message"]
        assert repaired["backup"] in repaired["message"]

        await api.flow_open({"flow": "churn"})
        listed = await api.cells_list({"flow": "churn"})
        assert sorted(cell["slug"] for cell in listed["cells"]) == ["first", "second"]
        for slug, source in on_disk.items():
            shown = await api.cells_show({"flow": "churn", "slug": slug})
            assert shown["source"] == source_of(flow_dir, slug) == source
