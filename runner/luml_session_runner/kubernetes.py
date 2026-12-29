import asyncio
import json
import os
import re
import signal
import ssl
import sys
import threading
import time
import tty
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from ipaddress import ip_address
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx2
from pydantic import Field, TypeAdapter
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as sync_connect
from websockets.typing import Subprotocol

from luml_runner_protocol import SESSION_IMAGE, ImageReference
from luml_session_runner.containers import (
    CLIENT,
    SESSION,
    ContainerRuntime,
    ImageSelection,
    RuntimeStatusError,
    checked_version,
    image_lock,
    owned_sessions,
    version_command,
)
from luml_session_runner.files import publish, read_session_file
from luml_session_runner.local import kill_workers, supervise
from luml_session_runner.redaction import Redactor

if TYPE_CHECKING:
    from luml_session_runner.terminal import TerminalConnection

SERVICE_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
PROTOCOL = Subprotocol("v5.channel.k8s.io")
DNS_LABEL = r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?"
DNS_SUBDOMAIN = re.compile(rf"{DNS_LABEL}(?:\.{DNS_LABEL})*")
STARTED = "started"
launch_probe = threading.Lock()
type Pod = dict[str, Any]


def connection() -> tuple[str, ssl.SSLContext, dict[str, str]]:
    host = ip_address(os.getenv("KUBERNETES_SERVICE_HOST", ""))
    port = int(
        os.getenv(
            "KUBERNETES_SERVICE_PORT_HTTPS", os.getenv("KUBERNETES_SERVICE_PORT", "443")
        )
    )
    namespace = (SERVICE_ACCOUNT / "namespace").read_text().strip()
    if not 0 < port <= 65535 or not re.fullmatch(DNS_LABEL, namespace):
        raise ValueError("Invalid Kubernetes service address or namespace")
    address = f"[{host}]" if host.version == 6 else str(host)
    context = ssl.create_default_context(cafile=SERVICE_ACCOUNT / "ca.crt")
    # Projected service account tokens rotate while the client is running.
    token = (SERVICE_ACCOUNT / "token").read_text().strip()
    if not token:
        raise ValueError("Missing Kubernetes service account token")
    return (
        f"{address}:{port}/api/v1/namespaces/{namespace}/pods",
        context,
        {"Authorization": f"Bearer {token}"},
    )


def request(
    method: str,
    path: str = "",
    *,
    params: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
    missing_ok: bool = False,
) -> httpx2.Response:
    endpoint, context, headers = connection()
    with httpx2.Client(verify=context, trust_env=False) as client:
        try:
            response = client.request(
                method,
                f"https://{endpoint}{path}",
                params=params,
                json=body,
                headers=headers,
            )
        except httpx2.TransportError:
            raise OSError("Kubernetes API unavailable") from None
    if not response.is_success and not (missing_ok and response.status_code == 404):
        code = response.status_code
        raise StatusError(f"Kubernetes {method} failed (HTTP {code})", code)
    return response


class StatusError(RuntimeStatusError):
    pass


class PodWaitStoppedError(ValueError):
    pass


class PodStartError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"Kubernetes pod failed to start ({reason})")
        self.reason = reason


def group_request(
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
    patch: dict[str, object] | None = None,
    missing_ok: bool = False,
) -> httpx2.Response:
    """A request under /apis/<path>, in the client's namespace."""
    endpoint, context, headers = connection()
    server, _, namespace = endpoint.removesuffix("/pods").partition("/api/v1/")
    group, version, resource = path.split("/", 2)
    url = f"https://{server}/apis/{group}/{version}/{namespace}/{resource}"
    if patch is not None:
        headers["Content-Type"] = "application/strategic-merge-patch+json"
    with httpx2.Client(verify=context, trust_env=False) as client:
        try:
            response = client.request(
                method,
                url,
                params=params,
                content=None if patch is None else json.dumps(patch),
                json=body,
                headers=headers,
            )
        except httpx2.TransportError:
            raise OSError("Kubernetes API unavailable") from None
    if not response.is_success and not (missing_ok and response.status_code == 404):
        code = response.status_code
        kind = resource.partition("/")[0].removesuffix("s").capitalize()
        raise StatusError(
            f"Kubernetes {method} of the {kind} failed (HTTP {code})", code
        )
    return response


def deployment_request(
    method: str, name: str, *, patch: dict[str, object] | None = None
) -> httpx2.Response:
    return group_request(method, f"apps/v1/deployments/{name}", patch=patch)


def jobs_request(
    method: str,
    name: str = "",
    *,
    params: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
    missing_ok: bool = False,
) -> httpx2.Response:
    path = f"batch/v1/jobs/{name}" if name else "batch/v1/jobs"
    return group_request(method, path, params=params, body=body, missing_ok=missing_ok)


def container_status(pod: Pod) -> dict[str, Any]:
    for status in pod.get("status", {}).get("containerStatuses", []):
        if status["name"] == "session":
            return status
    return {}


def pinned_image(image: str, pod: Pod) -> str | None:
    if "@sha256:" in image:
        return image
    digest = re.search(
        r"@sha256:[0-9a-f]{64}$", container_status(pod).get("imageID", "")
    )
    if not digest:
        return None
    name, _, tag = image.rpartition(":")
    # A colon before the last slash belongs to a registry port, not a tag.
    return (name if name and "/" not in tag else image) + digest[0]


def check_status(payload: bytes) -> None:
    # Channel 3 carries a Kubernetes Status, whose diagnostic can quote the command.
    try:
        status = json.loads(payload)
    except ValueError:
        raise ValueError("Invalid Kubernetes stream status") from None
    match status:
        case {"status": "Success"}:
            return
        case {"details": {"causes": list(causes)}}:
            for cause in causes:
                match cause:
                    case {"reason": "ExitCode", "message": str(code)} if (
                        code.isdecimal()
                    ):
                        raise ValueError(
                            f"Kubernetes command exited with status {code}"
                        )
    raise ValueError("Kubernetes stream failed")


def configured_image() -> str:
    image = os.getenv("LUML_RUNNER_SESSION_IMAGE", SESSION_IMAGE)
    return TypeAdapter(ImageReference).validate_python(image)


class Images(ImageSelection[ImageReference]):
    image: ImageReference = Field(default_factory=configured_image)
    # The deployment's image at the last start: a change there is the operator's.
    configured: ImageReference | None = None

    @classmethod
    def install(
        cls,
        root: Path,
        check_id: UUID,
        target: str,
        harness: str,
        *,
        configured: bool = False,
    ) -> None:
        # The probe pulls the reference again, so the same target means a refresh.
        probe = KubernetesRuntime(root / "sessions" / check_id.hex)
        candidate, verified = probe.check_image(target, harness)
        with launch_probe, image_lock:
            images = cls.load(root)
            if configured:
                images.configured = target
            if images.image == target and images.current == candidate:
                if configured:
                    images.save(root)
                return
            images.current = images.current or images.image
            images.select(
                root, target, candidate, verified, None if configured else check_id
            )

    @classmethod
    def follow_machine(cls, root: Path, check_id: UUID, harness: str) -> bool:
        configured = configured_image()
        with image_lock:
            images = cls.load(root)
            previous = images.configured
            if previous == configured:
                return False
            if previous is None:
                images.configured = configured
                images.save(root)
                return False
        cls.install(root, check_id, configured, harness, configured=True)
        return True

    @classmethod
    def probe(cls, root: Path, check_id: UUID, harness: str) -> tuple[str, str]:
        with image_lock:
            images = cls.load(root)
            image = images.current or images.image
        probe = KubernetesRuntime(root / "sessions" / check_id.hex)
        return probe.check_image(image, harness)[1]

    @classmethod
    def verify_current(cls, root: Path, check_id: UUID, harness: str) -> None:
        with image_lock:
            images = cls.load(root)
            if images.verified and images.verified[0] == harness:
                return
            image = images.current or images.image
        probe = KubernetesRuntime(root / "sessions" / check_id.hex)
        pin, verified = probe.check_image(image, harness)
        with image_lock:
            images = cls.load(root)
            if (images.current or images.image) == image:
                images.current = pin
                images.verified = verified
                images.save(root)


class KubernetesRuntime(ContainerRuntime):
    images: type[Images] = Images
    stop_requested: threading.Event | None = None

    @property
    def name(self) -> str:
        return f"luml-{self.labels[CLIENT][:16]}-{self.folder.name}"

    @staticmethod
    def collect_images(root: Path, *, refresh: bool = False) -> None:
        # The cluster owns image garbage collection. Only forget our session pins.
        with image_lock:
            images = Images.load(root)
            for previous in list(images.retired):
                if not images.in_use(root, previous):
                    del images.retired[previous]
                    images.save(root)

    @staticmethod
    def sessions(agent_id: UUID) -> set[str]:
        selector = f"{CLIENT}={agent_id.hex},{SESSION}"
        pods = request("GET", params={"labelSelector": selector}).json()
        return owned_sessions(
            agent_id.hex, (pod["metadata"].get("labels") or {} for pod in pods["items"])
        )

    def inspect(self) -> Pod | None:
        response = request("GET", f"/{self.name}", missing_ok=True)
        if response.status_code == 404:
            return None
        pod = response.json()
        labels = pod["metadata"].get("labels") or {}
        if not self.labels.items() <= labels.items():
            return None
        return pod

    def create(self, container: dict[str, object], *, probe: bool = False) -> Pod:
        account = os.getenv("LUML_RUNNER_SERVICE_ACCOUNT", "")
        if len(account) > 253 or not DNS_SUBDOMAIN.fullmatch(account):
            raise ValueError("Kubernetes requires LUML_RUNNER_SERVICE_ACCOUNT")
        container.update(
            name="session",
            securityContext={
                "allowPrivilegeEscalation": False,
                "capabilities": {"drop": ["ALL"]},
            },
        )
        spec: dict[str, object] = {
            "serviceAccountName": account,
            "automountServiceAccountToken": False,
            "enableServiceLinks": False,
            "restartPolicy": "Never",
            "terminationGracePeriodSeconds": 1,
            "securityContext": {
                "runAsNonRoot": True,
                "seccompProfile": {"type": "RuntimeDefault"},
                "fsGroupChangePolicy": "OnRootMismatch",
            },
            "containers": [container],
        }
        if probe:
            spec["activeDeadlineSeconds"] = 300
        else:
            claim = os.getenv("LUML_RUNNER_VOLUME", "")
            if len(claim) > 253 or not DNS_SUBDOMAIN.fullmatch(claim):
                raise ValueError("Kubernetes requires a PVC name in LUML_RUNNER_VOLUME")
            spec["volumes"] = [
                {"name": "data", "persistentVolumeClaim": {"claimName": claim}}
            ]
        return request(
            "POST",
            body={
                "apiVersion": "v1",
                "kind": "Pod",
                "metadata": {"name": self.name, "labels": self.labels},
                "spec": spec,
            },
        ).json()

    def wait(self, pod: Pod, *, probe: bool = False, started: bool = False) -> Pod:
        uid = pod["metadata"]["uid"]
        deadline = time.monotonic() + 300
        while True:
            self.check_stopped()
            phase = pod.get("status", {}).get("phase")
            # A running pod may still lack the session process that signals reach.
            ready = not started or (self.folder / STARTED).exists()
            if phase in ("Succeeded", "Failed") or (
                phase == "Running" and not probe and ready
            ):
                return pod
            state = container_status(pod).get("state", {})
            reason = state.get("waiting", {}).get("reason")
            if reason in (
                "ErrImagePull",
                "ImagePullBackOff",
                "InvalidImageName",
                "CreateContainerConfigError",
                "CreateContainerError",
                "RunContainerError",
            ):
                raise PodStartError(reason)
            if time.monotonic() >= deadline:
                raise ValueError("Timed out waiting for Kubernetes pod")
            time.sleep(0.25)
            current = self.probe_read(self.inspect) if probe else self.inspect()
            if not current or current["metadata"]["uid"] != uid:
                raise ValueError("Kubernetes pod was lost")
            pod = current

    def running(self) -> bool:
        if time.monotonic() < self.next_check and not (self.folder / "exit").exists():
            return True
        pod = self.inspect()
        if not pod:
            return False
        pod = self.wait(pod)
        if pod["status"]["phase"] == "Running":
            self.next_check = time.monotonic() + 1
            return True
        return False

    def check_stopped(self) -> None:
        if self.stop_requested is not None and self.stop_requested.is_set():
            raise PodWaitStoppedError("Session stopped during pod startup")

    def session_image(self, root: Path) -> tuple[str, bool]:
        # Serialize cold probes without blocking cleanup of unrelated sessions.
        while not launch_probe.acquire(timeout=0.25):
            self.check_stopped()
        try:
            self.check_stopped()
            with image_lock:
                images = Images.load(root)
                image = images.for_session(self.folder.name)
                if not self.harness or not (
                    (images.current is None and image != SESSION_IMAGE)
                    or (image == images.current and images.needs_check(self.harness))
                ):
                    return image, images.current is None
            probe = KubernetesRuntime(root / "sessions" / uuid4().hex)
            probe.stop_requested = self.stop_requested
            pin, verified = probe.check_image(image, self.harness)
            with image_lock:
                images = Images.load(root)
                if (images.current or images.image) == image:
                    images.current = pin
                    images.verified = verified
                    images.save(root)
                return images.for_session(self.folder.name), False
        finally:
            launch_probe.release()

    def start(self, cwd: Path, command: list[str]) -> None:
        env = self.base_environment()
        mounts = [
            {
                "name": "data",
                "mountPath": str(path),
                "subPath": subpath,
                "readOnly": readonly,
            }
            for path, subpath, readonly in self.mount_paths()
        ]
        if existing := self.inspect():
            if self.wait(existing, started=True)["status"]["phase"] == "Running":
                return
            raise ValueError("Kubernetes pod already exited")
        root = self.folder.parents[1]
        image, needs_pin = self.session_image(root)
        self.check_stopped()
        # Keep secrets and literal shell arguments out of the API and kubelet expansion.
        publish(self.folder / "launch.json", json.dumps([self.environment, command]))
        (self.folder / STARTED).unlink(missing_ok=True)
        pod = self.create(
            {
                "image": image,
                "workingDir": str(cwd),
                "command": [
                    sys.executable,
                    "-I",
                    "-m",
                    "luml_session_runner.kubernetes",
                    str(self.folder),
                ],
                "env": [{"name": key, "value": value} for key, value in env.items()],
                "stdin": True,
                "tty": True,
                "volumeMounts": mounts,
            }
        )
        pod = self.wait(pod, started=True)
        if pod["status"]["phase"] == "Failed" and not (self.folder / "exit").exists():
            raise ValueError("Kubernetes pod failed to start")
        if needs_pin and (pin := pinned_image(image, pod)):
            with image_lock:
                images = Images.load(root)
                if images.current is None:
                    images.current = pin
                    images.save(root)
        self.next_check = time.monotonic() + 1
        self.started = f"pod {self.name} from image {image}"

    def probe_read[T](self, read: Callable[[], T]) -> T:
        for delay in (0.25, 0.5):
            self.check_stopped()
            try:
                return read()
            except (OSError, StatusError) as error:
                if (
                    isinstance(error, StatusError)
                    and error.status < 500
                    and error.status not in (408, 429)
                ):
                    raise
                time.sleep(delay)
        self.check_stopped()
        return read()

    def probe_output(self, lines: int) -> str:
        return self.probe_read(
            lambda: (
                request(
                    "GET",
                    f"/{self.name}/log",
                    params={"container": "session", "tailLines": str(lines)},
                ).text
            )
        )

    def check_image(self, image: str, harness: str) -> tuple[str, tuple[str, str]]:
        if existing := self.probe_read(self.inspect):
            self.remove(existing)
        pod = self.create(
            {
                "image": image,
                "imagePullPolicy": "Always",
                "command": version_command(harness, "kubernetes"),
                "env": [{"name": "HOME", "value": "/var/tmp"}],
            },
            probe=True,
        )
        try:
            pod = self.wait(pod, probe=True)
            status = container_status(pod)
            if (
                pod["status"]["phase"] != "Succeeded"
                or status.get("state", {}).get("terminated", {}).get("exitCode") != 0
            ):
                raise ValueError("Harness version check failed")
            verified = checked_version(harness, self.probe_output(2).strip())
            pin = pinned_image(image, pod)
            if not pin:
                raise ValueError("Could not identify the session image digest")
            return pin, verified
        finally:
            self.remove(pod)

    def check_client(self, image: str) -> tuple[bool, str, str | None]:
        """Run a client image's own entrypoint with --check, pulled again.

        Returns success, output and the image pinned to the digest that ran.
        """
        if existing := self.probe_read(self.inspect):
            self.remove(existing)
        pod = self.create(
            {"image": image, "imagePullPolicy": "Always", "args": ["--check"]},
            probe=True,
        )
        try:
            pod = self.wait(pod, probe=True)
            status = container_status(pod)
            passed = (
                pod["status"]["phase"] == "Succeeded"
                and status.get("state", {}).get("terminated", {}).get("exitCode") == 0
            )
            return passed, self.probe_output(20), pinned_image(image, pod)
        finally:
            self.remove(pod)

    def remove(self, pod: Pod) -> None:
        uid = pod["metadata"]["uid"]
        request(
            "DELETE",
            f"/{self.name}",
            body={"gracePeriodSeconds": 1, "preconditions": {"uid": uid}},
            missing_ok=True,
        )
        deadline = time.monotonic() + 30
        while current := self.inspect():
            if current["metadata"]["uid"] != uid:
                return
            if time.monotonic() >= deadline:
                raise OSError("Kubernetes pod removal is still pending")
            time.sleep(0.1)

    async def stop(self) -> None:
        self.next_check = 0
        if pod := await asyncio.to_thread(self.inspect):
            await asyncio.to_thread(self.remove, pod)

    def stream_endpoint(
        self, action: str, params: dict[str, str | list[str]]
    ) -> tuple[str, ssl.SSLContext, dict[str, str]]:
        pod = self.inspect()
        if not pod or pod["status"]["phase"] != "Running":
            raise ValueError("Kubernetes pod is not running")
        spec = pod["spec"]
        if spec.get("hostPID") or spec.get("shareProcessNamespace"):
            raise ValueError("Kubernetes session requires a private PID namespace")
        endpoint, context, headers = connection()
        query = urlencode(
            {"container": "session", "stdout": "true", **params}, doseq=True
        )
        return f"wss://{endpoint}/{self.name}/{action}?{query}", context, headers

    def execute(self, command: list[str]) -> bytes:
        uri, context, headers = self.stream_endpoint(
            "exec", {"command": command, "stderr": "true"}
        )
        output = bytearray()
        try:
            with sync_connect(
                uri,
                ssl=context,
                additional_headers=headers,
                proxy=None,
                compression=None,
                subprotocols=[PROTOCOL],
            ) as socket:
                while True:
                    data = socket.recv(timeout=30)
                    if not isinstance(data, bytes) or len(data) < 2:
                        continue
                    if data[0] in (1, 2):
                        output.extend(data[1:])
                    elif data[0] == 3:
                        check_status(data[1:])
                        return bytes(output)
        except WebSocketException, OSError:
            raise ValueError("Kubernetes command failed") from None

    async def send_signal(self, action: signal.Signals) -> None:
        # In the pod's private PID namespace -1 reaches every worker except PID 1
        # (the terminal supervisor) and the signaling process itself.
        await asyncio.to_thread(
            self.execute, ["/bin/kill", f"-{action.name[3:]}", "--", "-1"]
        )

    @asynccontextmanager
    async def attach(self, *, readonly: bool) -> AsyncGenerator[TerminalConnection]:
        uri, context, headers = await asyncio.to_thread(
            self.stream_endpoint,
            "attach",
            {"stdin": str(not readonly).lower(), "tty": "true"},
        )
        async with connect(
            uri,
            ssl=context,
            additional_headers=headers,
            proxy=None,
            compression=None,
            subprotocols=[PROTOCOL],
        ) as socket:

            async def write(data: bytes) -> None:
                if not readonly:
                    await socket.send(b"\x00" + data)

            async def resize(columns: int, rows: int) -> None:
                size = {"Width": columns, "Height": rows}
                await socket.send(b"\x04" + json.dumps(size).encode())

            async def output() -> AsyncIterator[bytes]:
                async for data in socket:
                    if not isinstance(data, bytes) or len(data) < 2:
                        continue
                    if data[0] == 1:
                        yield data[1:]
                    elif data[0] == 3:
                        check_status(data[1:])
                        return

            yield output(), write, resize


def end_on_deletion(signum: int, frame: FrameType | None) -> None:
    # As PID 1 the supervisor ignores SIGTERM by default, so a pod deletion would
    # end in a SIGKILL and mark even a finished session's pod as failed.
    # The supervisor may already be reaping the workers when the signal arrives.
    with suppress(ChildProcessError):
        kill_workers()
    os._exit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, end_on_deletion)
    folder = Path(sys.argv[1])
    launch = folder / "launch.json"
    environment, command = json.loads(read_session_file(launch))
    launch.unlink()
    os.environ.update(environment)
    tty.setraw(sys.stdin)
    supervise(
        folder, command, masks=Redactor.from_session(folder), started=folder / STARTED
    )
