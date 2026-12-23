"""Start the client with the harness chosen on the agent's profile."""

import argparse
import json
import logging
import os
import signal
import sys
from importlib.metadata import version
from pathlib import Path
from types import FrameType
from typing import Never
from uuid import UUID, uuid4

from luml_prisma import client
from pydantic import ValidationError

from luml_runner_protocol import Payload
from luml_session_runner import client_machines
from luml_session_runner.client_update import CAPABILITY
from luml_session_runner.files import publish

CHOICE_FILE = "harness.json"
# Starts with a choice the client has not confirmed yet; the last one goes back.
UNCONFIRMED_STARTS = 3


class PendingChange(Payload):
    message: UUID
    previous: str
    starts: int = 0


class HarnessChoice(Payload):
    # The --harness-name value of the last start: a different one is the operator's
    # newer choice and drops the one made on the profile.
    start: str
    chosen: str | None = None
    pending: PendingChange | None = None
    # The change the client went back from: its redelivery fails, not tries again.
    failed: UUID | None = None


def load_choice(data_dir: Path) -> HarnessChoice | None:
    try:
        return HarnessChoice.model_validate_json((data_dir / CHOICE_FILE).read_bytes())
    except OSError, ValidationError:
        return None


def save_choice(data_dir: Path, choice: HarnessChoice | None) -> None:
    if choice is None:
        (data_dir / CHOICE_FILE).unlink(missing_ok=True)
    else:
        publish(data_dir / CHOICE_FILE, choice.model_dump_json())


def effective_harness(data_dir: Path, start: str) -> str:
    saved = load_choice(data_dir)
    if saved is None or saved.start != start:
        if data_dir.is_dir():
            save_choice(data_dir, HarnessChoice(start=start))
        return start
    if saved.pending is not None:
        saved = counted_start(saved, saved.pending)
        save_choice(data_dir, saved)
    return saved.chosen or start


def counted_start(choice: HarnessChoice, pending: PendingChange) -> HarnessChoice:
    starts = pending.starts + 1
    if starts < UNCONFIRMED_STARTS:
        counted = pending.model_copy(update={"starts": starts})
        return choice.model_copy(update={"pending": counted})
    logging.warning(
        "The client did not start with the harness %s, going back to %s",
        choice.chosen or choice.start,
        pending.previous,
    )
    previous = None if pending.previous == choice.start else pending.previous
    return HarnessChoice(start=choice.start, chosen=previous, failed=pending.message)


def confirm_change(data_dir: Path, message: UUID) -> None:
    saved = load_choice(data_dir)
    if saved is None or saved.pending is None or saved.pending.message != message:
        return
    try:
        save_choice(data_dir, saved.model_copy(update={"pending": None}))
    except OSError as error:
        logging.warning("Could not confirm the harness change: %s", error)


def with_option(args: list[str], option: str, value: str) -> list[str]:
    kept: list[str] = []
    value_follows = False
    for arg in args:
        if value_follows:
            value_follows = False
        elif arg == option:
            value_follows = True
        elif not arg.startswith(f"{option}="):
            kept.append(arg)
    # The client's parser keeps the last value of an option.
    return [*kept, option, value]


def with_harness(args: list[str], name: str) -> list[str]:
    return with_option(args, "--harness-name", name)


def with_capability(args: list[str], name: str | None) -> list[str]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--capabilities")
    declared = parser.parse_known_args(args)[0].capabilities
    try:
        capabilities = json.loads(declared)
    except TypeError, ValueError:
        return args
    if not isinstance(capabilities, dict):
        return args
    if name:
        capabilities[name] = {"version": 1}
    sessions = capabilities.get("sessions")
    if isinstance(sessions, dict):
        # Report sequences restart with the process, including after rollback.
        sessions["image_reporter"] = uuid4().hex
    elif not name:
        return args
    return with_option(args, "--capabilities", json.dumps(capabilities))


def start_options(args: list[str]) -> tuple[Path, str]:
    # The same options and defaults as the luml-prisma client.
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--data-dir", type=Path, default=Path.home() / ".luml/prisma/client"
    )
    parser.add_argument("--harness-name", default="mock")
    options, _ = parser.parse_known_args(args)
    return options.data_dir, options.harness_name


def check_report() -> str:
    """What a client update checks before it starts this image as the client."""
    from luml_prisma.version import __version__

    import luml_session_runner.runner  # noqa: F401

    return json.dumps(
        {
            "client": __version__,
            "runner": version("luml-session-runner"),
            CAPABILITY: 1,
        }
    )


def restart(start: str) -> Never:
    """Replace this process with a fresh start, as the operator started it."""
    args = with_harness(sys.argv[1:], start)
    module = [sys.executable, "-P", "-m", "luml_session_runner.harness_choice"]
    # Held back over the fresh start: until its handler is set again, a stop signal
    # would end the process as failed.
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        os.execv(sys.executable, [*module, *args])
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})


def end_on_stop(signum: int, frame: FrameType | None) -> None:
    # Ended by the signal, the client would leave its pod or container as failed
    # when the Deployment replaces it or the operator stops it.
    os._exit(0)


def main() -> None:
    args = sys.argv[1:]
    if "--check" in args:
        print(check_report())  # noqa: T201
        return
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if "--guard" in args:
        client_machines.run_guard(args[args.index("--guard") + 1])
        return
    # Not for the guard: a guard pod that ends well would end its Job.
    signal.signal(signal.SIGTERM, end_on_stop)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})
    data_dir, start = start_options(args)
    # Before the harness choice: a client standing by never counts as a start.
    args = with_capability(
        args, CAPABILITY if client_machines.settle(data_dir) else None
    )
    sys.argv[1:] = args
    try:
        harness = effective_harness(data_dir, start)
    except OSError as error:
        logging.warning("Using the harness %s: %s", start, error)
        harness = start
    if harness != start:
        sys.argv[1:] = with_harness(args, harness)
    client.main()


if __name__ == "__main__":
    main()
