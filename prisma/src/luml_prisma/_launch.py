"""Start the staged client with access to locally installed handler packages."""

import logging
import os
import re
import sys
import threading
from importlib.metadata import distribution
from pathlib import Path
from typing import Never

STARTUP_DEADLINE_SECONDS = 300


def diagnostic(detail: str, *, limit: int = 1500) -> str:
    detail = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", detail[:8192])
    detail = re.sub(r"(?i)\b[a-z][a-z0-9+.-]*://\S+", "[URL]", detail)
    detail = re.sub(r"pair_[A-Za-z0-9_-]+", "[redacted]", detail)
    detail = re.sub(
        r"(?i)\b((?:bearer|basic)\s+|[\w-]*(?:password|token|secret|api[_-]?key)"
        r"\s*[:=]\s*)\S+",
        r"\1[redacted]",
        detail,
    )
    printable = "".join(char if char.isprintable() else " " for char in detail)
    return " ".join(printable.split())[-limit:]


def _fall_back(release: Path, version: str, message: str, reason: str) -> Never:
    logging.error("Client %s could not start: %s", version, reason)
    if message == "resume":
        active = release.parent / "active"
        previous = release.parent / "previous"
        try:
            fallback = previous.read_text()
        except (OSError, UnicodeError):
            fallback = None
        if fallback and fallback != version:
            previous.replace(active)
        else:
            active.unlink(missing_ok=True)
    else:
        os.environ["LUML_PRISMA_FAILED_UPDATE"] = message
        os.environ["LUML_PRISMA_UPDATE_REASON"] = reason
    os.execv(
        sys.executable,
        [sys.executable, "-P", "-m", "luml_prisma.client", *sys.argv[1:]],
    )


def _expire(release: Path, version: str, message: str) -> None:
    # Whoever removes the marker first decides: a client that has just started, or
    # this deadline.
    if os.environ.pop("LUML_PRISMA_STARTING", None):
        reason = f"The client did not start within {STARTUP_DEADLINE_SECONDS} seconds"
        _fall_back(release, version, message, reason)


def main() -> None:
    release = Path(sys.argv.pop(1))
    version = sys.argv.pop(1)
    message = sys.argv.pop(1)
    sys.argv[0] = "luml-prisma"
    sys.path.insert(0, str(release))
    os.environ["LUML_PRISMA_STARTING"] = version
    if message and message != "resume":
        deadline = threading.Timer(
            STARTUP_DEADLINE_SECONDS, _expire, (release, version, message)
        )
        deadline.daemon = True
        deadline.start()
    try:
        from packaging.version import Version

        from luml_prisma import client
        from luml_prisma.version import __version__

        installed = distribution("luml-prisma")
        if (
            Path(client.__file__).resolve().parents[1] != release
            or Path(str(installed.locate_file(""))).resolve() != release
            or Version(installed.version) != Version(version)
            or Version(__version__) != Version(version)
        ):
            raise RuntimeError(
                "The installed client does not match the requested release"
            )
        client.main()
        if message and "LUML_PRISMA_STARTING" in os.environ:
            raise RuntimeError("The client exited before its first successful poll")
    except (Exception, SystemExit) as exc:
        # On a later restart, an exit the client chose (wrong arguments, a refused
        # key, another agent's data directory) says nothing about the release.
        restart_refused = message == "resume" and isinstance(exc, SystemExit)
        if (
            not message
            or restart_refused
            or not os.environ.pop("LUML_PRISMA_STARTING", None)
        ):
            raise
        cause = exc.__context__ if isinstance(exc, SystemExit) else None
        _fall_back(
            release,
            version,
            message,
            diagnostic(str(cause or exc) or type(exc).__name__),
        )


if __name__ == "__main__":
    main()
