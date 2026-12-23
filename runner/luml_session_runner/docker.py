import asyncio
import json
import logging
import os
import re
import signal
import sys
import time
import tty
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID, uuid4

import httpx2
from pydantic import Field, TypeAdapter
from websockets.asyncio.client import unix_connect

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
from luml_session_runner.local import supervise
from luml_session_runner.redaction import Redactor

if TYPE_CHECKING:
    from luml_session_runner.terminal import TerminalConnection

SOCKET = "/var/run/docker.sock"
API = "localhost/v1.45"
# The first version that says where an image came from (its Identity).
IDENTITY_API = "localhost/v1.53"
IMAGE_PINS = "localhost/luml-prisma-session"
type ImageId = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
_image_id = TypeAdapter(ImageId)


def enabled() -> bool:
    runtime = os.getenv("LUML_RUNNER_RUNTIME", "local")
    if runtime not in ("docker", "local"):
        raise ValueError("Unsupported runner runtime")
    return runtime == "docker"


def request(
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    body: dict[str, object] | None = None,
    allowed: tuple[int, ...] = (),
    timeout: float = 5,
    api: str = API,
) -> httpx2.Response:
    transport = httpx2.HTTPTransport(uds=SOCKET, trust_env=False)
    with httpx2.Client(transport=transport, trust_env=False) as client:
        try:
            response = client.request(
                method,
                f"http://{api}/{path}",
                params=params,
                json=body,
                timeout=timeout,
            )
        except httpx2.TransportError:
            raise OSError("Docker engine unavailable") from None
    if not response.is_success and response.status_code not in allowed:
        # The daemon's diagnostic can include the command or its environment.
        raise RuntimeStatusError(
            f"Docker {method} {path} failed (HTTP {response.status_code})",
            response.status_code,
        )
    return response


class StartError(ValueError):
    """Docker could not start a container of the image."""


def local_images() -> set[str] | None:
    try:
        return {str(image["Id"]) for image in request("GET", "images/json").json()}
    except OSError, ValueError, KeyError, TypeError:
        return None


def inspect_image(reference: str, *, origin: bool = False) -> dict[str, Any]:
    path = f"images/{reference}/json"
    response = None
    if origin:
        response = request("GET", path, api=IDENTITY_API, allowed=(400,))
    if response is None or response.status_code == 400:
        # An older engine refuses the newer version; the image may still be valid.
        response = request("GET", path)
    image = response.json()
    if not isinstance(image, dict):
        raise TypeError
    return image


def full_repository(name: str) -> str:
    domain, _, rest = name.partition("/")
    if not rest or ("." not in domain and ":" not in domain and domain != "localhost"):
        name = f"docker.io/{name}"
    if name.count("/") == 1 and name.startswith("docker.io/"):
        name = f"docker.io/library/{name.removeprefix('docker.io/')}"
    return name


def registry_copy(image: dict[str, Any], repository: str) -> bool:
    """Whether the image on the machine came from the repository's registry."""
    identity = image.get("Identity") or {}
    if identity:
        sources = {
            full_repository(str(source.get("Repository", "")))
            for source in identity.get("Pull") or ()
        }
        return full_repository(repository) in sources
    # Engines before API 1.53 have no Identity. Their classic image store gives a
    # digest only to a pulled image; their containerd store gives one to every image.
    return any(
        digest.startswith(f"{repository}@") for digest in image.get("RepoDigests") or ()
    )


def image_id(
    reference: str, *, pull: bool = False, kind: str = "session image"
) -> tuple[ImageId, bool]:
    """Return the image ID and whether this call's pull brought it to the machine."""
    pulled = False
    present = local_images() if pull else None
    params = {"fromImage": reference}
    if "@" not in reference and ":" not in reference.rsplit("/", 1)[-1]:
        # Without a tag the engine pulls every tag of the repository.
        params["tag"] = "latest"
        reference = f"{reference}:latest"
    if pull:
        try:
            response = request("POST", "images/create", params=params, timeout=300)
            # Docker can report a failed pull inside a successful HTTP response.
            if not response.content.strip():
                raise ValueError
            for line in response.iter_lines():
                detail = json.loads(line)
                if (
                    not isinstance(detail, dict)
                    or "error" in detail
                    or "errorDetail" in detail
                ):
                    raise ValueError
            pulled = True
        except OSError, ValueError:
            # An image built on this machine exists only locally.
            pass
    # A failed pull may leave a stale copy of the registry's image behind.
    check_origin = pull and not pulled and "@" not in reference
    try:
        image = inspect_image(reference, origin=check_origin)
        found = _image_id.validate_python(image["Id"])
    except ValueError, KeyError, TypeError:
        reason = "pull" if pull and not pulled else "identify"
        raise ValueError(f"Could not {reason} the {kind}") from None
    if check_origin and registry_copy(image, reference.rsplit(":", 1)[0]):
        raise ValueError(f"Could not pull the {kind}")
    # An image already on the machine belongs to whoever built or pulled it first.
    return found, pulled and present is not None and found not in present


def image_pin(root: Path, image: ImageId) -> str:
    return f"{root.name}-{image.removeprefix('sha256:')}"


def pin_image(root: Path, image: ImageId) -> None:
    # Clients on separate data volumes share tags even when no container is running.
    request(
        "POST",
        f"images/{image}/tag",
        params={"repo": IMAGE_PINS, "tag": image_pin(root, image)},
    )


def release_image(root: Path, image: ImageId, *, pulled: bool) -> bool:
    pin = f"{IMAGE_PINS}:{image_pin(root, image)}"
    result = request(
        "DELETE", f"images/{pin}", params={"noprune": "1"}, allowed=(404, 409)
    )
    if result.status_code == 409:
        return False
    # An image found on the machine belongs to whoever built or pulled it.
    if not pulled:
        return True
    info = request("GET", f"images/{image}/json", allowed=(404,))
    if info.status_code == 404:
        return True
    # Deleting by ID can remove the last tag even if it belongs to another agent.
    if any(tag.startswith(f"{IMAGE_PINS}:") for tag in info.json()["RepoTags"] or []):
        return True
    result = request(
        "DELETE", f"images/{image}", params={"noprune": "1"}, allowed=(404, 409)
    )
    if result.status_code != 409:
        return True
    try:
        conflict = str(result.json().get("message", ""))
    except ValueError, AttributeError:
        conflict = ""
    # Only a container's use is temporary; other tags keep the image for good.
    return "container" not in conflict


class Images(ImageSelection[ImageId]):
    image: ImageReference = SESSION_IMAGE
    # Unmarked images were found on the machine, also in files from older clients.
    pulled: set[ImageId] = Field(default_factory=set)

    def pin_current(self, root: Path) -> None:
        image = self.current or image_id(self.image)[0]
        pin_image(root, image)
        if self.current is None:
            self.current = image
            self.save(root)

    @staticmethod
    def verify(
        root: Path, check_id: UUID, candidate: ImageId, harness: str
    ) -> tuple[str, str]:
        probe = DockerRuntime(root / "sessions" / check_id.hex)
        output = probe.check_image(candidate, version_command(harness, "docker"))
        return checked_version(harness, output)

    @classmethod
    def probe(cls, root: Path, check_id: UUID, harness: str) -> tuple[str, str]:
        with image_lock:
            images = cls.load(root)
            images.pin_current(root)
            image = images.current
        assert image
        return cls.verify(root, check_id, image, harness)

    @classmethod
    def verify_current(cls, root: Path, check_id: UUID, harness: str) -> None:
        with image_lock:
            images = cls.load(root)
            if images.verified and images.verified[0] == harness:
                return
            images.pin_current(root)
            image = images.current
        assert image
        verified = cls.verify(root, check_id, image, harness)
        with image_lock:
            images = cls.load(root)
            if images.current == image:
                images.verified = verified
                images.save(root)

    @classmethod
    def install(cls, root: Path, check_id: UUID, target: str, harness: str) -> None:
        with image_lock:
            images = cls.load(root)
            if images.current is None:
                images.pin_current(root)
            unchanged = images.current if images.image == target else None
        candidate, pulled = image_id(target, pull=True)
        if candidate != unchanged:
            cls.adopt(
                root, check_id, target, candidate, harness, pulled=pulled, update=True
            )
            return
        if pulled:
            with image_lock:
                images = cls.load(root)
                if images.current == candidate and candidate not in images.pulled:
                    images.pulled.add(candidate)
                    images.save(root)

    @classmethod
    def follow_machine(cls, root: Path, check_id: UUID, harness: str) -> bool:
        with image_lock:
            images = cls.load(root)
            if images.current is None:
                return False
            candidate = image_id(images.image)[0]
            if candidate == images.current:
                return False
        if sessions(UUID(root.name)):
            raise ValueError("Sessions are still running")
        cls.adopt(root, check_id, images.image, candidate, harness, pulled=False)
        return True

    @classmethod
    def adopt(
        cls,
        root: Path,
        check_id: UUID,
        target: str,
        candidate: ImageId,
        harness: str,
        *,
        pulled: bool,
        update: bool = False,
    ) -> None:
        verified = cls.verify(root, check_id, candidate, harness)
        with image_lock:
            images = cls.load(root)
            if images.current != candidate:
                pin_image(root, candidate)
            if pulled:
                images.pulled.add(candidate)
            else:
                images.pulled.discard(candidate)
            images.select(
                root, target, candidate, verified, check_id if update else None
            )


def collect_images(root: Path, *, refresh: bool = False) -> None:
    try:
        with image_lock:
            images = Images.load(root)
            if refresh:
                images.pin_current(root)
            for previous in list(images.retired):
                if images.in_use(root, previous):
                    if refresh:
                        pin_image(root, previous)
                    continue
                if release_image(root, previous, pulled=previous in images.pulled):
                    del images.retired[previous]
                    images.pulled.discard(previous)
                    images.save(root)
    except OSError, ValueError:
        logging.getLogger(__name__).warning("Could not remove unused session images")


def sessions(agent_id: UUID) -> set[str]:
    filters = {"label": [f"{CLIENT}={agent_id.hex}", SESSION]}
    response = request(
        "GET", "containers/json", params={"all": "1", "filters": json.dumps(filters)}
    )
    return owned_sessions(
        agent_id.hex, (entry.get("Labels") or {} for entry in response.json())
    )


@dataclass(frozen=True)
class Container:
    id: str
    running: bool
    paused: bool


class DockerRuntime(ContainerRuntime):
    images: type[Images] = Images
    sessions = staticmethod(sessions)
    collect_images = staticmethod(collect_images)

    @property
    def name(self) -> str:
        return f"luml-{self.labels[CLIENT]}-{self.folder.name}"

    def inspect(self) -> Container | None:
        response = request("GET", f"containers/{self.name}/json", allowed=(404,))
        if response.status_code == 404:
            return None
        container = response.json()
        labels = container["Config"].get("Labels") or {}
        if not self.labels.items() <= labels.items():
            return None
        state = container["State"]
        return Container(container["Id"], state["Running"], state["Paused"])

    def running(self) -> bool:
        # Files carry progress and normal exits. Probe for unexpected loss less often.
        if time.monotonic() < self.next_check and not (self.folder / "exit").exists():
            return True
        container = self.inspect()
        if container and container.running:
            self.next_check = time.monotonic() + 1
            return True
        return False

    def mounts(self) -> list[dict[str, object]]:
        volume = os.getenv("LUML_RUNNER_VOLUME", "")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+", volume):
            raise ValueError("Docker requires a named LUML_RUNNER_VOLUME")
        mounts: list[dict[str, object]] = []
        for path, subpath, readonly in self.mount_paths():
            mounts.append(
                {
                    "Type": "volume",
                    "Source": volume,
                    "VolumeOptions": {
                        "Subpath": subpath,
                        "NoCopy": True,
                    },
                    "Target": str(path),
                    "ReadOnly": readonly,
                }
            )
        return mounts

    def start(self, cwd: Path, command: list[str]) -> None:
        env = self.base_environment()
        # A restart can fall between create and start.
        if existing := self.inspect():
            if existing.running:
                return
            self.remove(existing)
        root = self.folder.parents[1]
        with image_lock:
            images = Images.load(root)
            if self.harness and images.current is None:
                images.pin_current(root)
            image = images.for_session(self.folder.name)
            if (
                self.harness
                and image == images.current
                and images.needs_check(self.harness)
            ):
                images.verified = Images.verify(root, uuid4(), image, self.harness)
                images.save(root)
        response = request(
            "POST",
            "containers/create",
            params={"name": self.name},
            body={
                "Image": image,
                "Labels": self.labels,
                "User": "10001:0",
                "WorkingDir": str(cwd),
                "Env": [f"{k}={v}" for k, v in (env | self.environment).items()],
                "Cmd": [
                    sys.executable,
                    "-P",
                    "-m",
                    "luml_session_runner.docker",
                    str(self.folder),
                    *command,
                ],
                "Tty": True,
                "OpenStdin": True,
                "HostConfig": {
                    "AutoRemove": True,
                    "CapDrop": ["ALL"],
                    "SecurityOpt": ["no-new-privileges"],
                    "LogConfig": {"Type": "local"},
                    "Mounts": self.mounts(),
                },
            },
        )
        request("POST", f"containers/{response.json()['Id']}/start")
        self.next_check = time.monotonic() + 1
        self.started = f"container {self.name} from image {image}"

    def check_image(self, image: ImageId, command: list[str]) -> str:
        if existing := self.inspect():
            self.remove(existing)
        response = request(
            "POST",
            "containers/create",
            params={"name": self.name},
            body={
                "Image": image,
                "Labels": self.labels,
                "User": "10001:0",
                "NetworkDisabled": True,
                "Env": ["HOME=/var/tmp"],
                "Entrypoint": command[:1],
                "Cmd": command[1:],
                "Tty": True,
                "HostConfig": {
                    "CapDrop": ["ALL"],
                    "SecurityOpt": ["no-new-privileges"],
                    "LogConfig": {"Type": "local"},
                },
            },
        )
        container = Container(response.json()["Id"], False, False)
        path = f"containers/{container.id}"
        try:
            request("POST", f"{path}/start")
            result = request("POST", f"{path}/wait", timeout=30).json()
            if result.get("StatusCode") != 0 or result.get("Error"):
                raise ValueError("Harness version check failed")
            output = request("GET", f"{path}/logs", params={"stdout": "1", "tail": "2"})
            return output.text.strip()
        finally:
            self.remove(container)

    def check_client(self, image: ImageId, seconds: float) -> tuple[bool, str]:
        """Run a client image's own entrypoint with --check: success and output."""
        if existing := self.inspect():
            self.remove(existing)
        response = request(
            "POST",
            "containers/create",
            params={"name": self.name},
            body={
                "Image": image,
                "Labels": self.labels,
                "NetworkDisabled": True,
                "Cmd": ["--check"],
                "Tty": True,
                "HostConfig": {
                    "CapDrop": ["ALL"],
                    "SecurityOpt": ["no-new-privileges"],
                    "LogConfig": {"Type": "local"},
                },
            },
        )
        container = Container(response.json()["Id"], False, False)
        path = f"containers/{container.id}"
        try:
            try:
                request("POST", f"{path}/start")
            except ValueError:
                raise StartError("The image's entrypoint cannot start") from None
            try:
                result = request("POST", f"{path}/wait", timeout=seconds).json()
            except OSError:
                raise ValueError("The client image check timed out") from None
            output = request(
                "GET", f"{path}/logs", params={"stdout": "1", "tail": "20"}
            )
            passed = result.get("StatusCode") == 0 and not result.get("Error")
            return passed, output.text
        finally:
            self.remove(container)

    def remove(self, container: Container) -> None:
        response = request(
            "DELETE",
            f"containers/{container.id}",
            params={"force": "1"},
            allowed=(404, 409),
        )
        if response.status_code == 409:
            # AutoRemove can already be deleting a naturally exited container.
            for _ in range(50):
                current = self.inspect()
                if current is None or current.id != container.id:
                    return
                time.sleep(0.02)
            raise OSError("Docker container removal is still pending")

    async def stop(self) -> None:
        self.next_check = 0
        if container := await asyncio.to_thread(self.inspect):
            await asyncio.to_thread(self.remove, container)

    def active(self) -> Container:
        container = self.inspect()
        if not container or not container.running:
            raise ValueError("Docker container is not running")
        return container

    async def send_signal(self, action: signal.Signals) -> None:
        container = await asyncio.to_thread(self.active)
        pause = action == signal.SIGSTOP
        if container.paused != pause:
            operation = "pause" if pause else "unpause"
            await asyncio.to_thread(
                request, "POST", f"containers/{container.id}/{operation}"
            )

    def execute(self, command: list[str]) -> bytes:
        container = self.active()
        response = request(
            "POST",
            f"containers/{container.id}/exec",
            body={
                "Cmd": command,
                "Tty": True,
                "AttachStdout": True,
                "AttachStderr": True,
            },
        )
        path = f"exec/{response.json()['Id']}"
        output = request("POST", f"{path}/start", body={"Tty": True})
        code = request("GET", f"{path}/json").json()["ExitCode"]
        if code != 0:
            raise ValueError(f"Docker command exited with status {code}")
        return output.content

    @asynccontextmanager
    async def attach(self, *, readonly: bool) -> AsyncGenerator[TerminalConnection]:
        container = await asyncio.to_thread(self.active)
        uri = (
            f"ws://{API}/containers/{container.id}/attach/ws"
            f"?stream=1&logs=1&stdin={int(not readonly)}&stdout=1&stderr=1"
        )

        async def resize(columns: int, rows: int) -> None:
            await asyncio.to_thread(
                request,
                "POST",
                f"containers/{container.id}/resize",
                params={"h": str(rows), "w": str(columns)},
            )

        async with unix_connect(SOCKET, uri=uri, compression=None) as socket:
            yield socket, socket.send, resize


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    tty.setraw(sys.stdin)
    supervise(folder, sys.argv[2:], masks=Redactor.from_session(folder))
