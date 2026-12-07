"""Start the staged client with access to locally installed handler packages."""

import logging
import os
import re
import sys
from importlib.metadata import distribution
from pathlib import Path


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


def main() -> None:
    release = Path(sys.argv.pop(1))
    version = sys.argv.pop(1)
    message = sys.argv.pop(1)
    sys.argv[0] = "luml-prisma"
    sys.path.insert(0, str(release))
    os.environ["LUML_PRISMA_STARTING"] = version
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
        if not message or not os.environ.pop("LUML_PRISMA_STARTING", None):
            raise
        cause = exc.__context__ if isinstance(exc, SystemExit) else None
        reason = diagnostic(str(cause or exc) or type(exc).__name__)
        logging.error("Client %s could not start: %s", version, reason)
        if message == "resume":
            active = release.parent / "active"
            previous = release.parent / "previous"
            if previous.exists() and previous.read_text() != version:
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


if __name__ == "__main__":
    main()
