import json
import os
import re
import shlex
import stat
import sys
from collections.abc import Collection
from contextlib import suppress
from pathlib import Path
from typing import Self

from pydantic import JsonValue

from luml_session_runner.codex_login import login_file, login_values
from luml_session_runner.files import nofollow, publish, read_session_file


def install_shell_filter(folder: Path, module: list[str], *, hook: str = "") -> None:
    prefix = folder / "shell"
    stream = shlex.join([*module, "filter", str(folder)])
    bypass = (
        f'if [[ "$1" == {shlex.quote(hook)} ]]; then exec {hook}; fi\n' if hook else ""
    )
    publish(
        prefix,
        "#!/bin/bash\n"
        f"{bypass}"
        f'{{ /bin/bash -c "$1"; exit $?; }} 2>&1 | {stream}\n'
        'exit "${PIPESTATUS[0]}"\n',
    )
    prefix.chmod(0o700)


class Redactor:
    def __init__(self, secrets: dict[str, str]) -> None:
        self.masks: dict[bytes, bytes] = {}
        self.logins: dict[Path, tuple[int, int] | None] = {}
        self.shared: Path | None = None
        for name, value in secrets.items():
            if value:
                mask = f"[REDACTED:{name}]".encode()
                normalized = value.replace("\r\n", "\n").replace("\r", "\n")
                for form in {value, normalized}:
                    self.masks[form.encode()] = mask
                    # A terminal normally expands newlines on output.
                    self.masks[form.replace("\n", "\r\n").encode()] = mask
                if name == "CODEX_AUTH_JSON":
                    with suppress(ValueError):
                        for token in login_values(value):
                            self.masks[token.encode()] = mask
        self.compile_masks()

    def compile_masks(self) -> None:
        values = sorted(self.masks, key=len, reverse=True)
        self.pattern: re.Pattern[bytes] = re.compile(
            b"|".join(map(re.escape, values)) or b"(?!)"
        )

    def track_login(self, folder: Path, login: str) -> None:
        self.shared = login_file(folder.parents[1], login)
        self.logins = {self.shared: None, folder / "home/.codex/auth.json": None}

    def refresh_login(self) -> None:
        for path, previous in self.logins.items():
            try:
                info = path.lstat()
                if (
                    previous is None
                    and path != self.shared
                    and stat.S_ISLNK(info.st_mode)
                    and path.readlink() == self.shared
                ):
                    continue
                version = info.st_ino, info.st_mtime_ns
                if version == previous:
                    continue
                tokens = login_values(read_session_file(path))
            except (OSError, ValueError) as error:
                if isinstance(error, FileNotFoundError) and previous is None:
                    continue
                raise ValueError("Invalid Codex login") from None
            for token in tokens:
                self.masks[token.encode()] = b"[REDACTED:CODEX_AUTH_JSON]"
            self.compile_masks()
            self.logins[path] = version

    @classmethod
    def from_session(cls, folder: Path, *, withheld: Collection[str] = ()) -> Self:
        """Fails on a missing value, except for names the harness withholds."""
        names = json.loads((folder / "secret-names.json").read_text())
        secrets = {
            name: os.environ[name]
            for name in names
            if name in os.environ or name not in withheld
        }
        masks = cls(secrets)
        if login := secrets.get("CODEX_AUTH_JSON"):
            masks.track_login(folder, login)
        return masks

    def text(self, value: str) -> str:
        self.refresh_login()
        return self.pattern.sub(lambda m: self.masks[m[0]], value.encode()).decode()

    def failure_reason(self, reason: str) -> str:
        try:
            return self.text(reason)
        except ValueError:
            return "Invalid Codex login"

    def json(self, value: JsonValue) -> JsonValue:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.json(item) for item in value]
        if isinstance(value, dict):
            result = {self.text(k): self.json(v) for k, v in value.items()}
            if len(result) != len(value):
                raise ValueError("Duplicate report keys after redaction")
            return result
        return value

    def chunk(self, data: bytes, *, final: bool, skip: int = 0) -> tuple[bytes, bytes]:
        """Keep a possible secret prefix until the next read, even across uploads."""
        try:
            self.refresh_login()
        except ValueError:
            # Never forward an unfiltered block, even during failure delivery.
            return (
                b"[REDACTED: invalid Codex login]" if len(data) > skip else b""
            ), b""
        if not self.masks:
            return data[skip:], b""
        end = len(data)
        if not final:
            for value in self.masks:
                start = max(0, len(data) - len(value) + 1)
                while (start := data.find(value[:1], start, end)) != -1:
                    if value.startswith(data[start:]):
                        end = start
                        break
                    start += 1
        output = bytearray()
        previous = skip
        for match in self.pattern.finditer(data):
            if match.start() >= end:
                break
            if match.end() <= skip:
                continue
            output.extend(data[previous : match.start()])
            output.extend(self.masks[match[0]])
            previous = match.end()
            end = max(end, previous)
        output.extend(data[previous:end])
        return bytes(output), data[end:]

    def filter_stream(self, folder: Path) -> None:
        tail = b""
        newline = True
        # A stopped or background command may never get a completion callback.
        with open(folder / "events", "ab", opener=nofollow) as log:
            while True:
                data = os.read(sys.stdin.fileno(), 16384)
                safe, tail = self.chunk(tail + data, final=not data)
                if safe:
                    log.write(safe)
                    log.flush()
                    newline = safe.endswith(b"\n")
                    sys.stdout.buffer.write(safe)
                    sys.stdout.buffer.flush()
                if not data:
                    break
            if not newline:
                log.write(b"\n")
