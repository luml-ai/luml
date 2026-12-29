import re
import sys
import threading
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Literal, Self
from uuid import UUID

from packaging.version import InvalidVersion, Version
from pydantic import Field

from luml_runner_protocol import SessionImage
from luml_session_runner.codex_login import login_file
from luml_session_runner.files import publish, read_session_file

CLIENT = "ai.luml.prisma.client"
SESSION = "ai.luml.prisma.session"
# Other versions run too; the platform shows them as untested.
TESTED_VERSIONS = {
    "claude": "2.1.350",
    "codex": "0.177.3",
    "opencode": "1.19.6",
    "scripted": "0.1.0",
}
image_lock = threading.Lock()


def owned_sessions(owner: str, labels: Iterable[dict[str, str]]) -> set[str]:
    names: set[str] = set()
    for marks in labels:
        name = marks.get(SESSION, "")
        if marks.get(CLIENT) == owner and re.fullmatch("[0-9a-f]{32}", name):
            names.add(name)
    return names


def version_command(
    harness: str, runtime: Literal["docker", "kubernetes"]
) -> list[str]:
    if harness in ("claude", "codex", "opencode"):
        return [
            sys.executable,
            "-I",
            "-c",
            f"import luml_session_runner.{runtime}, os, sys; "
            "os.execv(sys.argv[1], sys.argv[1:])",
            f"/usr/local/bin/{harness}",
            "--version",
        ]
    return [sys.executable, "-I", "-m", "luml_session_runner.scripted", "--version"]


def checked_version(harness: str, output: str) -> tuple[str, str]:
    if harness in ("claude", "codex", "opencode"):
        pattern = r"(\d{1,8}\.\d{1,8}\.\d{1,8})"
        if harness == "claude":
            pattern += r"(?: \(Claude Code\))?"
        elif harness == "codex":
            pattern = "codex-cli " + pattern
        match = re.fullmatch(pattern, output)
        if not match:
            raise ValueError(f"Could not read the {harness} version")
        version = match[1]
    else:
        try:
            Version(output)
        except InvalidVersion:
            raise ValueError("Could not read the scripted version") from None
        version = output
    return harness, version


class ImageSelection[Reference: str](SessionImage):
    current: Reference | None = None
    verified: tuple[str, str] | None = None
    retired: dict[Reference, set[str]] = Field(default_factory=dict)

    @classmethod
    def load(cls, root: Path) -> Self:
        try:
            return cls.model_validate_json((root / "images.json").read_bytes())
        except FileNotFoundError:
            return cls.model_validate({})

    def save(self, root: Path) -> None:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        publish(root / "images.json", self.model_dump_json(), durable=True)

    def for_session(self, name: str) -> str:
        for previous, sessions in self.retired.items():
            if name in sessions:
                return previous
        return self.current or self.image

    @classmethod
    def installed(cls, root: Path, update_id: UUID, target: str) -> bool:
        try:
            receipt = read_session_file(root / "last-image-update")
        except FileNotFoundError:
            return False
        if receipt == update_id.hex:
            return True
        message, _, digest = receipt.partition(" ")
        if message != update_id.hex or not digest:
            return False
        images = cls.load(root)
        return images.image == target and images.current == digest

    def select(
        self,
        root: Path,
        target: str,
        candidate: Reference,
        verified: tuple[str, str],
        update_id: UUID | None,
    ) -> None:
        previous = self.current
        # A session waiting without a container may still resume on its image.
        if previous is not None and previous != candidate:
            self.retired[previous] = {
                path.name
                for path in (root / "sessions").glob("*")
                if self.for_session(path.name) == previous
            }
        self.retired.pop(candidate, None)
        self.image = target
        self.current = candidate
        self.verified = verified
        if update_id is not None:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Until the final receipt, a replay must match the saved digest too.
            publish(
                root / "last-image-update", f"{update_id.hex} {candidate}", durable=True
            )
        self.save(root)

    def needs_check(self, harness: str) -> bool:
        if not self.verified:
            return False
        return self.verified[0] != harness

    def in_use(self, root: Path, image: Reference) -> bool:
        return any(
            (root / "sessions" / name).exists()
            and not (root / "finished" / name).exists()
            for name in self.retired[image]
        )


class RuntimeStatusError(ValueError):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class ContainerRuntime:
    def __init__(
        self,
        folder: Path,
        workspaces: list[Path] | None = None,
        memory: Path | None = None,
        harness: str | None = None,
    ) -> None:
        self.folder: Path = folder
        self.workspaces: list[Path] = workspaces or []
        self.memory: Path | None = memory
        self.harness: str | None = harness
        self.environment: dict[str, str] = {}
        owner = folder.parent.parent.name
        self.labels: dict[str, str] = {CLIENT: owner, SESSION: folder.name}
        self.next_check: float = 0
        self.started: str = ""

    def mount_paths(self) -> Iterator[tuple[Path, str, bool]]:
        root = self.folder.parents[2]
        paths = [self.folder, *self.workspaces]
        skills = self.folder / "skills"
        if self.memory is not None:
            paths.extend([self.memory, skills])
            if self.harness == "codex" and (
                login := self.environment.get("CODEX_AUTH_JSON")
            ):
                paths.append(login_file(self.folder.parents[1], login).parent)
        for path in paths:
            if not path.is_dir() or path.resolve() != path or path == root:
                raise ValueError("Invalid volume subpath")
            yield path, str(path.relative_to(root)), path == skills

    def base_environment(self) -> dict[str, str]:
        env = {
            "HOME": str(self.folder / "home"),
            "TERM": "xterm-256color",
            "PYTHONNOUSERSITE": "1",
        }
        if self.environment.keys() & {*env, "PATH", "PYTHONPATH"}:
            raise ValueError("Agent secret conflicts with the runtime environment")
        return env
