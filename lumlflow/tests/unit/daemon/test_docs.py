from pathlib import Path

from lumlflow.flow.daemon import docs
from lumlflow.flow.daemon.workspace import NON_LOOPBACK_WARNING
from lumlflow.flow.store.flowstore import store_dir

from lumlflow_kernel import models
from tests.helpers.daemon import (
    REPORT_CELL,
    SCORE_CELL,
    daemon_api,
    make_workspace,
    no_git_words,
    write_cell,
)

README = Path(__file__).resolve().parents[3] / "README.md"
PUBLIC_DOCS = (
    Path(__file__).resolve().parents[4] / "docs" / "docs" / "apps" / "lumlflow"
)
PUBLIC_GUIDE = PUBLIC_DOCS / "lumlflow.md"
NOTEBOOK_DOCS = PUBLIC_DOCS / "notebooks"


def _notebook_guide() -> str:
    return "\n\n".join(
        page.read_text("utf-8") for page in sorted(NOTEBOOK_DOCS.glob("*.md"))
    )


def test_the_served_guide_names_the_current_agent_surface() -> None:
    guide = docs.CHEATSHEET

    assert "Experiments tracker" in guide
    assert "returns a reference" in guide
    assert "lumlflow cells move" in guide
    assert "lumlflow agents list" in guide
    assert "lumlflow guide" in guide
    assert "lumlflow mcp" in guide
    assert "`checkpoint`" in guide
    assert 'lumlflow checkpoint -m "why" [--step <step>]' in guide
    assert "worth finding again" in guide
    assert "--workspace" not in guide
    assert "lane" in guide


def test_both_guides_say_what_a_model_output_must_be() -> None:
    for guide in (docs.CHEATSHEET, (NOTEBOOK_DOCS / "cells.md").read_text("utf-8")):
        flat = " ".join(guide.split())
        start = flat.index("A `model` output is what")
        definition = flat[start : flat.index("returns something else fails", start)]
        for library in models.MODULE_PREFIX_TO_FLAVOR:
            assert library in definition
        assert "fitted model object" in definition
        assert "`ModelReference` that `ctx.tracker.log_model` returns" in definition
        assert "sklearn needs" in definition
        assert "consume the training frame as an input" in definition
        assert "a dict of weights" in definition and "is an `asset`" in definition
        assert "links it to the run's experiment" in flat


def test_the_user_guide_does_not_describe_the_removed_file_lock() -> None:
    guide = _notebook_guide()

    assert '"The agent is working in the files."' not in guide
    assert "saved · not yet written to files" not in guide


def test_user_facing_docs_describe_the_shipped_flow_boundaries() -> None:
    guide = _notebook_guide()
    readme = README.read_text("utf-8")
    public_guide = PUBLIC_GUIDE.read_text("utf-8")

    assert "## What to commit" in guide
    assert "## What a clone sees" in guide
    for phrase in (
        "experiment itself lives only in the tracker",
        "declares or consumes an `experiment` output needs `luml-sdk`",
        "run `lumlflow ui /path/to/folder`",
        "in the folder of the notebook and then in each folder above it",
        "**Auto below**",
        "user settings of the agent",
        "Flow does not add files to your project",
        "cells/*.py",
        "flow.yaml",
        ".lumlflow/",
        ".gitignore",
        "git init",
        "Flow starts a new history from the files in `cells/`",
        "projection completed",
        "lumlflow rewind",
        "uv add luml-sdk",
        "schema version of the notebook store and the version supported",
        "makes a new history from `cells/` and `flow.yaml`",
        "lumlflow doctor",
        "daemon log",
    ):
        assert phrase in guide
    for removed in (
        "generated `AGENTS.md`",
        "`lumlflow promote",
        "`lumlflow asset diff",
        "`lumlflow root`",
        "Models link to their model card",
        "edit params from the card",
    ):
        assert removed not in guide

    assert "&directory=" in guide
    assert "&log=" in guide

    quickstart = [
        readme.index("uv tool install lumlflow"),
        readme.index("pipx install lumlflow"),
        readme.index("uv init"),
        readme.index("uv add pandas pyarrow"),
        readme.index("lumlflow ui"),
    ]
    assert quickstart == sorted(quickstart)
    assert NON_LOOPBACK_WARNING in readme
    assert "## Notebooks" in readme
    assert "docs.luml.ai/apps/lumlflow/notebooks/overview" in readme
    assert "## Notebooks" in public_guide
    assert "./notebooks/overview.md" in public_guide


async def test_flow_operations_write_no_agent_guide_into_the_workspace(
    tmp_path: Path,
) -> None:
    root = make_workspace(tmp_path / "project", flows=("churn", "sales"))
    write_cell(root / "churn.flow", "score", SCORE_CELL)

    async with daemon_api(root) as api:
        assert "agent.connect" not in api.methods
        await api.status({})
        await api.flow_open({"flow": "churn"})
        await api.run({"flow": "churn", "target": "score"})

    assert not (root / "AGENTS.md").exists()


async def test_a_teams_own_instructions_are_never_rewritten(tmp_path: Path) -> None:
    root = make_workspace(tmp_path / "project")
    path = root / "AGENTS.md"
    original = "# Our house rules\n\nRun the linter before you finish.\n"
    path.write_text(original, encoding="utf-8")

    async with daemon_api(root) as api:
        await api.status({})
        await api.flow_open({"flow": "churn"})

    assert path.read_text("utf-8") == original


async def test_flow_operations_do_not_write_a_checkout_sidecar(tmp_path: Path) -> None:
    root = make_workspace(tmp_path / "project")
    flow = root / "churn.flow"
    write_cell(flow, "score", SCORE_CELL)
    write_cell(flow, "report", REPORT_CELL)

    async with daemon_api(root) as api:
        await api.flow_open({"flow": "churn"})
        await api.run({"flow": "churn", "target": "report"})

    assert not (store_dir(flow) / "CHECKOUT.md").exists()


def test_the_served_guide_never_speaks_the_vocabulary_git_owns() -> None:
    no_git_words(docs.CHEATSHEET, "the cheatsheet")


def test_the_served_guide_states_the_current_cell_name_rule() -> None:
    from lumlflow.flow.dsl import portable

    assert portable.CELL_NAME_RULE in docs.CHEATSHEET
