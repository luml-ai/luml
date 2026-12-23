import base64
import fcntl
import hashlib
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID

from luml_runner_protocol import Workspace
from luml_session_runner.files import nofollow, publish, remove_tree

CHECKOUT_PREFIX = ".checkout-"
CLONE_RETRY_SECONDS = 1.0
STOP_GRACE_SECONDS = 5
PROVIDERS = {
    "github.com": ("GITHUB_TOKEN", "x-access-token"),
    "gitlab.com": ("GITLAB_TOKEN", "oauth2"),
    "bitbucket.org": ("BITBUCKET_TOKEN", "x-token-auth"),
}


LOGIN_SIGNS = (
    "could not read username",
    "terminal prompts disabled",
    "authentication failed",
    "repository not found",
    "returned error: 401",
    "returned error: 403",
    "permission to",
)


class GitError(ValueError):
    def __init__(self, command: str, output: str = "") -> None:
        super().__init__(f"Git {command} failed")
        self.output = output

    def temporary(self) -> bool:
        if isinstance(self.__cause__, subprocess.TimeoutExpired):
            return True
        output = self.output.lower()
        return any(
            message in output
            for message in (
                "returned error: 408",
                "returned error: 429",
                "returned error: 5",
                "connection reset",
                "connection timed out",
                "could not resolve host",
                "failed to connect",
                "remote end hung up",
                "unexpected disconnect",
            )
        )


class PushUnavailableError(ValueError):
    pass


def last_word(error: GitError) -> str:
    lines = [line.strip() for line in error.output.splitlines() if line.strip()]
    failures = [line for line in lines if line.startswith(("fatal:", "error:"))]
    return (failures or lines or [""])[-1][:300]


def explained(
    error: GitError,
    action: str,
    link: str,
    secrets: dict[str, str],
    ref: str | None = None,
) -> ValueError:
    """Say what a person can do when git's output shows a missing login."""
    output = error.output.lower()
    # An empty repository gives the same message.
    if ref and "remote branch" in output and "not found in upstream" in output:
        return ValueError(f"Could not {action} {link}: it has no branch {ref}.")
    if not any(sign in output for sign in LOGIN_SIGNS):
        return ValueError(f"{error}: {said}") if (said := last_word(error)) else error
    host = urlsplit(link).hostname or ""
    provider = PROVIDERS.get(host)
    if provider is None:
        return ValueError(
            f"Could not {action} {link}: it needs a login, "
            f"and the client has no login for {host}."
        )
    name = provider[0]
    if name in secrets:
        return ValueError(
            f"Could not {action} {link}: the agent's secret {name} does not allow it."
        )
    return ValueError(
        f"Could not {action} {link}: it needs a login. "
        f"Add a secret named {name} to the agent."
    )


def branch(key: str) -> str:
    return "prisma/" + hashlib.sha256(key.encode()).hexdigest()[:12]


class WorkspaceStoppedError(Exception):
    pass


def run_workspace_command(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stop: threading.Event | None,
    timeout: float = 300,
) -> None:
    with subprocess.Popen(
        args,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        start_new_session=True,
    ) as process:
        deadline = monotonic() + timeout
        while True:
            try:
                _, error = process.communicate(timeout=0.5)
            except subprocess.TimeoutExpired:
                stopping = stop is not None and stop.is_set()
                now = monotonic()
                if stopping:
                    deadline = min(deadline, now + STOP_GRACE_SECONDS)
                if now < deadline:
                    continue
                # A remote helper may still own the pipes even if git exits.
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                if stopping:
                    raise WorkspaceStoppedError from None
                raise
            if process.returncode:
                raise subprocess.CalledProcessError(
                    process.returncode, args, stderr=error
                )
            return


def copy_parent(parent: Path, tree: Path, stop: threading.Event | None) -> None:
    # A single large file can stall the entire copy. Keep it interruptible.
    script = (
        "import sys\nfrom pathlib import Path\n"
        "Path(sys.argv[1]).copy(sys.argv[2], "
        "follow_symlinks=False, preserve_metadata=True)"
    )
    try:
        run_workspace_command(
            [sys.executable, "-IS", "-c", script, str(parent.absolute()), tree.name],
            cwd=tree.parent,
            env={"PATH": os.defpath},
            stop=stop,
            timeout=float("inf"),
        )
    except subprocess.CalledProcessError as error:
        raise ValueError("Could not copy the parent checkout") from error


def git(
    directory: Path,
    *args: str,
    remote: dict[str, str] | None = None,
    stop: threading.Event | None = None,
) -> None:
    env = {
        "PATH": os.defpath,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https:http",
        **(remote or {}),
    }
    try:
        run_workspace_command(
            ["git", "-c", f"core.hooksPath={os.devnull}", *args],
            cwd=directory,
            env=env,
            stop=stop,
        )
    except subprocess.CalledProcessError as exc:
        output = exc.stderr.decode(errors="replace") if exc.stderr else ""
        raise GitError(args[0], output) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitError(args[0]) from exc


def clone(
    tree: Path,
    ref: str,
    url: str,
    remote: dict[str, str],
    stop: threading.Event | None,
) -> None:
    stopped = stop or threading.Event()
    for attempt in range(3):
        try:
            git(
                tree.parent,
                "clone",
                "--branch",
                ref,
                "--",
                url,
                tree.name,
                remote=remote,
                stop=stop,
            )
        except GitError as error:
            if attempt == 2 or not error.temporary():
                raise
        else:
            return
        if tree.exists():
            remove_tree(tree)
        if stopped.wait(CLONE_RETRY_SECONDS * (attempt + 1)):
            raise WorkspaceStoppedError


@dataclass(frozen=True)
class WorkspaceRegistry:
    directory: Path
    agent_id: UUID

    @property
    def root(self) -> Path:
        return self.directory / self.agent_id.hex

    def path(self, key: str) -> Path:
        return self.root / "workspaces" / hashlib.sha256(key.encode()).hexdigest()

    def repository(self, key: str) -> str:
        return self.path(key).with_suffix(".origin").read_text()

    def remote(self, link: str, secrets: dict[str, str]) -> tuple[str, dict[str, str]]:
        parsed = urlsplit(link)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username is not None
            or "\\" in link
            or any(c.isspace() for c in link)
        ):
            raise ValueError("Invalid repository link")
        aliases = self.directory / "repositories.json"
        if aliases.is_file():
            local = json.loads(aliases.read_text()).get(link)
            if local:
                return Path(local).resolve().as_uri(), {"GIT_ALLOW_PROTOCOL": "file"}
        provider = PROVIDERS.get(parsed.hostname)
        if provider and parsed.scheme == "https" and parsed.port in (None, 443):
            name, user = provider
            if token := secrets.get(name):
                basic = base64.b64encode(f"{user}:{token}".encode()).decode()
                # Command-scoped config keeps credentials out of argv and .git/config.
                return link, {
                    "GIT_CONFIG_COUNT": "2",
                    "GIT_CONFIG_KEY_0": f"http.https://{parsed.hostname}/.extraHeader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
                    "GIT_CONFIG_KEY_1": "http.followRedirects",
                    "GIT_CONFIG_VALUE_1": "false",
                }
        return link, {}

    def checkout(
        self,
        workspace: Workspace,
        secrets: dict[str, str],
        *,
        stop: threading.Event | None = None,
    ) -> str:
        path = self.path(workspace.key)
        name = branch(workspace.key)
        if path.exists():
            if not (path / ".git").is_dir() or path.is_symlink():
                raise ValueError("Invalid kept workspace")
            if (
                workspace.repository
                and self.repository(workspace.key) != workspace.repository
            ):
                raise ValueError("Workspace repository changed")
            return name
        if stop is not None and stop.is_set():
            raise WorkspaceStoppedError
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (
            TemporaryDirectory(dir=path.parent, prefix=CHECKOUT_PREFIX) as temp,
            (Path(temp) / ".active").open("xb") as lock,
        ):
            fcntl.flock(lock, fcntl.LOCK_EX)
            tree = Path(temp) / "tree"
            if workspace.parent:
                parent = self.path(workspace.parent)
                if not parent.is_dir() or parent.is_symlink():
                    raise ValueError("Parent workspace not found")
                link = self.repository(workspace.parent)
                copy_parent(parent, tree, stop)
            else:
                assert workspace.repository
                assert workspace.branch
                link = workspace.repository
                url, remote = self.remote(link, secrets)
                try:
                    clone(tree, workspace.branch, url, remote, stop)
                except GitError as error:
                    raise explained(
                        error, "clone", link, secrets, workspace.branch
                    ) from error
            if stop is not None and stop.is_set():
                raise WorkspaceStoppedError
            git(tree, "switch", "-c", name, stop=stop)
            if stop is not None and stop.is_set():
                raise WorkspaceStoppedError
            publish(path.with_suffix(".origin"), link)
            tree.rename(path)
        return name

    def recover_checkouts(self) -> None:
        for folder in (self.root / "workspaces").glob(f"{CHECKOUT_PREFIX}*"):
            try:
                if not folder.is_dir(follow_symlinks=False):
                    continue
                if {p.name for p in folder.iterdir()} != {".active", "tree"}:
                    continue
                marker = folder / ".active"
                if not marker.is_file(follow_symlinks=False):
                    continue
                with open(marker, "r+b", opener=nofollow) as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    remove_tree(folder, marker=".active")
            except FileNotFoundError, BlockingIOError:
                continue
            except OSError as error:
                logging.warning("Could not remove a partial checkout: %s", error)

    def push(
        self, key: str, secrets: dict[str, str], *, stop: threading.Event | None = None
    ) -> None:
        link = self.repository(key)
        url, remote = self.remote(link, secrets)
        for attempt in range(3):
            try:
                git(
                    self.path(key),
                    "push",
                    "--",
                    url,
                    f"HEAD:refs/heads/{branch(key)}",
                    remote=remote,
                    stop=stop,
                )
                return
            except GitError as error:
                if not error.temporary():
                    raise explained(error, "push to", link, secrets) from error
                if stop is not None and stop.is_set():
                    raise WorkspaceStoppedError from error
                if attempt == 2:
                    raise PushUnavailableError("Git host unavailable") from error
                time.sleep(0.5 * (attempt + 1))

    def release(self, key: str) -> None:
        path = self.path(key)
        if path.is_dir(follow_symlinks=False):
            remove_tree(path)
        path.with_suffix(".origin").unlink(missing_ok=True)
