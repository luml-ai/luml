import json
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import pytest

from luml_session_runner import docker

pytestmark = pytest.mark.docker
REPOSITORY = Path(__file__).parents[2]
PAIRED = "2026-10-10T12:00:00Z"
# A client image whose check passes but whose client never starts.
BROKEN_START = (
    'case " $* " in *" --check "*) exec luml-session-client --check ;; '
    "*) echo broken start; exit 3 ;; esac"
)
PROVING_SECONDS = 15
# A client image whose client pairs, then exits before its proving time ends.
CRASH_WHILE_PROVING = (
    'case " $* " in *" --check "*) exec luml-session-client --check ;; esac; '
    "luml-session-client --data-dir /data "
    '--capabilities "$(cat /app/capabilities.json)" "$@" & '
    "sleep 6; echo crashed while proving; exit 9"
)


@dataclass
class Platform:
    """The platform calls the client makes, enough for one agent."""

    agent_id: str = field(default_factory=lambda: uuid4().hex)
    lock: threading.Lock = field(default_factory=threading.Lock)
    declarations: list[dict[str, object]] = field(default_factory=list)
    reports: list[dict[str, object]] = field(default_factory=list)
    messages: list[dict[str, object]] = field(default_factory=list)
    outcomes: dict[str, dict[str, object]] = field(default_factory=dict)

    def answer(self, method: str, path: str, body: object) -> tuple[int, object]:
        with self.lock:
            if path == "/pct/v1/pair":
                assert isinstance(body, dict)
                self.declarations.append(body)
                return 200, {"id": self.agent_id}
            if path == "/pct/v1/setup":
                return 200, {"paired_at": PAIRED}
            if path == "/pct/v1/poll":
                return 200, [m for m in self.messages if m["id"] not in self.outcomes]
            if path.startswith("/pct/v1/messages/") and path.endswith("/confirm"):
                assert isinstance(body, dict)
                self.outcomes.setdefault(path.split("/")[4], body)
                return 204, None
            if path == "/v1/pe/runner/client-image":
                assert isinstance(body, dict)
                self.reports.append(body)
            return 204, None

    def send(self, image: str) -> str:
        message_id = str(uuid4())
        content = {"image": image, "paired_at": PAIRED}
        with self.lock:
            self.messages.append(
                {
                    "id": message_id,
                    "type": "client_image",
                    "key": "client_image",
                    "content": content,
                }
            )
        return message_id


def serve(platform: Platform) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def respond(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            status, body = platform.answer(
                self.command, self.path, json.loads(raw) if raw else None
            )
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = respond  # noqa: N815

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, text=True, check=True
    ).stdout.strip()


def until[T](check: Callable[[], T | None], seconds: float = 120) -> T:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if (found := check()) is not None:
            return found
        time.sleep(0.5)
    pytest.fail("Timed out waiting for the client")


@dataclass(frozen=True)
class Images:
    previous: str
    working: str
    broken: str
    crashing: str


@pytest.fixture(scope="module")
def images() -> Iterator[Images]:
    if not shutil.which("docker") or not Path(docker.SOCKET).is_socket():
        pytest.skip("Docker is not installed")
    name = f"luml-test-client-{uuid4().hex[:12]}"
    built = Images(
        f"{name}:previous", f"{name}:working", f"{name}:broken", f"{name}:crashing"
    )
    try:
        subprocess.run(
            ["docker", "build", "-q", "-f", "runner/Dockerfile", "--target"]
            + ["client", "-t", built.previous, "."],
            cwd=REPOSITORY,
            capture_output=True,
            check=True,
            timeout=1800,
        )
        run(
            "build", "-q", "-t", built.working, "-",
            stdin=f"FROM {built.previous}\nLABEL ai.luml.test=working\n",
        )  # fmt: skip
        entrypoint = json.dumps(
            ["/usr/bin/tini", "--", "/bin/sh", "-c", BROKEN_START, "luml-prisma"]
        )
        run(
            "build", "-q", "-t", built.broken, "-",
            stdin=f"FROM {built.previous}\nENTRYPOINT {entrypoint}\n",
        )  # fmt: skip
        entrypoint = json.dumps(
            ["/usr/bin/tini", "--", "/bin/sh", "-c", CRASH_WHILE_PROVING, "luml-prisma"]
        )
        run(
            "build", "-q", "-t", built.crashing, "-",
            stdin=f"FROM {built.previous}\nENTRYPOINT {entrypoint}\n",
        )  # fmt: skip
        yield built
    finally:
        # By tag only: removing by ID would also untag an image the test did not
        # build, such as a client image the build reproduced exactly.
        for image in (built.working, built.broken, built.crashing, built.previous):
            subprocess.run(["docker", "image", "rm", image], capture_output=True)


@dataclass
class Client:
    platform: Platform
    slot: str
    label: str
    container: str = ""

    def inspect(self, name: str) -> dict[str, object] | None:
        found = subprocess.run(
            ["docker", "container", "inspect", name], capture_output=True, text=True
        )
        return json.loads(found.stdout)[0] if found.returncode == 0 else None


@pytest.fixture
def client(images: Images) -> Iterator[Client]:
    platform = Platform()
    server = serve(platform)
    test = uuid4().hex[:12]
    volume = f"luml-test-{test}"
    started = Client(platform, f"luml-test-{test}-client", f"ai.luml.test={test}")
    socket = Path(docker.SOCKET)
    try:
        # The session image pins land on the throwaway image, not a real one.
        root = f"/data/{platform.agent_id}"
        selection = json.dumps({"image": images.previous})
        seed = (
            f"import os; os.makedirs('{root}', mode=0o700); "
            f"open('{root}/images.json', 'w').write({selection!r})"
        )
        run(
            "run", "--rm", "--mount", f"type=volume,source={volume},target=/data",
            "--entrypoint", "python", images.previous, "-c", seed,
        )  # fmt: skip
        started.container = run(
            "run", "--detach", "--restart", "unless-stopped",
            "--name", started.slot, "--label", started.label, "--network", "host",
            "--group-add", str(socket.stat().st_gid),
            "--mount", f"type=bind,source={socket},target={socket}",
            "--mount", f"type=volume,source={volume},target=/data",
            "--env", f"LUML_RUNNER_VOLUME={volume}",
            "--env", f"LUML_RUNNER_CONTAINER={started.slot}",
            "--env", "LUML_PRISMA_PAIRING_KEY=pair_test",
            "--env", "LUML_RUNNER_CLIENT_UPDATE_SECONDS=60",
            "--env", f"LUML_RUNNER_CLIENT_PROVING_SECONDS={PROVING_SECONDS}",
            images.previous, "--harness-name", "mock", "--poll-interval", "1",
            "--platform-url", f"http://127.0.0.1:{server.server_address[1]}",
        )  # fmt: skip
        yield started
    finally:
        server.shutdown()
        owned = run("ps", "-aq", "--filter", f"label={started.label}").split()
        probes = run(
            "ps", "-aq", "--filter",
            f"label=ai.luml.prisma.client={platform.agent_id}",
        ).split()  # fmt: skip
        if owned or probes:
            subprocess.run(["docker", "rm", "-f", *owned, *probes], capture_output=True)
        subprocess.run(["docker", "volume", "rm", volume], capture_output=True)
        # The session image pins this test's client added, by their tags.
        pins = run(
            "images", "--format", "{{.Repository}}:{{.Tag}}", docker.IMAGE_PINS
        ).split()
        mine = [pin for pin in pins if f":{platform.agent_id}-" in pin]
        if mine:
            subprocess.run(["docker", "image", "rm", *mine], capture_output=True)


def reported(client: Client, image: str) -> dict[str, object] | None:
    with client.platform.lock:
        return next(
            (r for r in reversed(client.platform.reports) if r["image"] == image),
            None,
        )


def outcome(client: Client, message_id: str) -> dict[str, object] | None:
    with client.platform.lock:
        return client.platform.outcomes.get(message_id)


def test_a_real_handover_to_a_working_image(images: Images, client: Client) -> None:
    until(lambda: reported(client, images.previous))
    [declaration] = client.platform.declarations
    capabilities = declaration["capabilities"]
    assert isinstance(capabilities, dict)
    assert capabilities["client_image"] == {"version": 1}
    message = client.platform.send(images.working)
    assert until(lambda: outcome(client, message)) == {"status": "done"}
    report = until(lambda: reported(client, images.working))
    working = run("image", "inspect", "-f", "{{.Id}}", images.working)
    assert report["image_id"] == working
    current = client.inspect(client.slot)
    assert current
    assert current["Id"] != client.container
    assert current["Image"] == working
    assert client.inspect(client.container) is None
    assert client.inspect(f"{client.slot}-previous") is None
    config = current["HostConfig"]
    assert isinstance(config, dict)
    assert config["RestartPolicy"]["Name"] == "unless-stopped"
    assert config["NetworkMode"] == "host"


def test_a_failed_start_leaves_the_previous_client_running(
    images: Images, client: Client
) -> None:
    until(lambda: reported(client, images.previous))
    message = client.platform.send(images.broken)
    result = until(lambda: outcome(client, message))
    assert result["status"] == "failed"
    reason = str(result["reason"])
    assert reason.startswith("The new client kept exiting."), reason
    assert "broken start" in reason
    current = client.inspect(client.slot)
    assert current
    assert current["Id"] == client.container
    state = current["State"]
    assert isinstance(state, dict)
    assert state["Running"]
    assert client.inspect(f"{client.slot}-previous") is None
    owned = run("ps", "-aq", "--filter", f"label={client.label}").split()
    assert len(owned) == 1
    # The previous client keeps answering the platform.
    declarations = len(client.platform.declarations)
    assert declarations >= 2


def test_a_client_that_crashes_while_proving_leaves_the_previous_one(
    images: Images, client: Client
) -> None:
    until(lambda: reported(client, images.previous))
    message = client.platform.send(images.crashing)
    result = until(lambda: outcome(client, message))
    assert result["status"] == "failed"
    reason = str(result["reason"])
    assert reason.startswith("The new client kept exiting."), reason
    assert "crashed while proving" in reason
    # It paired before it crashed: the previous client, the new one, the previous.
    assert len(client.platform.declarations) >= 3
    current = client.inspect(client.slot)
    assert current
    assert current["Id"] == client.container
    state = current["State"]
    assert isinstance(state, dict)
    assert state["Running"]
    owned = run("ps", "-aq", "--filter", f"label={client.label}").split()
    assert len(owned) == 1
