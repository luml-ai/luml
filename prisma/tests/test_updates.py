import asyncio
import grp
import json
import os
import pwd
import stat
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import httpx2
import pytest

from luml_prisma import updates
from luml_prisma.client import Identity, run
from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message, MessageQueue


def delivery(number: int, kind: str, key: str | None) -> dict[str, object]:
    return {"id": str(UUID(int=number)), "type": kind, "key": key, "content": {}}


async def test_update_allows_completion_on_another_key_then_waits_for_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    busy, completed, confirming = asyncio.Event(), asyncio.Event(), asyncio.Event()
    release_confirmation, installing = asyncio.Event(), asyncio.Event()
    harness = MockHarness("mock", {"update": {"version": 1}}, tmp_path / "memory")
    rows = [delivery(1, "work", "A"), delivery(2, "update", "client")]

    async def work(harness: MockHarness, message: Message) -> None:
        busy.set()
        await completed.wait()

    async def complete(harness: MockHarness, message: Message) -> None:
        assert harness.setup["role"] == "Changed role"
        completed.set()

    async def install(
        data_dir: Path,
        message_id: UUID,
        content: dict[str, object],
        require_pending: Callable[[], Awaitable[None]],
    ) -> None:
        assert release_confirmation.is_set()
        installing.set()

    async def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=rows)
        if request.url.path == "/setup":
            return httpx2.Response(200, json={"role": "Changed role"})
        number = UUID(request.url.path.split("/")[2]).int
        assert json.loads(request.content) == {"status": "done"}
        if number == 1:
            confirming.set()
            await release_confirmation.wait()
        rows[:] = [row for row in rows if row["id"] != str(UUID(int=number))]
        return httpx2.Response(204)

    monkeypatch.setattr("luml_prisma.messages.update_client", install)
    async with (
        asyncio.timeout(3),
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, harness, 1)
        queue.handlers.update(work=work, complete=complete)
        await queue.poll(tasks)
        await busy.wait()
        rows.extend([delivery(3, "setup changed", "B"), delivery(4, "complete", "B")])
        await queue.poll(tasks)
        await confirming.wait()
        assert not installing.is_set()
        release_confirmation.set()
        await installing.wait()


@pytest.mark.parametrize("key", [None, "work"])
async def test_install_failure_releases_only_deliveries_still_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str | None
) -> None:
    installing, finish = asyncio.Event(), asyncio.Event()
    rows = [delivery(1, "update", "client")]
    handled: list[int] = []
    outcomes: dict[int, str] = {}

    async def install(*args: object) -> None:
        installing.set()
        await finish.wait()
        raise RuntimeError("installation failed")

    async def work(harness: MockHarness, message: Message) -> None:
        handled.append(message.id.int)

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=rows)
        outcomes[UUID(request.url.path.split("/")[2]).int] = json.loads(
            request.content
        )["status"]
        return httpx2.Response(204)

    monkeypatch.setattr("luml_prisma.messages.update_client", install)
    async with (
        asyncio.timeout(3),
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        harness = MockHarness("mock", {"update": {"version": 1}}, tmp_path / "memory")
        queue = MessageQueue(client, harness, 1)
        queue.handlers["work"] = work
        await queue.poll(tasks)
        await installing.wait()
        withdrawn = delivery(2, "work", key)
        rows.extend([withdrawn, delivery(3, "work", key)])
        await queue.poll(tasks)
        await asyncio.sleep(0)
        assert not handled
        rows.remove(withdrawn)
        await queue.poll(tasks)
        finish.set()
    assert handled == [3]
    assert outcomes == {1: "failed", 3: "done"}


@pytest.mark.parametrize("expires_during_install", [False, True])
async def test_withdrawn_or_expired_update_never_switches_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expires_during_install: bool
) -> None:
    message = Message(
        UUID(int=1), "update", "client", {"target": "client", "version": "1.0"}
    )
    polls = 0

    def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal polls
        assert request.url.path == "/poll"
        polls += 1
        if polls == 1 or (polls == 2 and expires_during_install):
            return httpx2.Response(
                200,
                json=[
                    {
                        "id": str(message.id),
                        "type": "update",
                        "key": "client",
                        "content": message.content,
                    }
                ],
            )
        return httpx2.Response(204)

    install = AsyncMock(return_value=tmp_path / "releases/1.0")
    launch = Mock()
    monkeypatch.setattr(updates, "_stage", install)
    monkeypatch.setattr(updates, "_launch", launch)
    harness = MockHarness("mock", {"update": {"version": 1}}, tmp_path / "memory")
    async with httpx2.AsyncClient(
        base_url="https://platform.example", transport=httpx2.MockTransport(respond)
    ) as client:
        queue = MessageQueue(client, harness, 1)
        async with asyncio.TaskGroup() as tasks:
            await queue.poll(tasks)
    assert not queue.processing
    assert install.await_count == int(expires_during_install)
    launch.assert_not_called()


@pytest.mark.parametrize(
    ("content", "error"),
    [
        ({"target": "model", "version": "1.2.3"}, "Only client"),
        ({"target": "client", "version": "0.1"}, "newer"),
        ({"target": "client"}, "exact"),
        ({"target": "client", "version": "1.*"}, "exact"),
        ({"target": "client", "version": "01.2"}, "exact"),
        ({"target": "client", "version": "1 --index-url other"}, "exact"),
        ({"target": "client", "version": "../release"}, "exact"),
        ({"target": "client", "version": "1" * 100}, "exact"),
    ],
)
async def test_invalid_update_never_starts_install(
    tmp_path: Path, content: dict[str, object], error: str
) -> None:
    with pytest.raises(ValueError, match=error):
        await updates.update_client(tmp_path, UUID(int=1), content, AsyncMock())
    assert not list(tmp_path.iterdir())


async def test_redelivered_update_already_running_is_acknowledged(
    tmp_path: Path,
) -> None:
    await updates.update_client(
        tmp_path,
        UUID(int=1),
        {"target": "client", "version": f"{updates.__version__}.0"},
        AsyncMock(),
    )
    assert not list(tmp_path.iterdir())


async def test_client_without_update_capability_returns_not_supported(
    tmp_path: Path,
) -> None:
    harness = MockHarness("mock", {}, tmp_path / "memory")
    responses: list[dict[str, str]] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=[delivery(1, "update", "client")])
        responses.append(json.loads(request.content))
        return httpx2.Response(204)

    async with httpx2.AsyncClient(
        base_url="https://platform.example", transport=httpx2.MockTransport(respond)
    ) as client:
        queue = MessageQueue(client, harness, 1)
        async with asyncio.TaskGroup() as tasks:
            await queue.poll(tasks)
    assert responses == [{"status": "not supported"}]


@pytest.mark.parametrize("uv", ["/usr/bin/uv", None], ids=["uv", "pip-fallback"])
async def test_install_failure_preserves_active_release_and_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, uv: str | None
) -> None:
    releases = tmp_path / "releases"
    releases.mkdir(mode=0o700)
    (releases / "active").write_text("0.2.0")
    (tmp_path / "identity.json").write_text("saved identity")
    install = AsyncMock(side_effect=RuntimeError("Could not install"))
    launch = Mock()
    monkeypatch.setattr(updates.shutil, "which", lambda _: uv)
    monkeypatch.setattr(updates, "_check_command", install)
    monkeypatch.setattr(updates, "_launch", launch)
    with pytest.raises(RuntimeError, match="Could not install"):
        await updates.update_client(
            tmp_path,
            UUID(int=77),
            {"target": "client", "version": "1.0rc1"},
            AsyncMock(),
        )
    args = install.call_args.args[0]
    assert args[:3] == ([uv, "pip", "install"] if uv else [sys.executable, "-m", "pip"])
    assert "--only-binary=:all:" in args
    assert Path(args[args.index("--target") + 1]).is_relative_to(releases)
    assert args[-1] == "luml-prisma==1.0rc1"
    assert list(releases.iterdir()) == [releases / "active"]
    assert (releases / "active").read_text() == "0.2.0"
    assert (tmp_path / "identity.json").read_text() == "saved identity"
    launch.assert_not_called()


def test_only_running_agent_release_is_selected_for_subsequent_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    version = f"{updates.__version__}.1"
    release = first / "releases" / version
    release.parent.mkdir(mode=0o700, parents=True)
    release.mkdir()
    launch = Mock()
    monkeypatch.setattr(updates, "_launch", launch)
    with monkeypatch.context() as candidate:
        candidate.setattr(updates, "__file__", str(release / "luml_prisma/updates.py"))
        updates.remember_release(second)
        updates.remember_release(first)
        updates.resume_release(first)
    updates.resume_release(second)
    launch.assert_not_called()
    updates.resume_release(first)
    launch.assert_called_once_with(release, version, "resume")
    assert not second.exists()


async def test_candidate_startup_failure_restarts_old_client_with_failure_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = "1.0"
    release = tmp_path / "releases" / version
    candidate = release / "luml_prisma"
    candidate.mkdir(parents=True)
    (candidate / "__init__.py").touch()
    (candidate / "client.py").write_text(
        "def main():\n    raise RuntimeError('broken')\n"
    )
    (candidate / "version.py").write_text(f"__version__ = '{version}'")
    metadata = release / "luml_prisma-1.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: luml-prisma\nVersion: 1.0\n")
    original = tmp_path / "base/luml_prisma"
    original.mkdir(parents=True)
    (original / "__init__.py").touch()
    (original / "client.py").write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text(os.environ['LUML_PRISMA_FAILED_UPDATE'])"
    )
    receipt = tmp_path / "receipt"
    message = UUID(int=77)
    process = await asyncio.create_subprocess_exec(
        *updates._launch_args(release, version, str(message), [str(receipt)]),
        env={**os.environ, "PYTHONPATH": str(original.parent)},
    )
    assert await process.wait() == 0
    assert receipt.read_text() == str(message)
    monkeypatch.setenv("LUML_PRISMA_FAILED_UPDATE", str(message))
    with pytest.raises(RuntimeError, match="could not start"):
        await updates.update_client(
            tmp_path, message, {"target": "client", "version": version}, AsyncMock()
        )


async def test_failed_first_poll_preserves_previously_active_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    releases = tmp_path / "releases"
    releases.mkdir(mode=0o700)
    (releases / "active").write_text("1.0")
    release = releases / "2.0"
    release.mkdir()
    monkeypatch.setattr(updates, "__file__", str(release / "luml_prisma/updates.py"))
    identity = Identity("https://platform.example", "pair_test")
    harness = MockHarness("mock", {}, tmp_path / "memory")

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/setup":
            return httpx2.Response(200, json={"role": "Current"})
        if request.url.path == "/poll":
            return httpx2.Response(401, json={"detail": "Not authenticated"})
        return httpx2.Response(204)

    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=httpx2.MockTransport(respond)
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await run(client, harness, identity, tmp_path / "identity.json")
    assert harness.setup == {"role": "Current"}
    assert (releases / "active").read_text() == "1.0"


def use_group(
    monkeypatch: pytest.MonkeyPatch, members: list[str], *, own: bool = True
) -> None:
    monkeypatch.setattr(
        grp, "getgrgid", lambda gid: SimpleNamespace(gr_name="agent", gr_mem=members)
    )
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name="agent"))
    if not own:
        monkeypatch.setattr(os, "getegid", lambda: -1)


def test_update_accepts_group_writable_directories_of_a_private_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_group(monkeypatch, ["agent"])
    data = tmp_path / "home/.luml/prisma/client"
    data.mkdir(parents=True)
    for directory in (tmp_path / "home", tmp_path / "home/.luml", data):
        directory.chmod(0o775)
    assert updates._release_store(data, create=True) == data / "releases"
    assert stat.S_IMODE((data / "releases").stat().st_mode) == 0o700


@pytest.mark.parametrize(
    "unsafe",
    [
        "ancestor",
        "data",
        "shared-group",
        "foreign-group",
        "releases",
        "store-link",
        "release-link",
    ],
)
def test_restart_refuses_a_release_replaceable_by_other_users(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unsafe: str
) -> None:
    data = tmp_path / "agent"
    data.mkdir()
    releases = data / "releases"
    releases.mkdir(mode=0o700)
    version = "1.0"
    (releases / "active").write_text(version)
    use_group(
        monkeypatch,
        ["agent", "other"] if unsafe == "shared-group" else [],
        own=unsafe != "foreign-group",
    )
    if unsafe == "store-link":
        releases.rename(tmp_path / "shared")
        releases.symlink_to(tmp_path / "shared", target_is_directory=True)
    elif unsafe == "release-link":
        (releases / version).symlink_to(tmp_path, target_is_directory=True)
    elif unsafe in {"ancestor", "data"}:
        {"ancestor": tmp_path, "data": data}[unsafe].chmod(0o777)
    elif unsafe == "releases":
        releases.chmod(0o770)
    else:
        data.chmod(0o770)
    launch = Mock()
    monkeypatch.setattr(updates, "_launch", launch)
    updates.resume_release(data)
    launch.assert_not_called()


async def test_installer_failure_confirms_a_bounded_reason_without_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installer = tmp_path / "uv"
    installer.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "print('x' * 20000, file=sys.stderr)\n"
        "sys.exit('wheel unavailable from "
        "https://user:private@index.test/?token=secret "
        "for pair_sensitive')\n"
    )
    installer.chmod(0o700)
    monkeypatch.setattr(updates.shutil, "which", lambda _: str(installer))
    update = delivery(1, "update", "client") | {
        "content": {"target": "client", "version": "2.0"}
    }
    outcomes: list[dict[str, str]] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=[update])
        outcomes.append(json.loads(request.content))
        return httpx2.Response(204)

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        harness = MockHarness("mock", {"update": {"version": 1}}, tmp_path / "memory")
        await MessageQueue(client, harness, 1).poll(tasks)
    [outcome] = outcomes
    assert outcome["status"] == "failed"
    reason = outcome["reason"]
    assert "Could not install" in reason
    assert "wheel unavailable" in reason
    assert len(reason) <= 2048
    for secret in ("user:private", "token=secret", "pair_sensitive"):
        assert secret not in reason


@pytest.mark.parametrize(("active", "launched"), [("0.1", False), ("99.0", True)])
def test_staged_release_is_resumed_only_when_newer_than_the_installed_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, active: str, launched: bool
) -> None:
    releases = tmp_path / "releases"
    releases.mkdir(mode=0o700)
    (releases / "active").write_text(active)
    (releases / updates.__version__).mkdir()
    (releases / "previous").write_text(updates.__version__)
    launch = Mock()
    monkeypatch.setattr(updates, "_launch", launch)
    updates.resume_release(tmp_path)
    assert launch.called == launched


def staged_release(tmp_path: Path, version: str, client_source: str) -> Path:
    release = tmp_path / "releases" / version
    package = release / "luml_prisma"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (package / "client.py").write_text(client_source)
    (package / "version.py").write_text(f"__version__ = '{version}'")
    metadata = release / f"luml_prisma-{version}.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text(f"Name: luml-prisma\nVersion: {version}\n")
    original = tmp_path / "base/luml_prisma"
    original.mkdir(parents=True)
    (original / "__init__.py").touch()
    (original / "client.py").write_text(
        "import os, sys\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).write_text("
        "os.environ.get('LUML_PRISMA_UPDATE_REASON', 'restarted'))"
    )
    return release


@pytest.mark.parametrize(
    ("client_source", "rolled_back"),
    [
        (
            "import argparse\n"
            "def main():\n"
            "    argparse.ArgumentParser().exit(1, 'Platform refused the key\\n')\n",
            False,
        ),
        ("def main():\n    raise RuntimeError('broken')\n", True),
    ],
    ids=["client-exit", "crash"],
)
async def test_restart_keeps_the_release_unless_the_release_itself_fails(
    tmp_path: Path, client_source: str, rolled_back: bool
) -> None:
    release = staged_release(tmp_path, "2.0", client_source)
    releases = release.parent
    (releases / "active").write_text("2.0")
    (releases / "previous").write_text("1.0")
    receipt = tmp_path / "receipt"
    process = await asyncio.create_subprocess_exec(
        *updates._launch_args(release, "2.0", "resume", [str(receipt)]),
        env={**os.environ, "PYTHONPATH": str(tmp_path / "base")},
    )
    assert await process.wait() == (0 if rolled_back else 1)
    assert (releases / "active").read_text() == ("1.0" if rolled_back else "2.0")
    assert receipt.exists() == rolled_back


async def test_update_that_does_not_start_in_time_falls_back(tmp_path: Path) -> None:
    release = staged_release(
        tmp_path,
        "2.0",
        "import threading\ndef main():\n    threading.Event().wait()\n",
    )
    launcher = Path(updates.__file__).with_name("_launch.py")
    deadline_zero = (
        "import importlib.util\n"
        f"spec = importlib.util.spec_from_file_location('launch', {str(launcher)!r})\n"
        "launch = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(launch)\n"
        "launch.STARTUP_DEADLINE_SECONDS = 0\n"
        "launch.main()\n"
    )
    receipt = tmp_path / "receipt"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-P",
        "-c",
        deadline_zero,
        str(release),
        "2.0",
        str(UUID(int=77)),
        str(receipt),
        env={**os.environ, "PYTHONPATH": str(tmp_path / "base")},
    )
    async with asyncio.timeout(20):
        assert await process.wait() == 0
    assert "did not start within 0 seconds" in receipt.read_text()


@pytest.mark.parametrize("marker", [b"", b"malformed", b"\xff"])
def test_unreadable_active_marker_keeps_installed_client_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, marker: bytes
) -> None:
    releases = tmp_path / "releases"
    releases.mkdir(mode=0o700)
    (releases / "active").write_bytes(marker)
    launch = Mock()
    monkeypatch.setattr(updates, "_launch", launch)
    updates.resume_release(tmp_path)
    launch.assert_not_called()
    assert (releases / "active").read_bytes() == marker


@pytest.mark.parametrize("damaged", [b"invalid", b"\xff", None])
def test_new_release_recovers_the_last_valid_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damaged: bytes | None
) -> None:
    releases = tmp_path / "releases"
    releases.mkdir(mode=0o700)
    for version in ("1.0", "2.0"):
        (releases / version).mkdir()
    (releases / "previous").write_text("1.0")
    if damaged is not None:
        (releases / "active").write_bytes(damaged)
    monkeypatch.setattr(
        updates, "__file__", str(releases / "2.0/luml_prisma/updates.py")
    )
    updates.remember_release(tmp_path)
    assert (releases / "active").read_text() == "2.0"
    assert (releases / "previous").read_text() == "1.0"
    assert (releases / "1.0").is_dir()


async def test_failed_release_can_fall_back_with_an_unreadable_previous_marker(
    tmp_path: Path,
) -> None:
    release = staged_release(
        tmp_path, "2.0", "def main():\n    raise RuntimeError('broken')\n"
    )
    (release.parent / "active").write_text("2.0")
    (release.parent / "previous").write_bytes(b"\xff")
    receipt = tmp_path / "receipt"
    process = await asyncio.create_subprocess_exec(
        *updates._launch_args(release, "2.0", "resume", [str(receipt)]),
        env={**os.environ, "PYTHONPATH": str(tmp_path / "base")},
    )
    assert await process.wait() == 0
    assert receipt.exists()
    assert not (release.parent / "active").exists()


@pytest.mark.parametrize("when", ["before_check", "during_check", "retry"])
async def test_replaced_client_never_launches_staged_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    row = delivery(1, "update", "client")
    row["content"] = {"target": "client", "version": "1.0"}
    polls = 0

    def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal polls
        if request.url.path != "/poll":
            return httpx2.Response(204)
        polls += 1
        if polls == 3:
            queue.replaced = True
            if when == "retry":
                return httpx2.Response(503)
        return httpx2.Response(200, json=[row])

    async def install(releases: Path, version: str) -> Path:
        if when == "before_check":
            queue.replaced = True
        return tmp_path / "candidate"

    launch = Mock()
    monkeypatch.setattr(updates, "_stage", install)
    monkeypatch.setattr(updates, "_launch", launch)
    harness = MockHarness("mock", {"update": {"version": 1}}, tmp_path / "memory")
    async with httpx2.AsyncClient(
        base_url="https://platform.example", transport=httpx2.MockTransport(respond)
    ) as client:
        queue = MessageQueue(client, harness, 0)
        async with asyncio.TaskGroup() as tasks:
            await queue.poll(tasks)
    launch.assert_not_called()
    assert polls == (2 if when == "before_check" else 3)
