import asyncio
import base64
import json
import shlex
import shutil
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import httpx2
import pytest

import test_docker
import test_kubernetes
import test_runner
from codex_api import Command, Patch, Reply, Rotation, responses
from luml_runner_protocol import Control, Probe, Resume, Steer, Workspace
from luml_session_runner import codex, codex_login, codex_refresh, runner
from luml_session_runner.codex_login import login_file
from luml_session_runner.files import publish
from luml_session_runner.redaction import Redactor
from test_runner import REPO, START, TEXTS, Agent, Event

agent = test_runner.agent
logs = test_runner.logs
engine = test_docker.engine
cluster = test_kubernetes.cluster
CODEX = START.model_copy(
    update={
        "harness": "codex",
        "texts": TEXTS.model_copy(
            update={"instructions": TEXTS.instructions + "\nAsk using $question"}
        ),
    }
)
CLAIMS = (
    base64.urlsafe_b64encode(b'{"sub":"test","exp":4102444800}').decode().rstrip("=")
)
TOKENS = {
    "id_token": f"e30.{CLAIMS}.test",
    "access_token": "local-access-value",
    "refresh_token": "local-refresh-value",
    "account_id": "local-account-id",
}
LOGIN = json.dumps(
    {"auth_mode": "chatgpt", "tokens": TOKENS, "last_refresh": "2099-01-01T00:00:00Z"}
)


@pytest.fixture
def executable(agent: Agent, monkeypatch: pytest.MonkeyPatch) -> Path:
    agent.queue.harness.name = "codex"
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    binary = agent.path.parent / "codex"
    binary.touch(mode=0o700)
    monkeypatch.setenv("PATH", str(binary.parent))
    return binary


@pytest.mark.parametrize(
    ("login", "secrets", "reason"),
    [
        (
            {},
            {},
            "No Codex login on the client's machine. "
            "Start the client with one of: CODEX_AUTH_JSON, OPENAI_API_KEY",
        ),
        ({"CODEX_AUTH_JSON": "invalid"}, {}, "Invalid Codex login"),
        ({"CODEX_AUTH_JSON": '{"tokens":{}}'}, {}, "Invalid Codex login"),
        ({"OPENAI_API_KEY": "key"}, {"CODEX_HOME": "elsewhere"}, "settings"),
        (
            {"CODEX_AUTH_JSON": LOGIN},
            {"CODEX_REFRESH_TOKEN_URL_OVERRIDE": "elsewhere"},
            "settings",
        ),
        (
            {"OPENAI_API_KEY": "key"},
            {"OPENAI_API_KEY": "key"},
            "The agent secret OPENAI_API_KEY has the name of the Codex login. "
            "Remove it from the agent's secrets.",
        ),
        (
            {},
            {"OPENAI_API_KEY": "key", "CODEX_AUTH_JSON": LOGIN},
            "The agent secrets CODEX_AUTH_JSON, OPENAI_API_KEY have the names of "
            "Codex logins. Remove them from the agent's secrets.",
        ),
    ],
)
@pytest.mark.usefixtures("executable")
async def test_invalid_codex_settings(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    login: dict[str, str],
    secrets: dict[str, str],
    reason: str,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    for name, value in login.items():
        monkeypatch.setenv(name, value)
    agent.queue.harness.secrets = secrets
    await agent.send(CODEX)
    ended = await agent.next("ended")
    assert ended["status"] == "failed"
    assert reason in str(ended["reason"])


async def test_missing_codex_executable(agent: Agent, executable: Path) -> None:
    executable.unlink()
    await agent.send(CODEX)
    assert (await agent.next("ended"))["reason"] == "Codex executable not found"


@pytest.mark.parametrize("polled", [True, False])
async def test_steer_waits_for_a_yielded_command(tmp_path: Path, polled: bool) -> None:
    for name in ("home", "inputs", "receipts"):
        (tmp_path / name).mkdir()
    (tmp_path / "secret-names.json").write_text("[]")
    codex.command(
        tmp_path,
        [tmp_path],
        tmp_path / "memory",
        {},
        login={"OPENAI_API_KEY": "test-key"},
        binary="/bin/true",
    )
    process = await asyncio.create_subprocess_exec(
        tmp_path / "shell",
        "echo running; read -r line; echo finished",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    masks = Redactor({})
    steer = uuid4()
    receipt = tmp_path / "receipts" / f"{steer}.json"
    try:
        assert process.stdout
        async with asyncio.timeout(5):
            assert await process.stdout.readline() == b"running\n"
        publish(tmp_path / "inputs" / f"{steer}.txt", "Use holdout")
        other = codex.Hook(hook_event_name="PostToolUse", tool_name="update_plan")
        assert codex.handle_hook(tmp_path, other, masks) == {}
        assert not receipt.exists()
    finally:
        await process.communicate(b"proceed\n")
    if polled:
        completed = codex.Hook(
            hook_event_name="PostToolUse",
            tool_name="Bash",
            tool_response="running\nfinished\n",
        )
        assert codex.handle_hook(tmp_path, completed, masks) == {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": "Use holdout",
            }
        }
    else:
        next_command = codex.Hook(
            hook_event_name="PreToolUse",
            tool_name="Bash",
            tool_input={"command": "train again"},
        )
        assert codex.handle_hook(tmp_path, next_command, masks) == {
            "decision": "block",
            "reason": "Use holdout",
        }
    assert (tmp_path / "events").read_text().splitlines() == [
        "running",
        "finished",
        "Use holdout",
    ]
    assert json.loads(receipt.read_text())["message_id"] == str(steer)
    assert codex.handle_hook(tmp_path, other, masks) == {}


def test_codex_runs_inline_so_viewers_keep_their_scrollback(tmp_path: Path) -> None:
    (tmp_path / "home").mkdir()
    args = codex.command(
        tmp_path,
        [tmp_path],
        tmp_path / "memory",
        {},
        login={"OPENAI_API_KEY": "test-key"},
        binary="/bin/true",
    )
    assert "--no-alt-screen" in args


def test_config_turns_off_the_plugin_sync(tmp_path: Path) -> None:
    (tmp_path / "home").mkdir()
    codex.command(
        tmp_path,
        [tmp_path],
        tmp_path / "memory",
        {},
        login={"OPENAI_API_KEY": "test-key"},
        binary="/bin/true",
    )
    settings = tomllib.loads((tmp_path / "home/.codex/config.toml").read_text())
    assert settings["features"]["plugins"] is False


@pytest.mark.parametrize(
    ("model", "effort"), [(None, None), ("gpt-5.5", None), ("gpt-6-sol", "xhigh")]
)
def test_config_sets_only_the_chosen_model_and_effort(
    tmp_path: Path, model: str | None, effort: str | None
) -> None:
    (tmp_path / "home").mkdir()
    codex.command(
        tmp_path,
        [tmp_path],
        tmp_path / "memory",
        {},
        login={"OPENAI_API_KEY": "test-key"},
        binary="/bin/true",
        model=model,
        effort=effort,
    )
    settings = tomllib.loads((tmp_path / "home/.codex/config.toml").read_text())
    assert settings.get("model") == model
    assert settings.get("model_reasoning_effort") == effort
    assert settings["features"]["plugins"] is False


async def test_start_passes_its_model_and_effort_to_the_codex_session(
    agent: Agent, executable: Path
) -> None:
    executable.write_text(f"#!{sys.executable}\nimport signal\nsignal.pause()\n")
    run = uuid4()
    chosen = CODEX.model_copy(update={"model": "gpt-6-sol", "effort": "xhigh"})
    config = agent.registry.root / "sessions" / run.hex / "home/.codex/config.toml"
    async with asyncio.timeout(15), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(chosen, run))
        await agent.next("started")
        settings = tomllib.loads(config.read_text())
        await agent.send(Control(action="stop", session_id=run))
        assert (await agent.next("ended"))["status"] == "stopped"
    assert (settings["model"], settings["model_reasoning_effort"]) == (
        "gpt-6-sol",
        "xhigh",
    )


@pytest.mark.parametrize(
    ("access", "last_refresh"),
    [
        ("e30.eyJleHAiOjF9.test", "2099-01-01T00:00:00Z"),
        ("opaque", "2000-01-01T00:00:00Z"),
    ],
)
def test_parallel_sessions_refresh_a_shared_login_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, access: str, last_refresh: str
) -> None:
    login = json.dumps(
        {
            "tokens": {**TOKENS, "access_token": access, "login_owner_id": "owner"},
            "last_refresh": last_refresh,
        }
    )
    refreshed = {"access_token": "new-access", "refresh_token": "new-refresh"}
    grants: list[str] = []
    start = Barrier(2)

    def exchange(url: str, *, json: dict[str, str], timeout: float) -> httpx2.Response:
        grants.append(json["refresh_token"])
        return httpx2.Response(200, json=refreshed, request=httpx2.Request("POST", url))

    def launch() -> dict[str, str]:
        start.wait()
        path = login_file(tmp_path, login, prepare=True)
        return json.loads(path.read_text())["tokens"]

    monkeypatch.setattr(httpx2, "post", exchange)
    with ThreadPoolExecutor(max_workers=2) as pool:
        sessions = [pool.submit(launch) for _ in range(2)]
    assert grants == [TOKENS["refresh_token"]]
    for session in sessions:
        assert session.result() == {**TOKENS, **refreshed, "login_owner_id": "owner"}


def test_session_refresh_replays_a_lost_reply_and_rotates_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shared = login_file(tmp_path, LOGIN, prepare=True)
    folder = tmp_path / "sessions/test"
    (folder / "home/.codex").mkdir(parents=True)
    session = codex_refresh.SessionLogin(folder, shared)
    requests: list[str] = []

    def respond(path: Path, value: str) -> None:
        assert path == folder / "codex-refresh"
        assert value == codex_login.generation(shared.read_text())
        requests.append(value)
        if len(requests) == 1:
            publish(folder / "codex-refresh-failed", "")
            return
        publish(shared, LOGIN.replace("local-access-value", f"new-{len(requests)}"))

    monkeypatch.setattr(codex_refresh, "publish", respond)
    with codex_refresh.HTTPServer(
        ("127.0.0.1", 0), codex_refresh.handler(session)
    ) as server:
        server.timeout = 3

        def refresh(handle: str, status: int = 200) -> bytes:
            with ThreadPoolExecutor(max_workers=1) as pool:
                worker = pool.submit(server.handle_request)
                response = httpx2.post(
                    f"http://127.0.0.1:{server.server_port}/oauth/token",
                    json={"grant_type": "refresh_token", "refresh_token": handle},
                    trust_env=False,
                    timeout=3,
                )
                worker.result()
            assert response.status_code == status
            assert TOKENS["refresh_token"].encode() not in response.content
            return response.content

        first = session.handle
        refresh("unrelated", 403)
        assert not requests
        refresh(first, 503)
        reply = refresh(first)
        assert json.loads(reply)["access_token"] == "new-2"
        assert refresh(first) == reply
        second = json.loads(reply)["refresh_token"]
        assert second != first
        assert json.loads(refresh(second))["access_token"] == "new-3"
        refresh(first, 403)
        assert len(requests) == 3


async def test_bad_private_login_does_not_block_failure_delivery(
    agent: Agent, executable: Path, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_AUTH_JSON", LOGIN)
    executable.write_text(f"""#!{sys.executable}
from pathlib import Path
auth = Path.home() / ".codex/auth.json"
auth.write_text("invalid")
print("unfiltered private output")
raise SystemExit(1)
""")
    async with asyncio.timeout(15):
        await agent.send(CODEX)
        await agent.next("started")
        ended = await agent.next("ended")
    assert ended["status"] == "failed"
    assert ended["reason"] == "Invalid Codex login"
    assert "unfiltered private output" not in str(logs)


def test_saved_login_redaction_survives_missing_master_and_invalid_copy(
    tmp_path: Path,
) -> None:
    access = tmp_path / "access" / "session"
    access.parent.mkdir()
    original = runner.Access(secrets={}, login={"CODEX_AUTH_JSON": LOGIN})
    publish(access, original.model_dump_json())
    private = tmp_path / "sessions/session/home/.codex/auth.json"
    private.parent.mkdir(parents=True)
    publish(private, LOGIN.replace("local-refresh-value", "session-handle"))
    masks = runner.saved_redactor(access)
    assert masks.text("session-handle") == "[REDACTED:CODEX_AUTH_JSON]"
    publish(private, "broken")
    for _ in range(2):
        assert masks.chunk(b"private", final=True) == (
            b"[REDACTED: invalid Codex login]",
            b"",
        )
    publish(private, LOGIN.replace("local-access-value", "rotated"))
    assert masks.text("rotated") == "[REDACTED:CODEX_AUTH_JSON]"
    private.unlink()
    with pytest.raises(ValueError, match="Invalid Codex login"):
        masks.text("untracked")


def test_active_refresh_reuses_startup_rotation_and_recovers_after_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = login_file(tmp_path, LOGIN, prepare=True)
    stale = LOGIN.replace("2099", "2000")
    publish(path, stale)
    grants: list[str] = []

    def exchange(url: str, *, json: dict[str, str], timeout: float) -> httpx2.Response:
        grants.append(json["refresh_token"])
        index = len(grants)
        return httpx2.Response(
            503 if index == 2 else 200,
            json={"access_token": f"access-{index}", "refresh_token": f"grant-{index}"},
            request=httpx2.Request("POST", url),
        )

    monkeypatch.setattr(httpx2, "post", exchange)
    login_file(tmp_path, LOGIN, prepare=True)
    codex_login.refresh_session(path, codex_login.generation(stale))
    first = path.read_text()
    assert grants == [TOKENS["refresh_token"]]
    with pytest.raises(ValueError, match="Could not refresh Codex login"):
        codex_login.refresh_session(path, codex_login.generation(first))
    assert path.read_text() == first
    codex_login.refresh_session(path, codex_login.generation(first))
    assert grants == [TOKENS["refresh_token"], "grant-1", "grant-1"]
    assert codex_login.parse_login(path.read_text()).tokens.access_token == "access-3"


def test_idle_session_skips_an_already_expired_intermediate_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = login_file(tmp_path, LOGIN, prepare=True)
    expired = LOGIN.replace("2099", "2000").replace("local-refresh", "intermediate")
    publish(shared, expired)
    grants: list[str] = []

    def exchange(url: str, *, json: dict[str, str], timeout: float) -> httpx2.Response:
        grants.append(json["refresh_token"])
        return httpx2.Response(
            200, json={"access_token": "current"}, request=httpx2.Request("POST", url)
        )

    monkeypatch.setattr(httpx2, "post", exchange)
    for _ in range(2):
        codex_login.refresh_session(shared, codex_login.generation(LOGIN))
    assert grants == ["intermediate-value"]
    assert codex_login.parse_login(shared.read_text()).tokens.access_token == "current"


def test_busy_login_lock_times_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = login_file(tmp_path, LOGIN, prepare=True)
    with codex_login.login_lock(path):
        monkeypatch.setattr(codex_login, "LOCK_TIMEOUT", 0)
        with pytest.raises(ValueError, match="Timed out waiting for Codex login"):
            login_file(tmp_path, LOGIN, prepare=True)


def test_invalid_refresh_does_not_replace_the_shared_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = login_file(tmp_path, LOGIN, prepare=True)
    stale = LOGIN.replace("2099", "2000")
    publish(path, stale)
    response = httpx2.Response(
        200, json={"access_token": ""}, request=httpx2.Request("POST", "https://test")
    )
    monkeypatch.setattr(httpx2, "post", lambda *args, **kwargs: response)
    with pytest.raises(ValueError, match="Could not refresh Codex login"):
        login_file(tmp_path, LOGIN, prepare=True)
    assert path.read_text() == stale


@pytest.mark.parametrize("subscription", [True, False])
async def test_codex_container_mounts_only_the_selected_login(
    agent: Agent,
    engine: test_docker.Engine,
    monkeypatch: pytest.MonkeyPatch,
    subscription: bool,
) -> None:
    agent.queue.harness.name = "codex"
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    if subscription:
        monkeypatch.setenv("CODEX_AUTH_JSON", LOGIN)
    engine.fail_start = True
    await agent.send(CODEX)
    assert "Docker" in str((await agent.next("ended"))["reason"])
    config = engine.created[0]
    assert "/usr/local/bin/codex" in config["Cmd"]
    assert LOGIN not in str(config["Cmd"])
    mounts = config["HostConfig"]["Mounts"]
    shared = [m for m in mounts if "/codex/" in m["Target"]]
    assert len(shared) == int(subscription)
    if subscription:
        path = Path(shared[0]["Target"])
        assert path.parent == agent.registry.root / "codex"
        assert shared[0]["VolumeOptions"]["Subpath"] == str(
            path.relative_to(agent.registry.directory)
        )
        assert not shared[0]["ReadOnly"]
        assert (path / "auth.json").read_text() == LOGIN


async def test_login_is_absent_from_the_pod_spec(
    agent: Agent, cluster: test_kubernetes.Cluster, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.name = "codex"
    monkeypatch.setenv("CODEX_AUTH_JSON", LOGIN)
    cluster.failure = "ErrImagePull"
    await agent.send(CODEX)
    assert "ErrImagePull" in str((await agent.next("ended"))["reason"])
    pod = cluster.created[0]["spec"]
    for token in TOKENS.values():
        assert token not in str(pod)
    mounts = pod["containers"][0]["volumeMounts"]
    (login,) = (m for m in mounts if "/codex/" in m["subPath"])
    path = agent.registry.directory / login["subPath"]
    assert path.parent == agent.registry.root / "codex"
    assert (path / "auth.json").read_text() == LOGIN


async def test_codex_parallel_login_and_memory_are_shared_but_homes_are_private(
    agent: Agent, executable: Path, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_AUTH_JSON", LOGIN)
    executable.write_text(f"""#!{sys.executable}
import json, os, signal, subprocess
from pathlib import Path
assert os.isatty(0) and os.isatty(1)
config = Path.home() / ".codex"
hook = json.loads((config / "hooks.json").read_text())["hooks"]["PreToolUse"]
event = dict(hook_event_name="PreToolUse", tool_name="Bash",
             tool_input={{"command": "cat ~/.codex/auth.json"}})
response = subprocess.check_output(hook[0]["hooks"][0]["command"], shell=True,
                                   input=json.dumps(event).encode())
command = json.loads(response)["hookSpecificOutput"]["updatedInput"]["command"]
output = subprocess.check_output(command, shell=True)
(config / "output").write_bytes(output)
signal.pause()
""")
    ids = [uuid4(), uuid4()]
    folders = [agent.registry.root / "sessions" / run.hex for run in ids]
    configs = [folder / "home/.codex" for folder in folders]
    shared = login_file(agent.registry.root, LOGIN)
    handles: set[str] = set()
    async with asyncio.timeout(15), asyncio.TaskGroup() as tasks:
        for index, run in enumerate(ids):
            repo = REPO.model_copy(update={"key": str(index)})
            message = CODEX.model_copy(update={"workspaces": [repo]})
            tasks.create_task(agent.send(message, run))
            await agent.next("started")
            while not (configs[index] / "output").exists():
                await asyncio.sleep(0.01)
            auth = configs[index] / "auth.json"
            assert not auth.is_symlink()
            assert auth.stat().st_mode & 0o077 == 0
            tokens = json.loads(auth.read_text())["tokens"]
            assert tokens["refresh_token"] != TOKENS["refresh_token"]
            handles.add(tokens["refresh_token"])
            if index == 0:
                assert tokens["access_token"] == TOKENS["access_token"]
                publish(shared, LOGIN.replace("local-access", "new-access"))
            else:
                assert tokens["access_token"] == "new-access-value"
        assert len(handles) == 2
        assert not (configs[0] / "auth.json").samefile(configs[1] / "auth.json")
        assert (configs[0] / "auth.lock").samefile(configs[1] / "auth.lock")
        assert not configs[0].samefile(configs[1])
        with monkeypatch.context() as changed:
            changed.delenv("CODEX_AUTH_JSON")
            active = [
                runner.Message(run, "sessions", None, CODEX.model_dump(mode="json"))
                for run in ids
            ]
            await runner.Sweep()(agent.queue.harness, active)
            assert shared.is_file()
        (configs[0] / "memories/note").write_text("Shared")
        assert (configs[1] / "memories/note").read_text() == "Shared"
        for config in configs:
            output = (config / "output").read_text()
            assert "[REDACTED:CODEX_AUTH_JSON]" in output
            for value in [*TOKENS.values(), *handles, "new-access-value"]:
                assert value not in output
        for folder in folders:
            with (folder / "events").open("a") as log:
                log.write("new-access-value\n")
                auth = folder / "home/.codex/auth.json"
                log.write(json.loads(auth.read_text())["tokens"]["refresh_token"])
        for run in ids:
            await agent.send(Control(action="stop", session_id=run))
            assert (await agent.next("ended"))["status"] == "stopped"
    assert not any(folder.exists() for folder in folders)
    assert (agent.queue.harness.memory / "note").read_text() == "Shared"
    assert all(handle not in str(logs) for handle in handles)
    assert "new-access-value" not in str(logs)
    assert "[REDACTED:CODEX_AUTH_JSON]" in logs[-1]
    await agent.sweep()
    assert "new-access-value" in shared.read_text()
    monkeypatch.delenv("CODEX_AUTH_JSON")
    await agent.sweep()
    assert not shared.exists()


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (
            {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {}},
            "Codex hook failed",
        ),
        (
            {
                "hook_event_name": "PostModelRequest",
                "status": "failed",
                "error": "Rejected test-key",
            },
            "Rejected [REDACTED:OPENAI_API_KEY]",
        ),
    ],
)
async def test_codex_fails_closed_on_hook_and_request_errors(
    agent: Agent,
    executable: Path,
    logs: list[str],
    event: Event,
    reason: str,
) -> None:
    executable.write_text(f"""#!{sys.executable}
import json, signal, subprocess
from pathlib import Path
config = json.loads((Path.home() / ".codex/hooks.json").read_text())
hook = config["hooks"]["{event["hook_event_name"]}"][0]["hooks"][0]["command"]
subprocess.run(hook, shell=True, input={json.dumps(event).encode()!r}, check=True)
signal.pause()
""")
    async with asyncio.timeout(10):
        await agent.send(CODEX)
    await agent.next("started")
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert result["reason"] == reason
    assert reason in logs[-1]
    assert "test-key" not in logs[-1]


async def test_codex_report_feedback_and_tool_filter(
    agent: Agent, executable: Path, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    executable.write_text(f"""#!{sys.executable}
import json, os, subprocess, sys
from pathlib import Path
assert os.isatty(0) and os.isatty(1)
assert "--dangerously-bypass-approvals-and-sandbox" in sys.argv
assert "exec" not in sys.argv
assert sys.argv[sys.argv.index("--add-dir") + 1] in sys.argv[-1]
home = Path.home()
config = home / ".codex"
assert (home / ".agents/skills").samefile(home.parent / "skills")
assert json.loads((config / "auth.json").read_text())["OPENAI_API_KEY"] == "test-key"
assert "test-key" not in str(sys.argv)
hooks = json.loads((config / "hooks.json").read_text())["hooks"]
def hook(name: str, **args: object) -> dict[str, object]:
    command = hooks[name][0]["hooks"][0]["command"]
    data = json.dumps(dict(hook_event_name=name, **args)).encode()
    return json.loads(subprocess.check_output(command, shell=True, input=data))
hook("UserPromptSubmit", prompt=sys.argv[-1])
response = hook("PostToolUse", tool_name="read_file", tool_response="value=test-key")
assert response == {{"decision":"block", "reason":"value=[REDACTED:OPENAI_API_KEY]"}}
report = home.parent / "report.json"
for content in ("{{", '{{"account":"first"}}', '{{"account":"fixed"}}'):
    report.write_text(content)
    result = hook("Stop", last_assistant_message="Ready to report")
    assert result["decision"] == "block"
    assert "Please submit" in result["reason"] or "Try again" in result["reason"]
""")
    post = httpx2.AsyncClient.post

    async def refuse_first(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json.get("report") == {"account": "first"}:
            return httpx2.Response(
                200,
                json={"refusal": "missing details"},
                request=client.build_request("POST", url),
            )
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", refuse_first)
    second = Workspace(key="library", parent=REPO.key)
    async with asyncio.timeout(15):
        await agent.send(CODEX.model_copy(update={"workspaces": [REPO, second]}))
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {"account": "fixed"}
    assert "Please submit" in logs[-1]
    assert "Try again because missing details" in logs[-1]
    assert "Ready to report" in logs[-1]
    assert "test-key" not in logs[-1]


CLI = shutil.which("codex")


@pytest.fixture
def outside_repository(tmp_path: Path) -> None:
    probe = subprocess.run(["git", "-C", tmp_path, "rev-parse"], capture_output=True)
    if probe.returncode == 0:
        pytest.skip(
            "Codex may run git against the repository that encloses its home; "
            "run pytest with --basetemp outside any git repository"
        )


def use_local_api(executable: Path, endpoint: str) -> None:
    assert CLI
    executable.write_text(
        "#!/bin/sh\n"
        "export HTTPS_PROXY=http://127.0.0.1:1 NO_PROXY=127.0.0.1\n"
        "export CODEX_REFRESH_TOKEN_URL_OVERRIDE="
        f'"${{CODEX_REFRESH_TOKEN_URL_OVERRIDE:-{endpoint}/oauth/token}}"\n'
        f"exec {shlex.quote(CLI)} -c openai_base_url={endpoint} "
        f"-c chatgpt_base_url={endpoint} "
        '-c features.enable_request_compression=false "$@"\n'
    )


@pytest.mark.codex
@pytest.mark.skipif(not CLI, reason="Requires Codex CLI")
@pytest.mark.usefixtures("outside_repository")
@pytest.mark.parametrize("clients", [1, 2])
async def test_native_concurrent_oauth_refresh(
    agent: Agent,
    executable: Path,
    logs: list[str],
    monkeypatch: pytest.MonkeyPatch,
    clients: int,
) -> None:
    claims = {
        "sub": "test",
        "exp": 4102444800,
        "https://api.openai.com/auth": {
            "chatgpt_account_id": TOKENS["account_id"],
            "chatgpt_user_id": "local-user",
            "chatgpt_plan_type": "plus",
        },
    }
    encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    login = LOGIN.replace(CLAIMS, encoded)
    monkeypatch.setenv("CODEX_AUTH_JSON", login)
    fresh = {
        "access_token": "rotated-access",
        "refresh_token": "rotated-refresh",
        "id_token": f"e30.{encoded}.test",
    }
    rotation = Rotation(TOKENS["access_token"], fresh, clients=clients)
    requests: list[str] = []
    replies: list[Reply] = ["Ready."] * clients
    ids = [uuid4() for _ in range(clients)]
    async with (
        responses(
            replies, requests, fresh["access_token"], rotation=rotation
        ) as endpoint,
        asyncio.timeout(45),
        asyncio.TaskGroup() as tasks,
    ):
        use_local_api(executable, endpoint)
        monkeypatch.setattr(codex_login, "TOKEN_URL", f"{endpoint}/oauth/token")
        for run in ids:
            repo = REPO.model_copy(update={"key": run.hex})
            start = CODEX.model_copy(update={"workspaces": [repo]})
            tasks.create_task(agent.send(start, run))
        for _ in ids:
            await agent.next("started")
        for run in ids:
            folder = agent.registry.root / "sessions" / run.hex
            publish(folder / "report.json", '{"account":"Done"}')
        results = [await agent.next("ended") for _ in ids]
    assert rotation.rejected >= clients
    shared = login_file(agent.registry.root, login)
    assert json.loads(shared.read_text())["tokens"] == {**TOKENS, **fresh}
    for secret in [*TOKENS.values(), *fresh.values()]:
        assert secret not in "".join(logs)
    assert rotation.grants == [TOKENS["refresh_token"]]
    for ended in results:
        assert ended["status"] == "succeeded", ended.get("reason")
    assert len(requests) == clients


@pytest.mark.codex
@pytest.mark.skipif(not CLI, reason="Requires Codex CLI")
@pytest.mark.usefixtures("outside_repository")
async def test_native_steer_precedes_work_after_an_unpolled_command(
    agent: Agent, executable: Path, logs: list[str]
) -> None:
    run = uuid4()
    direction = uuid4()
    agent.queue.harness.secrets["PRIVATE"] = "synthetic-epoch-secret"
    workspace = agent.registry.path(REPO.key)
    report = agent.registry.root / "sessions" / run.hex / "report.json"
    requests: list[str] = []
    next_command: asyncio.Future[Command] = asyncio.Future()
    replies: list[Reply] = [
        {
            "cmd": "touch running; while [ ! -f proceed ]; do sleep 0.02; done; "
            'echo "last epoch: $PRIVATE" >&2',
            "yield_time_ms": 100,
        },
        next_command,
        {"cmd": """echo '{"account":"Done"}' > """ + shlex.quote(str(report))},
        "Ready.",
    ]
    async with (
        responses(replies, requests, "test-key") as endpoint,
        asyncio.timeout(30),
        asyncio.TaskGroup() as tasks,
    ):
        use_local_api(executable, endpoint)
        tasks.create_task(agent.send(CODEX, run))
        await agent.next("started")
        while len(requests) < 2 or not (workspace / "running").exists():
            await asyncio.sleep(0.01)
        await agent.send(Steer(session_id=run, text="Use holdout"), direction)
        assert agent.events.empty()
        (workspace / "proceed").touch()
        next_command.set_result({"cmd": "touch superseded"})
        assert (await agent.next("read"))["message_id"] == str(direction)
        assert (await agent.next("ended"))["report"] == {"account": "Done"}
    assert "synthetic-epoch-secret" not in logs[-1]
    assert logs[-1].count("last epoch: [REDACTED:PRIVATE]") == 1
    assert not (workspace / "superseded").exists()
    assert requests[2].count("Direction: Use holdout") == 1


@pytest.mark.parametrize("cut", [0, 7, None])
def test_stop_logs_the_last_message_once_when_the_transcript_lags(
    tmp_path: Path, cut: int | None
) -> None:
    thread = uuid4()
    path = tmp_path / "home/.codex/sessions/thread.jsonl"
    path.parent.mkdir(parents=True)
    before = codex.Hook(
        hook_event_name="PreToolUse", transcript_path=path, session_id=thread
    )
    stop = before.model_copy(
        update={"hook_event_name": "Stop", "last_assistant_message": "Results ✓"}
    )

    def entry(text: str) -> bytes:
        item = {"role": "assistant", "content": [{"type": "output_text", "text": text}]}
        return (json.dumps({"type": "response_item", "payload": item}) + "\n").encode()

    first = entry("Measuring")
    final = entry("Results ✓")
    path.write_bytes(first + final[:cut])
    codex.log_messages(tmp_path, stop)
    expected = "Measuring\nResults ✓\n"
    assert (tmp_path / "events").read_text() == expected
    path.write_bytes(first + final)
    codex.log_messages(tmp_path, before)
    codex.log_messages(tmp_path, stop)
    assert (tmp_path / "events").read_text() == expected
    with path.open("ab") as stream:
        stream.write(final)
    codex.log_messages(tmp_path, stop)
    assert (tmp_path / "events").read_text() == expected + "Results ✓\n"


def test_rejected_patch_logs_the_masked_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helper = tmp_path / "apply_patch"
    helper.write_text("#!/bin/sh\necho 'Could not edit hidden' >&2\nexit 1\n")
    helper.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    result = codex.before_tool(
        tmp_path,
        codex.Hook(
            hook_event_name="PreToolUse",
            tool_name="apply_patch",
            tool_input={"command": "edit hidden"},
        ),
        Redactor({"PRIVATE": "hidden"}),
    )
    assert result == {
        "decision": "block",
        "reason": "Could not edit [REDACTED:PRIVATE]\n",
    }
    assert (tmp_path / "events").read_text().splitlines() == [
        'apply_patch {"command": "edit [REDACTED:PRIVATE]"}',
        "Could not edit [REDACTED:PRIVATE]",
    ]


@pytest.mark.codex
@pytest.mark.skipif(not CLI, reason="Requires Codex CLI")
@pytest.mark.usefixtures("outside_repository")
async def test_native_patch_results_are_filtered(
    agent: Agent, executable: Path, logs: list[str]
) -> None:
    run = uuid4()
    report = agent.registry.root / "sessions" / run.hex / "report.json"
    agent.queue.harness.secrets["PRIVATE"] = "private-name"
    requests: list[str] = []
    replies: list[Reply] = [
        Patch("*** Begin Patch\n*** Delete File: missing-private-name\n*** End Patch"),
        Patch("*** Begin Patch\n*** Add File: private-name\n+created\n*** End Patch"),
        {"cmd": """echo '{"account":"Done"}' > """ + shlex.quote(str(report))},
        "Ready.",
    ]
    async with (
        responses(replies, requests, "test-key") as endpoint,
        asyncio.timeout(30),
    ):
        use_local_api(executable, endpoint)
        await agent.send(CODEX, run)
        await agent.next("started")
        assert (await agent.next("ended"))["report"] == {"account": "Done"}
    assert (agent.registry.path(REPO.key) / "private-name").read_text() == "created\n"
    results = [
        item["output"]
        for item in json.loads(requests[2])
        if item["type"] == "custom_tool_call_output"
    ]
    assert len(results) == 2
    assert "missing-[REDACTED:PRIVATE]" in results[0]
    assert "[REDACTED:PRIVATE]" in results[1]
    assert "private-name" not in str(results)
    assert "private-name" not in logs[-1]
    assert logs[-1].count("missing-[REDACTED:PRIVATE]") >= 2


@pytest.mark.codex
@pytest.mark.skipif(not CLI, reason="Requires Codex CLI")
@pytest.mark.usefixtures("outside_repository")
@pytest.mark.parametrize("park", [False, True])
async def test_native_terminal_with_local_responses_api(
    agent: Agent,
    executable: Path,
    logs: list[str],
    monkeypatch: pytest.MonkeyPatch,
    park: bool,
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    workspace = agent.registry.path(REPO.key)
    if park:
        monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
        monkeypatch.setenv("CODEX_AUTH_JSON", LOGIN)
        agent.registry.checkout(REPO, {})
        project = workspace / ".codex"
        project.mkdir()
        (project / "config.toml").write_text("features.hooks = false\n")
    agent.queue.harness.secrets["PRIVATE"] = "synthetic-hidden-value"
    start, skill = test_runner.with_discovery_skills(
        agent, CODEX, monkeypatch, park=park
    )
    requests: list[str] = []
    replies: list[Reply] = [
        {
            "cmd": 'echo "note $PRIVATE" > notes; touch running; '
            "while [ ! -f proceed ]; do sleep 0.02; done; env",
            "workdir": str(workspace),
        },
        {"cmd": 'echo "$PRIVATE" >&2; exit 23'},
        {"cmd": "cat notes; grep note notes", "workdir": str(workspace)},
        {
            "cmd": """echo '{"kind":"question","text":"Which split?"}' > """
            + shlex.quote(str(folder / "ask.json"))
        },
        "I have measured the split.",
        {"cmd": f'cat "$HOME/.agents/skills/{skill}/SKILL.md"'},
        {
            "cmd": """echo '{"account":"Measured"}' > """
            + shlex.quote(str(folder / "report.json"))
        },
        "My report is ready.",
    ]
    token = TOKENS["access_token"] if park else "test-key"
    async with (
        responses(replies, requests, token) as endpoint,
        asyncio.timeout(30),
        asyncio.TaskGroup() as tasks,
    ):
        use_local_api(executable, endpoint)
        first = tasks.create_task(agent.send(start, run))
        await agent.next("started")
        while not (workspace / "running").exists():
            assert agent.events.empty()
            await asyncio.sleep(0.01)
        settings = tomllib.loads((folder / "home/.codex/config.toml").read_text())
        assert not settings["check_for_update_on_startup"]
        if not park:
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            tasks.create_task(agent.send(Probe(session_id=run), run))
            await asyncio.sleep(0)
            await agent.send(Control(action="interrupt", session_id=run))
            await agent.next("interrupted")
            await agent.send(Resume(session_id=run, input="Keep going"))
            await agent.next("resumed")
        direction = uuid4()
        await agent.send(Steer(session_id=run, text="Use holdout"), direction)
        assert agent.events.empty()
        (workspace / "proceed").touch()
        assert (await agent.next("read"))["message_id"] == str(direction)
        asked = await agent.next("question")
        assert asked["text"] == "Which split?"
        assert (workspace / "notes").read_text() == "note synthetic-hidden-value\n"
        terminal = await test_runner.attached_output(
            agent, run, "OpenAI Codex", monkeypatch
        )
        assert "OpenAI Codex" in terminal
        assert "synthetic-hidden-value" not in terminal
        if park:
            while runner.LocalRuntime(folder).running():
                await asyncio.sleep(0.02)
        await agent.send(Resume(session_id=run, input="July"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["report"] == {"account": "Measured"}
    assert not replies
    login = {"CODEX_AUTH_JSON": LOGIN} if park else {"OPENAI_API_KEY": "test-key"}
    secrets = agent.queue.harness.secrets | login | {"LUML_API_KEY": "work_test"}
    for name, value in secrets.items():
        assert value not in "".join(requests)
        assert value not in logs[-1]
        assert f"{name}=[REDACTED:{name}]" in requests[1]
        assert logs[-1].count(f"{name}=[REDACTED:{name}]") == 1
    assert "Direction: Use holdout" in requests[1]
    if not park:
        assert "Keep going" in requests[1]
    assert "exited with code 23" in requests[2]
    assert requests[3].count("note [REDACTED:PRIVATE]") >= 2
    assert requests[4].count("July") == 1
    assert "cat notes" in requests[4]
    assert "Please submit" in requests[5]
    test_runner.assert_skill_discovery(folder, skill, requests)
    assert "I have measured the split." in logs[-1]
    assert "My report is ready." in logs[-1]
    assert logs[-1].count("Checkouts:") == 1
    assert not folder.exists()


def test_resume_reuses_the_original_workspace_directories(tmp_path: Path) -> None:
    thread = uuid4()
    sessions = tmp_path / "home/.codex/sessions/2026/12/21"
    sessions.mkdir(parents=True)
    (sessions / f"rollout-{thread}.jsonl").write_text("{}")
    workspaces = [tmp_path / "first", tmp_path / "second"]
    (workspaces[0] / ".codex").mkdir(parents=True)
    workspaces[1].mkdir()

    def command() -> list[str]:
        return codex.command(
            tmp_path,
            workspaces,
            tmp_path / "memory",
            {},
            login={"OPENAI_API_KEY": "test-key"},
            binary="/bin/true",
        )

    initial = command()
    assert initial.count("--add-dir") == 2
    (tmp_path / "thread").write_text(str(thread))
    resumed = command()
    assert resumed[-2:] == ["resume", str(thread)]
    assert "--add-dir" not in resumed
    assert resumed[resumed.index("--cd") + 1] == str(tmp_path)
