import os
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from pydantic import ValidationError

from lumlflow.flow.atomic import fsync_dir
from lumlflow.flow.errors import FlowError, JournalCorruption
from lumlflow.flow.store.models import Transaction

_SCAN_CHUNK_BYTES = 64 * 1024


class Journal:
    def __init__(self, path: Path) -> None:
        self.path = path
        # The journal's size after this handle's last append: anything else
        # means someone else wrote it meanwhile.
        self._size: int | None = None

    def ensure(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()
            fsync_dir(self.path.parent)

    def append(self, transaction: Transaction) -> None:
        line = transaction.to_line()
        with self.path.open("ab", buffering=0) as handle:
            handle.seek(0, os.SEEK_END)
            original_size = handle.tell()
            try:
                written = handle.write(line)
                if written != len(line):
                    raise OSError(
                        f"journal append wrote {written} of {len(line)} bytes"
                    )
                os.fsync(handle.fileno())
            except BaseException:
                handle.truncate(original_size)
                os.fsync(handle.fileno())
                raise
        self._size = original_size + len(line)

    def check_tail(self, step: int) -> None:
        """Refuse to write `step` when the journal already reaches it: a writer
        this handle does not know of moved it on, and a step that goes
        backwards would leave the notebook impossible to open."""
        size = self.path.stat().st_size if self.path.exists() else 0
        if size == self._size:
            return
        tail = self.last_step()
        if tail >= step:
            raise JournalMoved(step=step, tail=tail)

    def replay(self) -> Iterator[Transaction]:
        if not self.path.exists():
            return
        previous_step = 0
        created = False
        with self.path.open("rb") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                transaction = _parse(line, number)
                if previous_step == 0:
                    created = _creates_the_flow(transaction)
                if transaction.step <= previous_step:
                    raise _steps_backwards(self.path, number, repairable=created)
                previous_step = transaction.step
                yield transaction

    def since(self, step: int) -> Iterator[Transaction]:
        for transaction in self.replay():
            if transaction.step > step:
                yield transaction

    def last_step(self) -> int:
        size = self.path.stat().st_size if self.path.exists() else 0
        if size == 0:
            return 0
        with self.path.open("rb") as handle:
            start = _rfind_newline(handle, size - 1) + 1
            handle.seek(start)
            line = handle.read(size - start)
        return _parse(line, 0).step

    def repair(self) -> int:
        size = self.path.stat().st_size if self.path.exists() else 0
        if size == 0:
            return 0
        with self.path.open("rb+") as handle:
            handle.seek(size - 1)
            if handle.read(1) == b"\n":
                return 0
            keep = _rfind_newline(handle, size) + 1
            handle.truncate(keep)
            handle.flush()
            os.fsync(handle.fileno())
        return size - keep

    def entries(self) -> list[tuple[bytes, Transaction]]:
        """Every whole line with what it holds, a torn trailing line left out.
        Reads only: nothing on disk changes."""
        if not self.path.exists():
            return []
        body = self.path.read_bytes()
        if not body.endswith(b"\n"):
            body = body[: body.rfind(b"\n") + 1]
        return [
            (line + b"\n", _parse(line, number))
            for number, line in enumerate(body.split(b"\n"), start=1)
            if line.strip()
        ]


class JournalMoved(FlowError):
    def __init__(self, *, step: int, tail: int) -> None:
        super().__init__(
            f"the journal already reaches step {tail}, so step {step} would go "
            "backwards"
        )
        self.step = step
        self.tail = tail


def _creates_the_flow(transaction: Transaction) -> bool:
    return any(op.op == "flow_init" for op in transaction.ops)


def _steps_backwards(path: Path, number: int, *, repairable: bool) -> JournalCorruption:
    if not repairable:
        return JournalCorruption(f"{path}: line {number} steps backwards")
    return JournalCorruption(
        f"{path}: line {number} steps backwards. "
        f"`lumlflow flow repair {path.parent.parent}` recovers the notebook",
        repairable=True,
    )


def _parse(line: bytes, number: int) -> Transaction:
    try:
        return Transaction.from_line(line)
    except ValidationError as error:
        unknown_op = _unknown_op(error)
        if unknown_op is not None:
            raise FlowError(
                f"unknown journal op `{unknown_op}` at line {number}"
            ) from error
        raise JournalCorruption(f"unreadable transaction at line {number}") from error


def _unknown_op(error: ValidationError) -> str | None:
    for detail in error.errors():
        context = detail.get("ctx")
        if (
            detail["type"] == "union_tag_invalid"
            and detail["loc"][:1] == ("ops",)
            and isinstance(context, dict)
            and context.get("discriminator") == "'op'"
        ):
            return str(context["tag"])
    return None


def _rfind_newline(handle: BinaryIO, limit: int) -> int:
    position = limit
    while position > 0:
        start = max(0, position - _SCAN_CHUNK_BYTES)
        handle.seek(start)
        block = handle.read(position - start)
        index = block.rfind(b"\n")
        if index != -1:
            return start + index
        position = start
    return -1
