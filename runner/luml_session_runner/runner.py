import asyncio
import itertools
import json
import logging
import math
import os
import re
import shutil
import signal
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import UTC, datetime
from functools import cached_property, partial
from pathlib import Path
from string import Template
from typing import Literal
from uuid import UUID, uuid4, uuid5

import httpx2
from luml_prisma.client import Identity
from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message, PlatformRefusedError, check_response
from luml_prisma.skills import BucketUnavailableError
from pydantic import Field, TypeAdapter, ValidationError

from luml_runner_protocol import (
    COMMAND_STOP_HEADER,
    IMAGE_REPORTER_HEADER,
    SESSION_LOST,
    STARTUP_STEER_HEADER,
    Asked,
    Attach,
    ClientImageReport,
    Control,
    Ended,
    HarnessChange,
    Heartbeat,
    ImageReport,
    ImageUpdate,
    Payload,
    Probe,
    Receipt,
    Release,
    Report,
    ReportRefused,
    Resume,
    Run,
    Start,
    Started,
    Steer,
    sessions,
)
from luml_session_runner import (
    claude,
    client_machines,
    client_update,
    codex,
    codex_login,
    docker,
    harness_choice,
    kubernetes,
    opencode,
)
from luml_session_runner.access import (
    Access,
    machine_login,
    missing_login,
    refuse_login_secrets,
)
from luml_session_runner.codex_login import login_file
from luml_session_runner.containers import TESTED_VERSIONS, RuntimeStatusError
from luml_session_runner.experiment import record
from luml_session_runner.files import (
    nofollow,
    pending_inputs,
    publish,
    read_session_file,
    remove_session,
)
from luml_session_runner.local import TERMINAL_ERROR, LocalRuntime
from luml_session_runner.logs import StreamingLog, append_log, log_interval, upload_log
from luml_session_runner.redaction import Redactor
from luml_session_runner.scripted import Scenario, command, measurement, script
from luml_session_runner.skills import install_skills
from luml_session_runner.terminal import Terminal
from luml_session_runner.workspaces import (
    GitError,
    PushUnavailableError,
    WorkspaceRegistry,
    WorkspaceStoppedError,
    branch,
)

HEARTBEAT_SECONDS = 30
SESSIONS_ON_CLIENT = (
    "A session is running or waiting for an answer on this client. "
    "Update the client after it ends."
)
PLUGINS = {"claude": claude, "codex": codex, "opencode": opencode}
logger = logging.getLogger(__name__)


def container_runtime() -> (
    type[docker.DockerRuntime] | type[kubernetes.KubernetesRuntime] | None
):
    if os.getenv("LUML_RUNNER_RUNTIME") == "kubernetes":
        return kubernetes.KubernetesRuntime
    return docker.DockerRuntime if docker.enabled() else None


class DeferredLog(Payload):
    source: Literal["events", "terminal.out"]
    saved: int
    digest: str


class State(Payload):
    phase: Literal[
        "preparing", "starting", "running", "parking", "parked", "stopping", "finished"
    ] = "preparing"
    question: Asked | None = None
    deadline: float | None = None
    interrupted: bool = False
    undo_interrupt: bool = Field(False, exclude_if=lambda value: not value)
    startup_steer: UUID | None = None
    resume_id: UUID | None = None
    resume_published: bool = Field(False, exclude_if=lambda value: not value)
    answer: str | None = None
    events_offset: int = 0
    log_offset: int = 0
    pending_log: int = 0
    log_end: int | None = Field(default=None, exclude_if=lambda value: value is None)
    deferred_log: DeferredLog | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    next_log: float = 0

    def defer_log(self, stream: StreamingLog, size: int, digest: str) -> None:
        self.deferred_log = DeferredLog(
            source="terminal.out" if stream.events.name == "terminal.out" else "events",
            saved=stream.saved,
            digest=digest,
        )
        self.pending_log = size
        self.log_end = stream.limit


def report_detail(response: httpx2.Response) -> str | None:
    try:
        body = response.json()
    except ValueError, RecursionError:
        return None
    detail = body.get("detail") if isinstance(body, dict) else None
    return detail if isinstance(detail, str) else None


def ingress_error(response: httpx2.Response) -> bool:
    # check_response already raises PlatformRefusedError for a revoked key.
    if response.status_code == 404:
        return report_detail(response) not in ("Run not found", "Agent not found")
    if response.status_code == 403:
        return report_detail(response) != "This endpoint requires agent authentication."
    return response.status_code == 401 or response.is_redirect


def check_report_response(response: httpx2.Response, event: Report) -> None:
    check_response(response)
    if response.status_code == 204:
        if isinstance(event, Started) and (
            steer := response.headers.get(STARTUP_STEER_HEADER)
        ):
            try:
                UUID(steer)
            except ValueError:
                raise httpx2.RemoteProtocolError("Invalid startup steer") from None
        return
    if (
        response.status_code == 200
        and isinstance(event, Ended)
        and event.status == "succeeded"
    ):
        ReportRefused.model_validate_json(response.content)
        return
    raise httpx2.RemoteProtocolError("Missing report confirmation")


async def report(
    client: httpx2.AsyncClient, run_id: UUID, event: Report, *, pending_log: int = 0
) -> httpx2.Response:
    url = f"{run_id}/reports"
    if pending_log:
        url += f"?pending_log={pending_log}"
    while True:
        try:
            response = await client.post(url, json=event.model_dump(mode="json"))
            if response.status_code < 500 and response.status_code not in (408, 429):
                check_report_response(response, event)
                return response
        except httpx2.HTTPStatusError as exc:
            if not ingress_error(exc.response):
                raise
        except httpx2.TransportError, ValidationError:
            pass
        await asyncio.sleep(1)


async def persist_session_file(
    path: Path, text: str, *, read: Path | None = None
) -> None:
    for attempt in range(3):
        try:
            await asyncio.to_thread(publish, path, text, durable=True)
            return
        except OSError:
            # The worker may consume a steer between rename and directory sync.
            if read is not None and (path.exists() or read.exists()):
                return
            if attempt == 2:
                raise
            await asyncio.sleep(0.1)


class Session:
    def __init__(
        self,
        harness: MockHarness,
        registry: WorkspaceRegistry,
        client: httpx2.AsyncClient,
        run_id: UUID,
        message: Start | Run,
    ) -> None:
        self.harness = harness
        self.registry = registry
        self.client = client
        self.id = run_id
        self.message = message
        self.folder = registry.root / "sessions" / run_id.hex
        harness_name = message.harness if isinstance(message, Start) else harness.name
        self.scripted = harness_name == "scripted"
        self.plugin = PLUGINS.get(harness_name) if isinstance(message, Start) else None
        self.events = self.folder / "events"
        if isinstance(message, Run) and not self.scripted:
            self.events = self.folder / "terminal.out"
        self.log = self.folder / "log"
        self.access_file = registry.root / "access" / run_id.hex
        self.access = Access(
            secrets=harness.secrets,
            login=machine_login(self.plugin.LOGINS) if self.plugin else {},
        )
        if self.access_file.exists():
            try:
                self.access = Access.model_validate_json(self.access_file.read_bytes())
                if login := self.access.login.get("CODEX_AUTH_JSON"):
                    self.access.redactor.track_login(self.folder, login)
            except ValidationError:
                raise ValueError("Invalid saved session access") from None
        self.spaces = (
            message.workspaces if isinstance(message, Start) else [message.workspace]
        )
        self.workspaces = [registry.path(w.key) for w in self.spaces]
        self.cwd = self.workspaces[0]
        runtime = container_runtime()
        self.runtime = (
            runtime(
                self.folder,
                self.workspaces,
                harness.memory.absolute() if isinstance(message, Start) else None,
                harness=harness_name,
            )
            if runtime is not None
            else LocalRuntime(self.folder)
        )
        self.terminal = Terminal(self.runtime, self.access.redactor)
        self.lock = asyncio.Lock()
        self.delivery: asyncio.Task[None] | None = None
        self.receipt_lock = asyncio.Lock()
        self.receipt_task: asyncio.Task[None] | None = None
        self.log_lock = asyncio.Lock()
        self.log_interval = log_interval()
        self.has_log = (
            not self.scripted
            or isinstance(message, Start)
            or message.context.get("prisma", {}).get("type") == "tree_search"
        )
        self.memory: AsyncExitStack | None = None
        self.memory_wait: asyncio.Task[None] | None = None
        self.resume_done = asyncio.Event()
        self.restore_pause: bool = False
        self.stopping = asyncio.Event()
        self.stop_requested = threading.Event()
        if isinstance(self.runtime, kubernetes.KubernetesRuntime) and isinstance(
            message, Start
        ):
            self.runtime.stop_requested = self.stop_requested
        self.git_interrupted = False
        self.closed = asyncio.Event()
        self.forgotten = asyncio.Event()
        # The first upload is not delayed, so a session's log is never empty.
        self.state = State(next_log=time.time())
        self.scenario = Scenario()
        self.next_runtime_check = 0.0
        self.next_park_push = 0.0
        self.next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
        self.wait_seconds = float(os.getenv("LUML_RUNNER_WAIT_SECONDS", "900"))
        if self.wait_seconds < 0 or not math.isfinite(self.wait_seconds):
            raise ValueError("Invalid question wait time")
        self.missing_report_limit = int(
            os.getenv("LUML_RUNNER_MISSING_REPORT_LIMIT", "10")
        )
        if self.missing_report_limit < 1:
            raise ValueError("Invalid missing report limit")
        # Not saved: after a client restart the agent gets a full count again.
        self.missing_reports = 0

    def save(self) -> None:
        publish(
            self.folder / "state.json",
            self.state.model_dump_json(),
            durable=bool(self.state.pending_log)
            or self.state.log_end is not None
            or self.state.answer is not None,
        )

    def note(self, *lines: str) -> None:
        """Add lines for people to the session log; flush_log redacts them."""
        stamp = datetime.now(UTC).strftime("%H:%M:%S")
        with open(self.events, "a+b", opener=nofollow) as log:
            if self.events.name == "terminal.out" and log.tell():
                log.seek(-1, os.SEEK_END)
                if log.read(1) != b"\n":
                    log.write(b"\n")
            log.writelines(f"[runner {stamp}] {line}\n".encode() for line in lines)

    def note_output(self, error: Exception) -> None:
        failed = error if isinstance(error, GitError) else error.__cause__
        if isinstance(failed, GitError):
            self.note(*(f"git: {line}" for line in failed.output.splitlines()))

    @cached_property
    def paths(self) -> dict[str, str]:
        return {
            "workspaces": "\n".join(
                f"{self.registry.path(w.key)}: {self.registry.repository(w.key)}"
                for w in self.spaces
            ),
            "report": str(self.folder / "report.json"),
            "question": str(
                self.folder
                / ("ask.json" if self.plugin in (codex, opencode) else "question.json")
            ),
            "schema": str(self.folder / "schema.json"),
            "skills": str(self.folder / "skills"),
            "memory": str(self.harness.memory.resolve()),
        }

    def render(self, template: str, **values: str) -> str:
        try:
            return Template(template).substitute(self.paths, **values)
        except KeyError as exc:
            raise ValueError(f"Unknown prompt placeholder: {exc.args[0]}") from None

    def prompt(self) -> str:
        message = self.message
        if isinstance(message, Run):
            return message.command
        prompt = message.prompt
        if texts := message.texts:
            instructions = texts.instructions
            skills = self.folder / "skills"
            # The board adds the skills text only for task skills; agent skills
            # are known only here.
            if (
                texts.skills
                and "$skills" not in instructions
                and skills.is_dir()
                and any(skills.iterdir())
            ):
                instructions += "\n" + texts.skills
            prompt += self.render(instructions)
            self.render(texts.steer, text="")
            self.render(texts.missing_report)
            self.render(texts.refused_report, reason="")
            self.render(texts.continuation, prompt="", question_text="", answer="")
            self.render(texts.skills or "")
        return self.access.redactor.text(prompt)

    def prepare(self) -> None:
        scenario_file = self.folder / "scenario.json"
        if self.scripted and not scenario_file.exists():
            try:
                self.scenario = script(self.message)
            except ValidationError, OSError:
                raise ValueError("Invalid mock scenario file") from None
            publish(scenario_file, self.scenario.model_dump_json(exclude_unset=True))
        for name in ("home", "inputs", "receipts"):
            (self.folder / name).mkdir(mode=0o700, exist_ok=True)
        for name in ("terminal.out", "events", "log"):
            (self.folder / name).touch(mode=0o600)
        publish(
            self.folder / "schema.json", self.message.report_schema.model_dump_json()
        )
        try:
            self.prepare_workspaces()
        except WorkspaceStoppedError:
            self.note("Stopped preparing the checkout")
            return
        self.prompt()

    def prepare_workspaces(self) -> None:
        for space in self.spaces:
            new = not self.registry.path(space.key).exists()
            if not new:
                self.note(
                    f"Using the kept checkout of {space.repository}"
                    if space.repository
                    else "Using a kept checkout"
                )
            elif space.parent:
                self.note("Copying the parent checkout")
            else:
                self.note(f"Cloning {space.repository} (branch {space.branch})")
            try:
                self.registry.checkout(
                    space, self.access.secrets, stop=self.stop_requested
                )
            except ValueError as error:
                self.note_output(error)
                raise
            config = self.scenario.repository_config
            path = self.cwd / ".prisma.json"
            if new and space == self.spaces[0] and config and not path.exists():
                publish(path, config.model_dump_json())

    def validate_start(self) -> None:
        floor = int(os.getenv("LUML_RUNNER_MIN_FREE_BYTES", str(256 * 1024**2)))
        if floor < 0:
            raise ValueError("Invalid free space limit")
        if shutil.disk_usage(self.registry.root).free < floor:
            raise ValueError("Insufficient free space on the data volume")
        if self.harness.name not in TESTED_VERSIONS:
            raise ValueError("Unsupported harness")
        tags = self.message.context.get("prisma", {})
        if (
            tags.get("type") == "tree_search"
            and tags.get("kind") in ("run", "debug", "fork", "closing")
            and any(not path.is_dir() for path in self.workspaces)
        ):
            raise ValueError("The search attempt's workspace is missing")
        if isinstance(self.message, Start):
            if self.message.harness != self.harness.name:
                raise ValueError("Unsupported harness")
            if not self.scripted and not self.message.texts:
                raise ValueError("Missing session instructions")

    async def prepare_input[T](
        self, fetch: Callable[[], Awaitable[T]], failure: str
    ) -> T:
        retries = 0
        while True:
            try:
                return await fetch()
            except Exception as error:
                temporary = isinstance(
                    error, httpx2.TransportError | BucketUnavailableError
                )
                if isinstance(error, httpx2.HTTPStatusError):
                    status = error.response.status_code
                    temporary = status in (408, 429) or 500 <= status < 600
                if retries == 2 or not temporary:
                    raise ValueError(failure) from None
            self.note(f"{failure}. Retrying.")
            retries += 1
            try:
                await asyncio.wait_for(
                    self.stopping.wait(), PREPARE_RETRY_SECONDS * retries
                )
            except TimeoutError:
                continue
            raise WorkspaceStoppedError

    async def prepare_access(self) -> None:
        names = self.folder / "secret-names.json"
        if self.state.phase == "preparing":
            self.validate_start()
            self.note(f"Checked the free space and the harness {self.harness.name}")
        prepared = (
            self.state.phase != "preparing"
            and self.access_file.exists()
            and names.exists()
        )
        message = self.message
        if not prepared and isinstance(message, Start) and self.access.work is None:
            if message.record_experiment and message.collection_id is None:
                raise ValueError("Recording requires a collection")
            if self.harness.open_work is None:
                raise ValueError("Could not open session work")
            work = await self.prepare_input(
                partial(self.harness.open_work, message.work_id),
                "Could not open session work",
            )
            self.access = Access(
                secrets=self.access.secrets, login=self.access.login, work=work
            )
            self.terminal.redactor = self.access.redactor
        if self.plugin is codex and (login := self.access.login.get("CODEX_AUTH_JSON")):
            await asyncio.to_thread(login_file, self.registry.root, login, prepare=True)
            self.access.redactor.track_login(self.folder, login)
        self.runtime.environment = self.environment() | self.access.login
        if prepared:
            return
        # Opening the work again revokes the token of the still-running process.
        self.access_file.parent.mkdir(mode=0o700, exist_ok=True)
        publish(self.access_file, self.access.model_dump_json())
        if isinstance(message, Start):
            assert self.access.work
            self.harness.memory.mkdir(mode=0o700, parents=True, exist_ok=True)
            await self.prepare_input(
                partial(
                    install_skills,
                    self.access.work,
                    message.skill_ids,
                    self.folder / "skills",
                    dict(self.harness.skills),
                ),
                "Could not prepare session skills",
            )
            skills = sorted(path.name for path in (self.folder / "skills").glob("*"))
            self.note(f"Skills: {', '.join(skills) or 'none'}")
        self.note(
            f"Secrets: {', '.join(sorted(self.access.secrets)) or 'none'}",
            f"Login variable: {', '.join(self.access.login) or 'none'}",
        )
        publish(names, json.dumps(list(self.access.values)))

    def environment(self) -> dict[str, str]:
        message = self.message
        return self.access.environment(
            message.collection_id if isinstance(message, Start) else None,
            message.git_identity,
        )

    def recover_log(self, *, finalized: bool) -> None:
        filtered = self.folder / "filtered-log"
        if self.events.exists():
            # The client may have stopped between the two renames in upgrade_log.
            if filtered.exists():
                filtered.replace(self.log)
            return
        if finalized and not filtered.exists():
            return
        # Older processes reopen log for every append, even after a client update.
        self.events, self.log = self.log, filtered
        if not self.state.events_offset:
            # Refilter all unconfirmed bytes, including any pending upload.
            self.state.events_offset = self.state.log_offset
            self.state.pending_log = 0
            with (
                open(self.events, "rb", opener=nofollow) as source,
                open(self.log, "wb", opener=nofollow) as target,
            ):
                target.write(source.read(self.state.log_offset))
            self.save()

    def upgrade_log(self) -> None:
        if self.events.name == "log":
            self.events = self.events.rename(self.folder / "events")
            self.log = self.log.replace(self.folder / "log")

    def launch(self) -> None:
        self.upgrade_log()
        if self.scripted:
            args = command(self.folder)
        elif isinstance(self.message, Run):
            args = ["/bin/sh", "-c", self.message.command]
        else:
            assert self.plugin is not None
            args = self.plugin.command(
                self.folder,
                self.workspaces,
                self.harness.memory.resolve(),
                self.environment(),
                login=self.access.login,
                binary=f"/usr/local/bin/{self.message.harness}"
                if not isinstance(self.runtime, LocalRuntime)
                else None,
                model=self.message.model,
                effort=self.message.effort,
            )
        if self.events.name == "terminal.out":
            # Never insert a note in the middle of a measurement.
            self.note("Starting the command")
            self.runtime.start(self.cwd, args)
        else:
            self.runtime.start(self.cwd, args)
            self.note(f"Started {self.runtime.started or 'the session'}")

    async def launch_once(self) -> None:
        try:
            await asyncio.to_thread(self.launch)
        except (OSError, RuntimeStatusError) as error:
            if not self.runtime_unavailable(error):
                raise
            # The engine may have accepted the launch before its reply was lost.
            if not await self.runtime_running() and not (self.folder / "exit").exists():
                raise

    def load_state(self, state_file: Path) -> None:
        if state_file.exists():
            self.state = State.model_validate_json(read_session_file(state_file))
            scenario = self.folder / "scenario.json"
            if scenario.exists():
                self.scenario = Scenario.model_validate_json(
                    read_session_file(scenario)
                )
        else:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            publish(self.folder / "message.json", self.message.model_dump_json())
            self.save()

    async def prepare_launch(self) -> bool:
        try:
            await self.prepare_access()
        except WorkspaceStoppedError:
            return False
        if self.state.phase == "preparing":
            await asyncio.to_thread(self.prepare)
            if self.stopping.is_set():
                return False
            self.state.phase = "starting"
            self.save()
        return True

    async def start(self) -> Started | None:
        state_file = self.folder / "state.json"
        self.load_state(state_file)
        pending = self.folder / "outgoing.json"
        finalized = pending.exists() or self.state.phase == "finished"
        if self.state.phase != "preparing":
            self.recover_log(finalized=finalized)
        acquired = await self.acquire_memory()
        if finalized:
            return None
        if not acquired or not await self.prepare_launch():
            await self.finish(Ended(status="stopped"))
            return None
        if self.state.phase == "starting":
            if isinstance(self.message, Run):
                # Once dispatched a command may have external effects even if its
                # container and exit record disappear before the client restarts.
                self.state.phase = "running"
                await persist_session_file(state_file, self.state.model_dump_json())
            if not await self.runtime_running() and not (self.folder / "exit").exists():
                await self.launch_once()
            if isinstance(self.message, Start):
                return Started(
                    event_id=uuid5(self.id, "started"),
                    branches={w.key: branch(w.key) for w in self.spaces},
                )
        return None

    async def announce(self, event: Started) -> None:
        response = await report(self.client, self.id, event)
        async with self.lock:
            if self.state.phase == "starting":
                if steer := response.headers.get(STARTUP_STEER_HEADER):
                    self.state.startup_steer = UUID(steer)
                self.state.phase = "running"
                self.save()

    @property
    def forget(self) -> bool:
        return (
            isinstance(self.message, Start)
            and self.scenario.forget
            and not self.message.context.get("prisma", {}).get("interrupted")
        )

    async def push(self) -> None:
        if self.git_interrupted:
            return
        failure = None
        for space in self.spaces:
            try:
                link = self.registry.repository(space.key)
                target = f"{link} (branch {branch(space.key)})"
                self.note(f"Pushing to {target}")
                await asyncio.to_thread(
                    self.registry.push,
                    space.key,
                    self.access.secrets,
                    stop=self.stop_requested,
                )
            except WorkspaceStoppedError:
                self.note("Stopped waiting for Git")
                self.git_interrupted = True
                return
            except (OSError, ValueError) as exc:
                if failure is None or isinstance(failure, PushUnavailableError):
                    failure = exc
                self.note_output(exc)
                self.note(f"Push failed: {exc}")
            else:
                self.note(f"Pushed to {target}")
        if isinstance(failure, PushUnavailableError):
            raise failure
        if failure:
            reason = str(failure) if isinstance(failure, ValueError) else ""
            raise ValueError(reason or "Git push failed") from failure

    def runtime_unavailable(self, error: OSError | RuntimeStatusError) -> bool:
        if isinstance(self.runtime, LocalRuntime):
            return False
        return (
            isinstance(error, OSError)
            or error.status in (408, 429)
            or error.status >= 500
        )

    async def runtime_running(self, *, wait: bool = True) -> bool | None:
        if not wait and time.monotonic() < self.next_runtime_check:
            return None
        while True:
            try:
                return await asyncio.to_thread(self.runtime.running)
            except (OSError, RuntimeStatusError) as error:
                if not self.runtime_unavailable(error):
                    raise
                if not wait:
                    # Keep servicing controls and heartbeats while the engine is down.
                    self.next_runtime_check = time.monotonic() + 1
                    return None
                await asyncio.sleep(1)

    async def stop_runtime(self) -> None:
        while True:
            try:
                await self.runtime.stop()
                await self.release_memory()
                return
            except (OSError, RuntimeStatusError) as error:
                if not self.runtime_unavailable(error):
                    raise
                await asyncio.sleep(1)

    def request_stop(self) -> None:
        self.stopping.set()
        self.stop_requested.set()
        if self.memory_wait:
            self.memory_wait.cancel()

    async def acquire_memory(self) -> bool:
        if self.memory is not None or not isinstance(self.message, Start):
            return True
        if str(self.id) in polled_stops.get(self.registry.agent_id, ()):
            self.request_stop()
        if self.stopping.is_set() and self.state.phase in ("preparing", "parked"):
            return False
        guard = AsyncExitStack()
        # Claim memory for recovered workers before the next queued backup runs.
        self.memory_wait = asyncio.create_task(
            guard.enter_async_context(self.harness.work.memory.running()),
            eager_start=True,
        )
        try:
            await self.memory_wait
        except asyncio.CancelledError:
            await guard.aclose()
            task = asyncio.current_task()
            if self.stopping.is_set() and task and not task.cancelling():
                return False
            raise
        finally:
            self.memory_wait = None
        self.memory = guard
        return True

    async def release_memory(self) -> None:
        if self.memory is not None:
            await self.memory.aclose()
            self.memory = None

    async def park(self) -> None:
        self.state.phase = "parking"
        self.save()
        await self.stop_runtime()
        await self.flush_log(final=True)
        await self.push_parked()

    async def push_parked(self) -> None:
        if time.monotonic() < self.next_park_push:
            return
        try:
            await self.push()
        except PushUnavailableError:
            self.note("The Git host is unavailable. Retrying the push.")
            self.next_park_push = time.monotonic() + REPORT_RETRY_SECONDS
            return
        self.state.phase = "parked"
        self.save()

    def continuation(
        self, question: Asked, answer: str, batch: claude.QuestionBatch | None
    ) -> str:
        assert isinstance(self.message, Start)
        resumed = self.plugin and self.plugin.has_transcript(self.folder)
        prompt = "" if resumed else self.prompt()
        replies = [(question.text, answer)]
        if batch:
            replies = [
                (self.access.redactor.text(item.text), self.access.redactor.text(reply))
                for item, reply in zip(batch.questions, batch.answers, strict=False)
            ] + replies
        for text, reply in replies:
            if texts := self.message.texts:
                prompt = self.render(
                    texts.continuation, prompt=prompt, question_text=text, answer=reply
                )
            else:
                prompt += "\n" + text + "\n" + reply
        return prompt

    async def answer_question(self, question: Asked, answer: str) -> None:
        parked = self.state.phase == "parked"
        if parked and (self.state.resume_published or await self.runtime_running()):
            return
        batch = (
            claude.QuestionBatch.load(self.folder) if self.plugin is claude else None
        )
        if parked or (batch and batch.resumed):
            publish(self.folder / "prompt", self.continuation(question, answer, batch))
        if not parked or batch:
            publish(self.folder / f"{question.event_id}.answer", answer)
        if parked:
            exit_file = self.folder / "exit"
            exit_file.unlink(missing_ok=True)
            # The replacement can finish before the client records its receipt.
            self.state.resume_published = True
            try:
                self.save()
                await self.launch_once()
            except OSError:
                if not await self.runtime_running() and not exit_file.exists():
                    self.state.resume_published = False
                    self.save()
                    raise

    def clear_question(self) -> None:
        # An answer can arrive after the board accepted a question but lost its reply.
        if self.state.question and self.state.deadline is None and self.delivery:
            self.delivery.cancel()
        self.state.question = None
        self.state.deadline = None

    async def continue_interrupted(self, answer: str) -> bool:
        path = self.folder / "resume"
        if not self.state.resume_published:
            await persist_session_file(path, answer)
            self.state.resume_published = True
            self.save()
        # The worker may consume the input before the SIGCONT reply reaches us.
        if not path.exists():
            return True
        if time.monotonic() < self.next_runtime_check:
            return False
        try:
            await self.runtime.send_signal(signal.SIGCONT)
        except OSError, ValueError:
            if not path.exists():
                return True
            if await self.runtime_running(wait=False) is False:
                raise ValueError("Session process was lost") from None
            self.next_runtime_check = time.monotonic() + 1
            return False
        return True

    async def route_answer(self) -> None:
        state = self.state
        assert state.resume_id
        assert state.answer
        assert isinstance(self.message, Start)
        if state.interrupted:
            if not await self.continue_interrupted(state.answer):
                return
            state.interrupted = False
            self.restore_pause = False
        elif state.question:
            if state.phase == "parked" and not await self.acquire_memory():
                self.resume_done.set()
                return
            await self.answer_question(state.question, state.answer)
            if state.phase == "parked":
                state.phase = "running"
            self.clear_question()
        await self.queue_receipt(state.resume_id, "resumed")
        state.resume_published = False
        self.missing_reports = 0
        state.answer = None
        self.save()
        self.resume_done.set()

    async def queue_receipt(
        self, message_id: UUID, kind: Literal["resumed", "interrupted"]
    ) -> None:
        event = Receipt(kind=kind, message_id=message_id, event_id=message_id)
        await persist_session_file(
            self.folder / "receipts" / f"0-{message_id}.json",
            event.model_dump_json(),
        )

    async def resume(self, message_id: UUID, answer: str) -> None:
        state = self.state
        if state.resume_id != message_id:
            if not state.interrupted and not state.question:
                raise ValueError("Session is not paused")
            state.resume_id = message_id
            self.resume_done.clear()
            if state.interrupted:
                try:
                    unread = read_session_file(self.folder / "resume")
                except FileNotFoundError:
                    pass
                else:
                    answer = unread + "\n" + answer
            state.answer = self.access.redactor.text(answer)
            self.save()
        if state.answer is not None and state.phase != "parking":
            try:
                await self.route_answer()
            except OSError:
                if state.phase != "parked":
                    raise
                await self.route_answer()

    async def steer(self, message_id: UUID, text: str) -> None:
        assert isinstance(self.message, Start)
        self.missing_reports = 0
        path = self.folder / "inputs" / f"{message_id}.txt"
        read = path.with_suffix(".read")
        if path.exists() or read.exists():
            return
        if self.message.texts:
            text = self.render(self.message.texts.steer, text=text)
        try:
            await persist_session_file(path, self.access.redactor.text(text), read=read)
        except OSError:
            if not (self.folder / "prompt").exists():
                # No worker can take its first turn without the startup direction.
                await self.stop_runtime()
                await self.finish(
                    self.runner_failure("Could not save the startup direction")
                )
            else:
                self.note("Could not save the direction")
            raise

    async def control(self, message_id: UUID, action: Control | Steer | Resume) -> None:
        assert isinstance(self.message, Start)
        if isinstance(action, Control) and action.action == "stop":
            self.request_stop()
        async with self.lock:
            if self.state.phase == "finished":
                raise ValueError(SESSION_LOST)
            if isinstance(action, Steer):
                await self.steer(message_id, action.text)
                return
            if isinstance(action, Resume):
                await self.resume(message_id, action.input)
            elif action.action == "interrupt":
                previous = self.state.interrupted
                self.state.interrupted = True
                self.state.undo_interrupt = False
                try:
                    self.save()
                    await self.runtime.send_signal(signal.SIGSTOP)
                    await self.queue_receipt(message_id, "interrupted")
                except OSError, ValueError:
                    # The worker may already be paused when the receipt fails.
                    self.state.interrupted = previous
                    self.state.undo_interrupt = not previous
                    self.save()
                    raise
            else:
                self.state.phase = "stopping"
                self.clear_question()
                self.save()
                await self.stop_runtime()
                return
        if isinstance(action, Resume) and self.state.answer is not None:
            await self.resume_done.wait()
        await self.send_receipts()

    async def send_receipts(self) -> None:
        async with self.receipt_lock:
            for path in sorted((self.folder / "receipts").glob("*.json")):
                await report(
                    self.client,
                    self.id,
                    Receipt.model_validate_json(read_session_file(path)),
                )
                path.unlink()

    def receipts_pending(self) -> bool:
        if self.receipt_task is not None:
            if not self.receipt_task.done():
                return True
            self.receipt_task.result()
            self.receipt_task = None
        if not any((self.folder / "receipts").glob("*.json")):
            return False
        self.receipt_task = asyncio.create_task(self.send_receipts())
        return True

    def take_question(self, question: Path) -> None:
        if self.state.question:
            # One question is open per session; a harness that asks again still
            # waits for the first answer.
            question.unlink()
            self.note("Ignored a second question while the first waits for an answer")
            return
        asked = Asked.model_validate_json(read_session_file(question))
        asked.text = self.access.redactor.text(asked.text)
        asked.options = [self.access.redactor.text(item) for item in asked.options]
        if len(set(asked.options)) != len(asked.options):
            raise ValueError("Duplicate choices after redaction")
        self.state.question = asked
        self.state.deadline = None
        self.save()
        question.unlink()

    async def progress(self) -> bool:
        prompt = self.folder / "prompt"
        steer = self.state.startup_steer
        if not prompt.exists() and (
            steer is None or (self.folder / "inputs" / f"{steer}.txt").exists()
        ):
            publish(prompt, self.prompt())
        # A question or turn written after a read receipt must not overtake it.
        turn_id = self.pending_turn()
        question = self.folder / "question.json"
        has_question = question.is_file()
        if self.receipts_pending():
            return False
        if has_question:
            self.take_question(question)
        if (
            self.state.phase == "running"
            and self.state.question
            and self.state.deadline is None
        ):
            self.delivery = asyncio.create_task(self.deliver(self.state.question))
            return False
        if (
            self.state.phase == "running"
            and self.state.deadline is not None
            and time.time() >= self.state.deadline
        ):
            await self.park()
            return False
        if self.state.phase == "parked":
            return False
        if turn_id:
            return await self.end_turn(turn_id)
        if await self.runtime_running(wait=False) is False:
            return await self.finish(await asyncio.to_thread(self.exited))
        return False

    async def record_experiment(self, result: Ended) -> Ended:
        message = self.message
        if (
            not self.scripted
            or not isinstance(message, Start)
            or not message.record_experiment
        ):
            return result
        path = self.folder / "artifact"
        if not path.exists():
            if self.access.work is None:
                raise ValueError("Recording requires work")
            if message.collection_id is None:
                raise ValueError("Recording requires a collection")
            try:
                artifact_id = await record(
                    self.access.work, self.id, str(message.collection_id)
                )
            except Exception:
                return Ended(status="failed", reason="Experiment upload failed")
            await persist_session_file(path, artifact_id)
        if isinstance(result.report, dict):
            artifacts = result.report.setdefault("artifacts", [])
            if isinstance(artifacts, list):
                artifacts.append(read_session_file(path))
        return result

    async def flush_log(self, *, final: bool = False, seal: bool = False) -> None:
        async with self.log_lock:
            if self.state.log_end is not None:
                self.state.next_log = time.time() + self.log_interval
                return
            for attempt in range(3):
                try:
                    await self.checkpoint_log(final=final, seal=seal)
                    return
                except OSError:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(0.1)

    async def checkpoint_log(self, *, final: bool, seal: bool) -> None:
        state = self.state
        state.events_offset, size = await append_log(
            self.events,
            self.log,
            self.access.redactor,
            state.events_offset,
            state.pending_log or state.log_offset,
            final=final,
        )
        if seal:
            state.log_end = state.events_offset
        if size > state.log_offset:
            state.pending_log = size
            self.save()
            if await upload_log(self.client, self.id, self.log, size):
                state.log_offset = size
                state.pending_log = 0
        state.next_log = time.time() + self.log_interval
        self.save()

    async def periodic_logs(self) -> None:
        if not self.has_log:
            return
        while True:
            await asyncio.sleep(max(0, self.state.next_log - time.time()))
            if self.state.next_log <= time.time():
                try:
                    await self.flush_log()
                except OSError:
                    logger.warning(
                        "Could not save log for session %s. Retrying.", self.id
                    )
                    self.state.next_log = time.time() + self.log_interval

    def runner_failure(self, reason: str, completed: Ended | None = None) -> Ended:
        event_id = completed.event_id if completed else uuid4()
        if isinstance(self.message, Run):
            return Ended.failed_command(
                reason,
                event_id=event_id,
                measured=completed.report if completed else None,
            )
        return Ended(status="failed", reason=reason, event_id=event_id)

    async def finish(self, result: Ended | None = None) -> bool:
        pending = self.folder / "outgoing.json"
        if result is None:
            result = Ended.model_validate_json(read_session_file(pending))
        else:
            if isinstance(self.message, Start):
                result.report = self.access.redactor.json(result.report)
            if result.status == "succeeded":
                # A completed command must survive an outage at the Git host.
                await persist_session_file(
                    self.folder / "pending-push", str(result.event_id)
                )
            elif self.state.phase not in ("preparing", "parked") and not (
                result.status == "stopped" and self.next_park_push > time.monotonic()
            ):
                try:
                    await self.push()
                except ValueError as exc:
                    result = self.runner_failure(str(exc))
            if result.reason:
                result.reason = self.access.redactor.failure_reason(result.reason)
            if result.status == "failed":
                self.log_failure(result)
            if result.status == "stopped" and self.scenario.never_confirm_stop:
                if self.has_log:
                    await self.flush_log(final=True)
                return True
            await persist_session_file(pending, result.model_dump_json())
        self.delivery = asyncio.create_task(self.deliver(result))
        return False

    async def publish_result(self, result: Ended) -> Ended:
        marker = self.folder / "pending-push"
        if not marker.exists() or read_session_file(marker) != str(result.event_id):
            return result
        while self.state.phase != "stopping":
            try:
                await self.push()
            except PushUnavailableError:
                self.note("The Git host is unavailable. Retrying the push.")
                try:
                    await asyncio.wait_for(self.stopping.wait(), REPORT_RETRY_SECONDS)
                except TimeoutError:
                    continue
            except ValueError as exc:
                result = self.runner_failure(
                    self.access.redactor.text(str(exc)), result
                )
                self.log_failure(result)
            break
        if self.state.phase == "stopping" or self.stopping.is_set():
            result = Ended(status="stopped", event_id=result.event_id)
        if result.status != "succeeded":
            await persist_session_file(
                self.folder / "outgoing.json", result.model_dump_json()
            )
        marker.unlink()
        return result

    async def report_with_streamed_log(self, event: Ended) -> httpx2.Response:
        logger.warning(
            "Streaming the final log for session %s without a local copy", self.id
        )
        async with self.log_lock:
            if self.state.log_end is None:
                self.state.log_end = self.events.stat(follow_symlinks=False).st_size
            previous = self.state.deferred_log
            stream = StreamingLog(
                self.log,
                previous.saved
                if previous
                else self.state.pending_log or self.state.log_offset,
                self.events,
                self.state.events_offset,
                self.access.redactor,
                self.state.log_end,
            )
            size, digest = await stream.measure()
            if previous and (
                previous.digest != digest or self.state.pending_log != size
            ):
                raise ValueError("The pending log changed")
            self.state.defer_log(stream, size, digest)
            try:
                await persist_session_file(
                    self.folder / "state.json", self.state.model_dump_json()
                )
            except OSError:
                logger.warning("Could not save final log size for session %s", self.id)
            response = await report(self.client, self.id, event, pending_log=size)
            if response.status_code == 204:
                if not await upload_log(self.client, self.id, stream, size):
                    return response
                self.state.pending_log = 0
            else:
                self.state.pending_log = (
                    stream.saved if stream.saved > self.state.log_offset else 0
                )
            self.state.deferred_log = None
            return response

    async def report_end(self, event: Ended) -> httpx2.Response:
        # Keep the byte range immutable through a lost reply and client restart.
        try:
            await self.flush_log(final=True, seal=True)
        except OSError:
            return await self.report_with_streamed_log(event)
        if self.state.events_offset != self.state.log_end:
            return await self.report_with_streamed_log(event)
        return await report(
            self.client, self.id, event, pending_log=self.state.pending_log
        )

    async def deliver(self, event: Asked | Ended) -> None:
        if isinstance(event, Ended) and event.status == "succeeded":
            event = await self.publish_result(event)
        if isinstance(event, Ended) and self.has_log and self.events.exists():
            response = await self.report_end(event)
        else:
            response = await report(self.client, self.id, event)
        async with self.lock:
            if self.state.phase == "finished":
                return
            if isinstance(event, Asked):
                if self.state.phase == "running" and self.state.question == event:
                    self.state.deadline = time.time() + self.wait_seconds
                    self.save()
                    if not self.wait_seconds and not self.state.interrupted:
                        await self.park()
            else:
                await self.apply_result(event, response)

    async def apply_result(self, result: Ended, response: httpx2.Response) -> None:
        if response.status_code == 204:
            self.state.phase = "finished"
            if not self.state.deferred_log:
                self.save()
            return
        self.state.log_end = None
        self.save()
        pending = self.folder / "outgoing.json"
        if self.state.phase == "stopping":
            pending.unlink()
            return
        assert isinstance(self.message, Start)
        reason = ReportRefused.model_validate_json(response.content).refusal
        self.missing_reports = 0
        if texts := self.message.texts:
            reason = self.render(texts.refused_report, reason=reason)
        publish(
            self.folder / f"{result.event_id}.feedback",
            self.access.redactor.text(reason),
        )
        pending.unlink()
        await self.prepare_access()

    def log_failure(self, result: Ended) -> None:
        self.note(f"Failed: {result.reason}")
        with open(self.events, "a", opener=nofollow) as log:
            path = self.folder / "terminal.out"
            if path.exists() and path != self.events:
                with open(path, "rb", opener=nofollow) as terminal:
                    overlap = max(map(len, self.access.redactor.masks), default=0)
                    terminal.seek(max(0, path.stat().st_size - 8192 - overlap))
                    data = terminal.read()
                    # Match across the cutoff, but discard overlap in input bytes.
                    tail, _ = self.access.redactor.chunk(
                        data, final=True, skip=max(0, len(data) - 8192)
                    )
                    lines = tail.decode(errors="replace").splitlines()
                    if lines:
                        self.note("Terminal tail:")
                        log.write("\n".join(lines[-20:]) + "\n")

    def exited(self) -> Ended:
        failure = self.folder / "failure"
        if failure.exists():
            reason = read_session_file(failure)
            if reason == TERMINAL_ERROR:
                return self.runner_failure(reason)
            return Ended(status="failed", reason=reason)
        status = self.folder / "exit"
        if not status.exists():
            return self.runner_failure("Session process was lost")
        code = read_session_file(status)
        if code != "0":
            return Ended(status="failed", reason=f"Process exited with status {code}")
        if isinstance(self.message, Start):
            return Ended(status="failed", reason="Harness exited without a report")
        metric = str(self.message.context.get("prisma", {}).get("metric", "metric"))
        with open(self.events, errors="replace", opener=nofollow) as output:
            # The scripted harness echoes the whole command before its output.
            skip = (
                len((self.message.command + "\n").splitlines()) if self.scripted else 0
            )
            try:
                value = measurement(output, metric, skip=skip)
            except ValueError as exc:
                return Ended(status="failed", reason=str(exc))
        return Ended(status="succeeded", report={"metric": value})

    def pending_turn(self) -> UUID | None:
        turn = self.folder / "turn"
        inputs = self.folder / "inputs"
        # The harness publishes each receipt before moving its input out of the way.
        if not turn.is_file() or pending_inputs(self.folder):
            return None
        for target, steer in polled_steers.get(self.registry.agent_id, ()):
            if target == str(self.id) and not (inputs / f"{steer}.read").exists():
                return None
        try:
            turn_id = UUID(read_session_file(turn))
        except FileNotFoundError:
            # A waiting Stop hook withdrew the turn to deliver a new steer.
            return None
        if (self.folder / f"{turn_id}.feedback").exists():
            return None
        return turn_id

    async def end_turn(self, turn_id: UUID) -> bool:
        try:
            with open(self.folder / "report.json", opener=nofollow) as file:
                content = json.load(file)
        except FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError:
            assert isinstance(self.message, Start)
            assert self.message.texts
            self.missing_reports += 1
            if self.missing_reports >= self.missing_report_limit:
                await self.stop_runtime()
                limit = self.missing_report_limit
                turns = "1 turn" if limit == 1 else f"{limit} turns"
                reason = f"The agent ended {turns} in a row without its final report"
                return await self.finish(Ended(status="failed", reason=reason))
            publish(
                self.folder / f"{turn_id}.feedback",
                self.access.redactor.text(
                    self.render(self.message.texts.missing_report)
                ),
            )
            return False
        event = Ended(event_id=turn_id, status="succeeded", report=content)
        return await self.finish(await self.record_experiment(event))

    async def reconcile_interrupt(self) -> None:
        running = await self.runtime_running(wait=False)
        if running is None:
            return
        if running:
            try:
                await self.runtime.send_signal(
                    signal.SIGSTOP if self.state.interrupted else signal.SIGCONT
                )
            except OSError, ValueError:
                self.next_runtime_check = time.monotonic() + 1
                return
        elif self.state.interrupted:
            raise ValueError("Session process was lost")
        self.restore_pause = False
        if self.state.undo_interrupt:
            self.state.undo_interrupt = False
            self.save()

    def delivery_pending(self) -> bool:
        if self.delivery is None:
            return False
        if not self.delivery.done():
            return True
        if not self.delivery.cancelled():
            self.delivery.result()
        self.delivery = None
        return False

    async def tick(self) -> bool:
        if self.state.phase == "finished":
            return True
        if self.delivery_pending():
            return False
        if (self.folder / "outgoing.json").exists():
            return await self.finish()
        if self.state.phase == "stopping":
            await self.stop_runtime()
            return await self.finish(Ended(status="stopped"))
        if self.state.phase == "parking":
            await self.push_parked()
            return False
        if self.state.undo_interrupt or self.restore_pause:
            await self.reconcile_interrupt()
            return False
        if self.state.answer is not None:
            await self.route_answer()
        if self.state.interrupted:
            return False
        if not self.scripted and (self.folder / "failure").exists():
            await self.stop_runtime()
            return await self.finish(self.exited())
        return await self.progress()

    async def heartbeat(self) -> None:
        try:
            response = await report(self.client, self.id, Heartbeat())
            if (
                isinstance(self.message, Run)
                and response.headers.get(COMMAND_STOP_HEADER) == "1"
            ):
                # Stop push retries only after the command exits.
                self.request_stop()
        except httpx2.HTTPStatusError as error:
            if (
                error.response.status_code != 409
                or not (self.folder / "outgoing.json").exists()
                or report_detail(error.response) != "Run already ended"
            ):
                raise

    async def refresh_codex(self, request: Path, login: str) -> None:
        shared = login_file(self.registry.root, login)
        expected = read_session_file(request)
        if not re.fullmatch("[0-9a-f]{64}", expected):
            raise ValueError("Invalid Codex refresh request")
        try:
            await asyncio.to_thread(codex_login.refresh_session, shared, expected)
        except ValueError:
            publish(request.with_name("codex-refresh-failed"), "")
        request.unlink(missing_ok=True)

    async def monitor(self) -> None:
        heartbeat: asyncio.Task[None] | None = None
        refresh: asyncio.Task[None] | None = None
        request = self.folder / "codex-refresh"
        uploads = asyncio.create_task(self.periodic_logs())
        try:
            while True:
                # Let controls from the same poll run before accepting a saved turn.
                await asyncio.sleep(0.02)
                async with self.lock:
                    if await self.tick():
                        return
                if refresh is not None and refresh.done():
                    refresh.result()
                    refresh = None
                if (
                    self.plugin is codex
                    and refresh is None
                    and (login := self.access.login.get("CODEX_AUTH_JSON"))
                    and request.is_file()
                ):
                    refresh = asyncio.create_task(self.refresh_codex(request, login))
                if heartbeat is not None and heartbeat.done():
                    heartbeat.result()
                    heartbeat = None
                    self.next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
                if (
                    heartbeat is None
                    and not self.state.interrupted
                    and not self.state.undo_interrupt
                    and time.monotonic() >= self.next_heartbeat
                    and not (self.folder / "silent").exists()
                ):
                    heartbeat = asyncio.create_task(self.heartbeat())
        finally:
            workers = [
                task
                for task in (
                    uploads,
                    heartbeat,
                    refresh,
                    self.receipt_task,
                    self.delivery,
                )
                if task is not None
            ]
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

    async def run(self) -> None:
        try:
            async with self.lock:
                started = await self.start()
                if self.state.phase == "parking":
                    await self.park()
                if self.state.phase == "parked" and self.state.answer is None:
                    await self.release_memory()
                if self.state.interrupted and self.state.answer is None:
                    self.restore_pause = True
                    await self.reconcile_interrupt()
            if started:
                await self.announce(started)
            if self.forget:
                await self.forgotten.wait()
                await self.cleanup()
                raise RuntimeError(SESSION_LOST)
            await self.monitor()
        except (httpx2.HTTPStatusError, PlatformRefusedError) as exc:
            await self.cleanup()
            if (
                isinstance(exc, httpx2.HTTPStatusError)
                and exc.response.status_code == 409
                and report_detail(exc.response) == "Session already started"
            ):
                raise RuntimeError(SESSION_LOST) from exc
            raise
        except (ValueError, OSError, WorkspaceStoppedError) as exc:
            async with self.lock:
                await self.stop_runtime()
                if isinstance(
                    exc, kubernetes.PodWaitStoppedError | WorkspaceStoppedError
                ):
                    result = Ended(status="stopped")
                else:
                    reason = (
                        "Invalid session data"
                        if isinstance(exc, ValidationError)
                        else str(exc)
                    )
                    result = self.runner_failure(reason)
                await self.finish(result)
            assert self.delivery is not None
            await self.delivery
        await self.cleanup()

    async def cleanup(self) -> None:
        await self.stop_runtime()
        self.upgrade_log()
        if self.state.phase == "finished" and self.forgotten.is_set():
            # The sweep owns cleanup and checks for output after the last upload.
            return
        if self.state.phase == "finished" and self.state.deferred_log:
            await persist_session_file(
                self.folder / "state.json", self.state.model_dump_json()
            )
        else:
            self.access_file.unlink(missing_ok=True)
        if self.state.phase == "finished":
            # A crash before queue confirmation can redeliver even a finished command.
            await mark_finished(
                self.registry.root / "finished" / self.id.hex, self.state.pending_log
            )
        if self.state.phase != "finished" or not self.state.pending_log:
            await asyncio.to_thread(remove_session, self.folder)
        if not isinstance(self.runtime, LocalRuntime):
            await asyncio.to_thread(self.runtime.collect_images, self.registry.root)


active: dict[tuple[UUID, UUID], Session] = {}
polled_steers: dict[UUID, set[tuple[str, UUID]]] = {}
polled_stops: dict[UUID, set[str]] = {}
# The start-time check and a platform update would otherwise both select an image.
image_changes = threading.Lock()
report_sequence = itertools.count(1)
client_report_sequence = itertools.count(1)
# An older platform has no client image reports: they stop until the next start.
client_reports_off = threading.Event()
reported_images: dict[UUID, ImageReport] = {}
PROVING_POLL_SECONDS = 1.0
PREPARE_RETRY_SECONDS = 1.0
REPORT_RETRY_SECONDS = 30.0


class PollTimes:
    """When this process polled the platform successfully, first and last."""

    def __init__(self) -> None:
        self.first: float | None = None
        self.last: float | None = None
        self.proving: float | None = None

    def seen(self) -> None:
        self.last = time.monotonic()
        if self.first is None:
            self.first = self.last

    def proven(self, seconds: float) -> bool:
        return (
            self.first is not None
            and self.last is not None
            and self.last - self.first >= seconds
        )

    def remaining_proof(self) -> float | None:
        if self.proving is None or self.first is None or self.last is None:
            return None
        return self.proving - (self.last - self.first)


poll_times = PollTimes()


def agent(harness: MockHarness) -> tuple[Identity, WorkspaceRegistry]:
    directory = harness.memory.parent.resolve()
    identity = Identity.load(directory / "identity.json")
    if identity is None or identity.agent_id is None:
        raise ValueError("Pair the agent first")
    return identity, WorkspaceRegistry(directory, identity.agent_id)


def runner_client(
    identity: Identity, *, images: MockHarness | None = None
) -> httpx2.AsyncClient:
    headers = {"Authorization": f"Bearer {identity.key}"}
    if images:
        reporter = images.capabilities.get("sessions", {}).get("image_reporter")
        if isinstance(reporter, str):
            headers[IMAGE_REPORTER_HEADER] = reporter
    return httpx2.AsyncClient(
        base_url=f"{identity.platform_url}/v1/pe/runner/",
        headers=headers,
        trust_env=identity.platform_url.startswith("https:"),
    )


async def mark_finished(marker: Path, size: int) -> None:
    marker.parent.mkdir(mode=0o700, exist_ok=True)
    await persist_session_file(marker, str(size) if size else "")


def log_events(folder: Path) -> Path:
    events = folder / "events"
    if events.is_file() and events.stat(follow_symlinks=False).st_size:
        return events
    message = TypeAdapter(Start | Run).validate_json(
        read_session_file(folder / "message.json")
    )
    return folder / "terminal.out" if isinstance(message, Run) else events


def recover_final_log(folder: Path, marker: Path, access: Path) -> int | None:
    # A stop timeout can withdraw the start between Ended and local cleanup.
    if marker.is_file():
        return int(marker.read_text() or 0)
    try:
        state = State.model_validate_json(read_session_file(folder / "state.json"))
    except FileNotFoundError, ValidationError:
        return 0
    filtered = folder / "filtered-log"
    if filtered.exists():
        if not (folder / "events").exists():
            (folder / "log").rename(folder / "events")
        filtered.replace(folder / "log")
    if state.log_end is None and access.is_file():
        events = log_events(folder)
        if (
            events.is_file()
            and events.stat(follow_symlinks=False).st_size > state.events_offset
        ):
            return None
    if not state.deferred_log:
        access.unlink(missing_ok=True)
    return state.pending_log


def saved_redactor(access: Path) -> Redactor:
    original = Access.model_validate_json(read_session_file(access))
    redactor = original.redactor
    if login := original.login.get("CODEX_AUTH_JSON"):
        redactor.track_login(access.parent.parent / "sessions" / access.name, login)
    return redactor


async def pending_log_source(
    folder: Path, access: Path, size: int | None
) -> tuple[Path | StreamingLog, int]:
    log = folder / "log"
    if size is not None and not access.exists():
        return log, size
    state = State.model_validate_json(read_session_file(folder / "state.json"))
    deferred = state.deferred_log
    if size is not None and not deferred:
        return log, size
    events = folder / deferred.source if deferred else log_events(folder)
    redactor = saved_redactor(access)
    stream = StreamingLog(
        log,
        deferred.saved if deferred else state.pending_log or state.log_offset,
        events,
        state.events_offset,
        redactor,
        state.log_end if deferred else events.stat(follow_symlinks=False).st_size,
    )
    length, digest = await stream.measure()
    if size is None:
        # The board caps a remeasured stream at the size it accepted with Ended.
        size = length
        state.phase = "finished"
        state.defer_log(stream, size, digest)
        try:
            await persist_session_file(folder / "state.json", state.model_dump_json())
            await mark_finished(access.parent.parent / "finished" / folder.name, size)
        except OSError:
            return stream, size
    elif deferred and (length, digest) != (size, deferred.digest):
        # A changed source must never expose an unmasked suffix.
        raise ValueError("The pending log changed")
    try:
        _, written = await append_log(
            stream.events,
            log,
            redactor,
            stream.offset,
            stream.saved,
            final=True,
            limit=stream.limit,
        )
    except OSError:
        return stream, size
    if written != size:
        raise ValueError("Incomplete pending log")
    access.unlink()
    return log, size


async def retry_pending_logs(
    identity: Identity,
    registry: WorkspaceRegistry,
    pending: list[tuple[UUID, int | None, bool]],
) -> None:
    for run_id, size, remove_marker in pending:
        folder = registry.root / "sessions" / run_id.hex
        try:
            access = registry.root / "access" / run_id.hex
            source, size = await pending_log_source(folder, access, size)
            async with runner_client(identity) as client:
                if not await upload_log(client, run_id, source, size):
                    continue
            access.unlink(missing_ok=True)
            await asyncio.to_thread(remove_session, folder)
            if remove_marker:
                (registry.root / "finished" / run_id.hex).unlink(missing_ok=True)
        except Exception as error:
            logger.warning(
                "Could not retry the log for session %s (%s)",
                run_id,
                type(error).__name__,
            )


def image_report(
    runtime: type[docker.DockerRuntime] | type[kubernetes.KubernetesRuntime],
    root: Path,
    harness: MockHarness,
) -> ImageReport:
    images = runtime.images.load(root)
    verified = images.verified
    plugin = PLUGINS.get(harness.name)
    names = plugin.LOGINS if plugin else ()
    return ImageReport(
        image=images.image,
        harness_version=verified[1]
        if verified and verified[0] == harness.name
        else None,
        tested_version=TESTED_VERSIONS.get(harness.name),
        harness_login=next(iter(machine_login(names)), None),
        login_names=list(names),
        sequence=next(report_sequence),
    )


def report_changed(agent_id: UUID, report: ImageReport) -> bool:
    previous = reported_images.get(agent_id)
    return previous is None or previous.model_dump(
        exclude={"sequence"}
    ) != report.model_dump(exclude={"sequence"})


def check_image_response(response: httpx2.Response) -> None:
    check_response(response)
    if response.status_code != 204:
        raise httpx2.RemoteProtocolError("Missing image confirmation")


async def send_report(
    identity: Identity, agent_id: UUID, report: ImageReport, harness: MockHarness
) -> bool:
    try:
        async with runner_client(identity, images=harness) as client:
            response = await client.put(
                "session-image", json=report.model_dump(exclude_none=True)
            )
            check_image_response(response)
    except httpx2.HTTPStatusError, httpx2.TransportError:
        logger.warning("Could not report the session image. Retrying.")
        return False
    previous = reported_images.get(agent_id)
    if previous is None or previous.sequence < report.sequence:
        reported_images[agent_id] = report
    return True


async def report_client(
    identity: Identity,
    handover: client_machines.Handover,
    harness: MockHarness | None = None,
    *,
    required: bool = False,
) -> bool:
    if not required and client_reports_off.is_set():
        return True
    try:
        reference, image_id = await asyncio.to_thread(handover.own_image)
        report = ClientImageReport(
            image=reference, image_id=image_id, sequence=next(client_report_sequence)
        )
    except OSError:
        logger.warning("Could not identify the client image. Retrying next poll.")
        return False
    except ValueError, KeyError, TypeError:
        if required:
            raise ValueError("Could not identify the client image.") from None
        logger.warning("Could not identify the client image.")
        return True
    try:
        async with runner_client(identity, images=harness) as client:
            response = await client.put("client-image", json=report.model_dump())
            if (
                not required
                and response.status_code == 404
                and report_detail(response) == "Not Found"
            ):
                logger.warning("The platform takes no client image reports.")
                client_reports_off.set()
                return True
            check_image_response(response)
    except httpx2.HTTPStatusError, httpx2.TransportError:
        logger.warning("Could not report the client image. Retrying.")
        return False
    client_reports_off.clear()
    return True


class Sweep:
    def __init__(self) -> None:
        self.next: float = 0.0
        self.retry_logs: float = 0.0
        self.logs_pending: bool = False
        self.unmarked_logs: set[str] = set()
        self.log_worker: asyncio.Task[None] | None = None
        self.runtime = container_runtime()
        self.reported_setup: dict[str, object] | None = None
        self.image_worker: asyncio.Task[object] | None = None
        self.client_setup: dict[str, object] | None = None
        self.client_worker: asyncio.Task[None] | None = None
        self.version_check: str | None = None
        self.machine_checked: bool = False
        if self.runtime is None:
            logger.warning(
                "Local processes have no isolation. Use only for development and tests."
            )

    def check_images(
        self, root: Path, harness: str, check_id: UUID, *, follow: bool
    ) -> None:
        assert self.runtime is not None
        if follow:
            # The operator may have rebuilt the image or changed the deployment.
            try:
                with image_changes:
                    if self.runtime.images.follow_machine(root, check_id, harness):
                        self.runtime.collect_images(root)
            except (OSError, ValueError) as error:
                logger.warning("Kept the previous session image: %s", error)
        self.runtime.images.verify_current(root, check_id, harness)

    async def report_image(
        self,
        identity: Identity,
        registry: WorkspaceRegistry,
        harness: MockHarness,
        *,
        update_pending: bool,
    ) -> None:
        assert self.runtime is not None
        setup = harness.setup
        if harness.name in TESTED_VERSIONS:
            check_id = uuid4()
            self.version_check = check_id.hex
            try:
                follow = not self.machine_checked and not update_pending
                self.machine_checked = True
                await asyncio.to_thread(
                    self.check_images,
                    registry.root,
                    harness.name,
                    check_id,
                    follow=follow,
                )
            except Exception:
                logger.warning("Could not check the harness version of the image.")
            finally:
                self.version_check = None
        report = image_report(self.runtime, registry.root, harness)
        if await send_report(identity, registry.agent_id, report, harness):
            self.reported_setup = setup

    def schedule_client_report(
        self, identity: Identity, registry: WorkspaceRegistry, harness: MockHarness
    ) -> None:
        if self.client_worker is not None and self.client_worker.done():
            self.client_worker.result()
            self.client_worker = None
        # Each pairing reports again, as the platform keeps reports per pairing.
        if self.client_worker is None and self.client_setup is not harness.setup:
            self.client_worker = asyncio.create_task(
                self.report_client(identity, registry.directory, harness)
            )

    async def report_client(
        self, identity: Identity, data_dir: Path, harness: MockHarness
    ) -> None:
        setup = harness.setup
        handover = client_machines.handover(data_dir)
        if handover is None or await report_client(identity, handover, harness):
            self.client_setup = setup

    def prepare_dispatch(
        self, harness: MockHarness, registry: WorkspaceRegistry, messages: list[Message]
    ) -> None:
        harness.manages_memory.update(("sessions", "commands"))
        # Reconnect to running containers before a queued snapshot can begin.
        if not self.next and any(
            msg.type in ("memory backup", "memory restore") for msg in messages
        ):
            sessions_dir = registry.root / "sessions"
            messages.sort(
                key=lambda msg: (
                    msg.type != "sessions" or not (sessions_dir / msg.id.hex).is_dir()
                )
            )
        # Stop cannot queue behind an answer or a lost control confirmation.
        stops: set[str] = set()
        for index, msg in enumerate(messages):
            if msg.type == "sessions" and msg.content.get("action") == "stop":
                target = str(msg.content.get("session_id"))
                if str(msg.id) != target:
                    stops.add(target)
                    messages[index] = replace(msg, key=None)
        polled_stops[registry.agent_id] = stops
        # A steer can be queued behind another control when a saved turn is ready.
        polled_steers[registry.agent_id] = {
            (str(msg.content.get("session_id")), msg.id)
            for msg in messages
            if msg.type == "sessions" and msg.content.get("action") == "steer"
        }

    async def __call__(
        self, harness: MockHarness, messages: list[Message]
    ) -> float | None:
        identity, registry = agent(harness)
        self.prepare_dispatch(harness, registry, messages)
        if self.image_worker is not None and self.image_worker.done():
            self.image_worker.result()
            self.image_worker = None
        self.schedule_client_report(identity, registry, harness)
        if self.runtime is not None and self.image_worker is None:
            if self.reported_setup is not harness.setup:
                update_pending = any(msg.type == "session_image" for msg in messages)
                self.image_worker = asyncio.create_task(
                    self.report_image(
                        identity, registry, harness, update_pending=update_pending
                    )
                )
            # A session start can check and adopt the image on its own.
            elif report_changed(
                registry.agent_id,
                report := image_report(self.runtime, registry.root, harness),
            ):
                self.image_worker = asyncio.create_task(
                    send_report(identity, registry.agent_id, report, harness)
                )
        daily = time.monotonic() >= self.next
        if daily or time.monotonic() >= self.retry_logs:
            await self.reconcile(identity, registry, messages, daily=daily)
        poll_times.seen()
        logins = registry.root / "codex"
        if daily and logins.is_dir() and not logins.is_symlink():
            kept = {
                link.readlink().with_name("auth.json")
                for link in (registry.root / "sessions").glob("*/home/.codex/auth.lock")
                if link.is_symlink()
            }
            if login := machine_login(codex.LOGINS).get("CODEX_AUTH_JSON"):
                kept.add(login_file(registry.root, login))
            for path in logins.iterdir():
                if (
                    re.fullmatch("[0-9a-f]{64}", path.name)
                    and not path.is_symlink()
                    and path / "auth.json" not in kept
                ):
                    await asyncio.to_thread(shutil.rmtree, path)
        return self.next_poll(messages)

    def next_poll(self, messages: list[Message]) -> float | None:
        """Seconds until a poll is needed, for what cannot wait for a wake-up."""
        requests: list[float] = []
        remaining = poll_times.remaining_proof()
        if remaining is not None:
            if remaining > 0:
                requests.append(remaining)
        elif any(msg.type == "client_image" for msg in messages):
            # A new client polls before its update handler starts the proof.
            requests.append(client_update.PROVING_SECONDS)
        if self.image_worker is not None or self.client_worker is not None:
            requests.append(REPORT_RETRY_SECONDS)
        # Dispatch follows this sweep. A run can finish with an unsent log
        # before the next poll, even if the queue is already empty then.
        if any(
            msg.type in ("sessions", "commands")
            and msg.content.get("action") in ("start", "run", "probe", "stop")
            for msg in messages
        ):
            self.logs_pending = True
        if self.logs_pending:
            requests.append(max(0.1, self.retry_logs - time.monotonic()))
        return min(requests, default=None)

    async def reconcile(
        self,
        identity: Identity,
        registry: WorkspaceRegistry,
        messages: list[Message],
        *,
        daily: bool,
    ) -> None:
        try:
            if daily:
                await asyncio.to_thread(registry.recover_checkouts)
            await self.sweep(identity, registry, messages, daily=daily)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            if self.runtime is None:
                raise
            # Abort this poll before dispatch. The client fetches a fresh queue
            # before retrying cleanup, including any newly withdrawn sessions.
            logger.warning(
                "Could not reconcile runtime sessions (%s)", type(error).__name__
            )
            raise httpx2.TransportError("Session runtime unavailable") from error

    async def retire_session(
        self, root: Path, folder: Path, live: Session | None, *, known: bool
    ) -> int | None:
        if live:
            async with live.lock:
                live.state.phase = "finished"
                live.forgotten.set()
            await live.closed.wait()
        await (self.runtime or LocalRuntime)(folder).stop()
        marker = root / "finished" / folder.name
        access = root / "access" / folder.name
        owned = not folder.is_symlink() and (folder / "message.json").is_file()
        remaining = recover_final_log(folder, marker, access) if owned else 0
        if remaining is None:
            self.unmarked_logs.add(folder.name)
            return None
        if remaining:
            if not marker.exists():
                try:
                    await mark_finished(marker, remaining)
                except OSError:
                    # Even on a full disk the pending upload can free space.
                    self.unmarked_logs.add(folder.name)
            return remaining
        if not known:
            marker.unlink(missing_ok=True)
        access.unlink(missing_ok=True)
        if owned:
            await asyncio.to_thread(remove_session, folder)
        return 0

    async def sweep(
        self,
        identity: Identity,
        registry: WorkspaceRegistry,
        messages: list[Message],
        *,
        daily: bool,
    ) -> None:
        known = {msg.id.hex for msg in messages}
        pending: list[tuple[UUID, int | None, bool]] = []
        sessions_dir = registry.root / "sessions"
        names = {
            path.name
            for directory in ("sessions", "processes", "finished", "access")
            for path in (registry.root / directory).glob("*")
            if re.fullmatch("[0-9a-f]{32}", path.name)
        }
        if daily and self.runtime is not None:
            names.update(
                await asyncio.to_thread(self.runtime.sessions, registry.agent_id)
            )
            names.difference_update(
                msg.id.hex
                for msg in messages
                if msg.type in ("session_image", "harness_change", "client_image")
            )
            names.discard(self.version_check or "")
        retry_unmarked, self.unmarked_logs = self.unmarked_logs, set()
        for name in names:
            folder = sessions_dir / name
            marker = registry.root / "finished" / name
            run_id = UUID(name)
            live = active.get((registry.agent_id, run_id))
            if (
                not live
                and marker.is_file()
                and not folder.is_symlink()
                and (folder / "log").is_file()
                and (size := marker.read_text())
            ):
                pending.append((run_id, int(size), daily and name not in known))
                continue
            if (not daily and name not in retry_unmarked) or (
                folder.exists() and name in known
            ):
                continue
            remaining = await self.retire_session(
                registry.root, folder, live, known=name in known
            )
            if remaining != 0:
                pending.append((run_id, remaining, name not in known))
        self.logs_pending = bool(pending)
        if pending and (self.log_worker is None or self.log_worker.done()):
            self.log_worker = asyncio.create_task(
                retry_pending_logs(identity, registry, pending)
            )
        if daily and self.runtime is not None:
            await asyncio.to_thread(
                self.runtime.collect_images, registry.root, refresh=True
            )
        now = time.monotonic()
        self.retry_logs = now + log_interval()
        self.next = now + 86400 if daily else self.next


async def update_image(harness: MockHarness, delivery: Message) -> None:
    runtime = container_runtime()
    if runtime is None or harness.name not in TESTED_VERSIONS:
        raise ValueError("This runner does not support session image updates")
    try:
        update = ImageUpdate.model_validate(delivery.content)
    except ValidationError:
        raise ValueError("Invalid session image update") from None
    if update.model_dump(mode="json")["paired_at"] != harness.setup.get("paired_at"):
        raise ValueError("Session image update belongs to a previous pairing")
    identity, registry = agent(harness)

    def install() -> None:
        with image_changes:
            receipt = registry.root / "last-image-update"
            if not runtime.images.installed(registry.root, delivery.id, update.image):
                runtime.images.install(
                    registry.root, delivery.id, update.image, harness.name
                )
                publish(receipt, delivery.id.hex, durable=True)
            runtime.collect_images(registry.root)

    await asyncio.to_thread(install)
    # Sent before the confirmation, so a report built before the install stays older.
    report = image_report(runtime, registry.root, harness)
    while not await send_report(identity, registry.agent_id, report, harness):
        await asyncio.sleep(REPORT_RETRY_SECONDS)


async def confirm_client_image(
    identity: Identity, handover: client_machines.Handover, harness: MockHarness
) -> None:
    while not await report_client(identity, handover, harness, required=True):
        await asyncio.sleep(REPORT_RETRY_SECONDS)


async def update_client(harness: MockHarness, delivery: Message) -> None:
    try:
        update = ImageUpdate.model_validate(delivery.content)
    except ValidationError:
        raise ValueError("Invalid client image update") from None
    if update.model_dump(mode="json")["paired_at"] != harness.setup.get("paired_at"):
        raise ValueError("Client image update belongs to a previous pairing")
    identity, registry = agent(harness)
    handover = await capable_handover(registry)
    # The client this update started confirms only once it has run for a while: a
    # crash before then rolls the update back. Other messages go on meanwhile.
    if await asyncio.to_thread(handover.awaits_proof, delivery.id):
        await prove(client_update.proving_time(handover.limit))
        # Redelivery retires the rollback guard. Keep it until the profile is saved.
        await confirm_client_image(identity, handover, harness)
        if not await asyncio.to_thread(handover.redelivered, delivery.id):
            raise ValueError("The client update changed during confirmation")
        return
    if await asyncio.to_thread(handover.redelivered, delivery.id):
        await confirm_client_image(identity, handover, harness)
        return
    if has_sessions(registry):
        raise ValueError(SESSIONS_ON_CLIENT)
    probe = registry.root / "sessions" / delivery.id.hex
    record = await asyncio.to_thread(handover.prepare, probe, delivery.id, update.image)
    if record is None:
        await confirm_client_image(identity, handover, harness)
        return
    # A session could have started during the checks.
    if has_sessions(registry):
        raise ValueError(SESSIONS_ON_CLIENT)
    await asyncio.to_thread(handover.begin, record)
    choice = harness_choice.load_choice(registry.directory)
    # The restarted wrapper finds the record and hands over; it never runs the
    # client here again unless the update fails.
    try:
        harness_choice.restart(choice.start if choice else harness.name)
    except OSError:
        handover.records.fail(record, "Could not restart the client")
        raise ValueError("Could not restart the client") from None


async def capable_handover(registry: WorkspaceRegistry) -> client_machines.Handover:
    handover = client_machines.handover(registry.directory)
    if handover is None:
        raise ValueError(
            "This client cannot update itself. Start it with start-docker.sh or "
            "start-kubernetes.yaml of this release."
        )
    if problem := await asyncio.to_thread(handover.problem):
        raise ValueError(problem)
    return handover


async def prove(seconds: float) -> None:
    if seconds <= 0:
        return
    logger.info("Confirming the client update after %s seconds of polling", seconds)
    poll_times.proving = seconds
    try:
        while not poll_times.proven(seconds):
            await asyncio.sleep(PROVING_POLL_SECONDS)
    finally:
        poll_times.proving = None


def has_sessions(registry: WorkspaceRegistry) -> bool:
    finished = registry.root / "finished"
    return any(agent_id == registry.agent_id for agent_id, _ in active) or any(
        (folder / "message.json").is_file() and not (finished / folder.name).exists()
        for folder in (registry.root / "sessions").glob("*")
    )


async def check_harness_ready(
    harness: MockHarness, registry: WorkspaceRegistry, message_id: UUID, name: str
) -> None:
    if has_sessions(registry):
        raise ValueError(
            "A session is running or waiting for an answer on this client. "
            "Change the harness after it ends."
        )
    plugin = PLUGINS.get(name)
    if plugin is None:
        raise ValueError(f"This runner does not support the {name} harness")
    runtime = container_runtime()
    if runtime is None:
        raise ValueError("Changing the harness needs sessions in containers")
    try:
        await asyncio.to_thread(runtime.images.probe, registry.root, message_id, name)
    except (OSError, ValueError) as error:
        image = runtime.images.load(registry.root).image
        raise ValueError(
            f"The session image {image} has no {plugin.TITLE} with a readable "
            f"version: {error}"
        ) from None
    if not machine_login(plugin.LOGINS):
        raise ValueError(missing_login(plugin.TITLE, plugin.LOGINS))
    refuse_login_secrets(harness.secrets, plugin.TITLE, plugin.LOGINS)


async def change_harness(harness: MockHarness, delivery: Message) -> None:
    try:
        change = HarnessChange.model_validate(delivery.content)
    except ValidationError:
        raise ValueError("Invalid harness change") from None
    if change.model_dump(mode="json")["paired_at"] != harness.setup.get("paired_at"):
        raise ValueError("Harness change belongs to a previous pairing")
    _, registry = agent(harness)
    data_dir = registry.directory
    previous = harness_choice.load_choice(data_dir)
    if previous is not None and previous.failed == delivery.id:
        raise ValueError(
            f"The client did not start with the {change.harness} harness "
            f"and went back to {harness.name}"
        )
    # A redelivery after the restart finds the change made.
    if change.harness == harness.name:
        harness_choice.confirm_change(data_dir, delivery.id)
        return
    await check_harness_ready(harness, registry, delivery.id, change.harness)
    start = previous.start if previous else harness.name
    pending = harness_choice.PendingChange(message=delivery.id, previous=harness.name)
    harness_choice.save_choice(
        data_dir,
        harness_choice.HarnessChoice(
            start=start,
            chosen=None if change.harness == start else change.harness,
            pending=pending,
        ),
    )
    # The new process declares the harness, reports its image and confirms this
    # message on redelivery, as after a client update.
    try:
        harness_choice.restart(start)
    except OSError:
        harness_choice.save_choice(data_dir, previous)
        raise ValueError("Could not restart the client") from None


async def execute(
    harness: MockHarness,
    identity: Identity,
    registry: WorkspaceRegistry,
    run_id: UUID,
    message: Start | Run | Probe,
) -> None:
    key = registry.agent_id, run_id
    saved = registry.root / "sessions" / run_id.hex / "message.json"
    if (registry.root / "finished" / run_id.hex).exists():
        return
    if saved.exists():
        message = TypeAdapter(Start | Run).validate_json(read_session_file(saved))
    elif isinstance(message, Probe):
        raise ValueError(SESSION_LOST)
    if key in active:
        await active[key].closed.wait()
        return
    async with runner_client(identity) as client:
        session = Session(harness, registry, client, run_id, message)
        active[key] = session
        try:
            await session.run()
        finally:
            await session.release_memory()
            active.pop(key)
            session.resume_done.set()
            session.closed.set()


async def handle(harness: MockHarness, delivery: Message) -> None:
    identity, registry = agent(harness)
    try:
        message = (
            Run.model_validate(delivery.content)
            if delivery.type == "commands"
            else sessions.validate_python(delivery.content)
        )
    except ValidationError:
        raise ValueError("Invalid runner message") from None
    if isinstance(message, Release):
        await asyncio.gather(
            *(
                other.closed.wait()
                for (agent_id, _), other in active.items()
                if agent_id == registry.agent_id
                and any(w.key in message.keys for w in other.spaces)
            )
        )
        for workspace in message.keys:
            await asyncio.to_thread(registry.release, workspace)
        return
    # Without probe support the platform redelivers the start as a same-ID Stop.
    if (
        isinstance(message, Control)
        and message.action == "stop"
        and message.session_id == delivery.id
    ):
        message = Probe(session_id=delivery.id)
    if isinstance(message, Start | Run) or (
        isinstance(message, Probe) and message.session_id == delivery.id
    ):
        await execute(harness, identity, registry, delivery.id, message)
        return

    session = active.get((registry.agent_id, message.session_id))
    if session and session.forget:
        session.forgotten.set()
        raise ValueError(SESSION_LOST)
    if session is None or (
        isinstance(session.message, Run) and not isinstance(message, Attach)
    ):
        raise ValueError(SESSION_LOST)
    if isinstance(message, Attach):
        await session.terminal.attach(
            identity,
            message.session_id,
            message.connection_id,
            readonly=isinstance(session.message, Run),
        )
    elif not isinstance(message, Probe):
        await session.control(delivery.id, message)
