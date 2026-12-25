import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from luml_runner_protocol import Workspace
from luml_session_runner.workspaces import WorkspaceRegistry

NO_LOGIN = (
    b"fatal: could not read Username for 'https://github.com': "
    b"terminal prompts disabled\n"
)
REFUSED = (
    b"remote: Repository not found.\n"
    b"fatal: repository 'https://github.com/acme/main/' not found\n"
)


def failing_git(output: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(args: list[str], **options: object) -> None:
        raise subprocess.CalledProcessError(128, args, stderr=output)

    monkeypatch.setattr("luml_session_runner.workspaces.run_workspace_command", fail)


@pytest.mark.parametrize(
    ("link", "secrets", "output", "reason"),
    [
        (
            "https://github.com/acme/main",
            {"GITHUB_API_KEY": "named-wrongly"},
            NO_LOGIN,
            "Could not clone https://github.com/acme/main: it needs a login. "
            "Add a secret named GITHUB_TOKEN to the agent.",
        ),
        (
            "https://github.com/acme/main",
            {"GITHUB_TOKEN": "no-access"},
            REFUSED,
            "Could not clone https://github.com/acme/main: "
            "the agent's secret GITHUB_TOKEN does not allow it.",
        ),
        (
            "https://git.example/acme/main",
            {"GITHUB_TOKEN": "other-host"},
            NO_LOGIN,
            "Could not clone https://git.example/acme/main: it needs a login, "
            "and the client has no login for git.example.",
        ),
        (
            "https://github.com/acme/main",
            {},
            b"fatal: Remote branch main not found in upstream origin\n",
            "Could not clone https://github.com/acme/main: it has no branch main.",
        ),
        (
            "https://github.com/acme/main",
            {},
            b"warning: You appear to have cloned an empty repository.\n"
            b"fatal: Remote branch main not found in upstream origin\n",
            "Could not clone https://github.com/acme/main: it has no branch main.",
        ),
        (
            "https://github.com/acme/main",
            {},
            b"fatal: unable to access 'https://github.com/acme/main/': timed out\n",
            "Git clone failed: fatal: unable to access "
            "'https://github.com/acme/main/': timed out",
        ),
        ("https://github.com/acme/main", {}, b"", "Git clone failed"),
    ],
)
def test_failed_clone_says_which_login_is_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    link: str,
    secrets: dict[str, str],
    output: bytes,
    reason: str,
) -> None:
    failing_git(output, monkeypatch)
    registry = WorkspaceRegistry(tmp_path, uuid4())
    workspace = Workspace(key="a", repository=link, branch="main")

    with pytest.raises(ValueError, match="^" + reason.replace(".", r"\.") + "$"):
        registry.checkout(workspace, secrets)

    assert all(value not in reason for value in secrets.values())


def test_failed_push_says_the_secret_does_not_allow_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = WorkspaceRegistry(tmp_path, uuid4())
    registry.path("a").mkdir(parents=True)
    registry.path("a").with_suffix(".origin").write_text("https://github.com/acme/main")
    failing_git(
        b"remote: Permission to acme/main.git denied to bot.\n"
        b"fatal: unable to access 'https://github.com/acme/main/': "
        b"The requested URL returned error: 403\n",
        monkeypatch,
    )

    with pytest.raises(ValueError, match="does not allow it") as failure:
        registry.push("a", {"GITHUB_TOKEN": "read-only"})

    assert str(failure.value) == (
        "Could not push to https://github.com/acme/main: "
        "the agent's secret GITHUB_TOKEN does not allow it."
    )
