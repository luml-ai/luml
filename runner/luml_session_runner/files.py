import fcntl
import os
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from luml_runner_protocol import Asked, Receipt

SKILL_STAGING_PREFIX = ".skills-"


def nofollow(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW)


def read_session_file(path: Path, *, errors: str = "strict") -> str:
    # A link in the shared folder could resolve to client-only data on this side.
    with open(path, opener=nofollow, newline="", errors=errors) as stream:
        return stream.read()


def publish(path: Path, text: str, *, durable: bool = False) -> None:
    """Replace the file at once; durable: also survive a power loss."""
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete_on_close=False
    ) as file:
        file.write(text)
        if durable:
            file.flush()
            os.fsync(file.fileno())
        file.close()
        Path(file.name).replace(path)
    if durable:
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def wait_for(path: Path) -> str:
    while not path.exists():
        time.sleep(0.02)
    return path.read_text()


def emit(folder: Path, text: str, *, terminal: bool = True) -> None:
    with open(folder / "events", "a", opener=nofollow) as log:
        log.write(text + "\n")
    if terminal:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def pending_inputs(folder: Path) -> bool:
    return (
        (folder / "resume").exists()
        or (folder / "resume.reading").exists()
        or any((folder / "inputs").glob("*.txt"))
    )


def wait_for_feedback(folder: Path) -> str | None:
    turn = folder / "turn"
    turn_id = str(uuid4())
    feedback = folder / f"{turn_id}.feedback"
    publish(turn, turn_id)
    while not feedback.exists():
        if pending_inputs(folder):
            turn.unlink()
            return None
        time.sleep(0.02)
    text = feedback.read_text()
    emit(folder, text, terminal=False)
    return text


def read_inputs(folder: Path, *, terminal: bool = True) -> str:
    texts: list[str] = []
    # Claude can finish several tool calls concurrently.
    with (folder / "inputs.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        resume = folder / "resume"
        reading = folder / "resume.reading"
        if not reading.exists() and resume.is_file():
            # The next interrupt can arrive between reading and removing this file.
            resume.replace(reading)
        if reading.is_file():
            text = read_session_file(reading)
            emit(folder, text, terminal=terminal)
            texts.append(text)
            reading.unlink()
        for path in sorted((folder / "inputs").glob("*.txt")):
            message_id = UUID(path.stem)
            receipt = Receipt(kind="read", message_id=message_id, event_id=message_id)
            text = path.read_text()
            emit(folder, text, terminal=terminal)
            texts.append(text)
            publish(
                folder / "receipts" / f"{message_id}.json", receipt.model_dump_json()
            )
            path.rename(path.with_suffix(".read"))
    return "\n".join(texts)


def read_after_commands(folder: Path, *, wait: bool) -> str:
    # Unified exec can yield to another tool while a command is still running.
    with (folder / "commands.lock").open("a") as commands:
        try:
            fcntl.flock(commands, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            return ""
        return read_inputs(folder, terminal=False)


def read_context(folder: Path, *, wait: bool = False) -> str:
    texts: list[str] = []
    with (folder / "questions.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        request = folder / "ask.json"
        context = folder / "question-context"
        if request.exists():
            question = Asked.model_validate_json(read_session_file(request))
            question.event_id = uuid4()
            request.unlink()
            if inputs := read_after_commands(folder, wait=wait):
                # Parking kills this hook before it can return the inputs to the model.
                publish(context, inputs)
            emit(folder, question.text, terminal=False)
            publish(folder / "question.json", question.model_dump_json())
            answer = wait_for(folder / f"{question.event_id}.answer")
            emit(folder, answer, terminal=False)
            texts.append(answer)
        if context.is_file():
            texts.insert(0, read_session_file(context))
            context.unlink()
        if inputs := read_after_commands(folder, wait=wait):
            texts.append(inputs)
    return "\n".join(texts)


def turn_feedback(folder: Path) -> str:
    return (
        read_context(folder)
        or wait_for_feedback(folder)
        or read_context(folder, wait=True)
    )


def remove_tree(folder: Path, *, marker: str | None = None) -> None:
    folder.chmod(0o700, follow_symlinks=False)
    for path in folder.iterdir():
        if path.name == marker:
            continue
        if path.is_dir(follow_symlinks=False):
            remove_tree(path)
        else:
            path.unlink()
    if marker:
        (folder / marker).unlink(missing_ok=True)
    folder.rmdir()


def remove_session(folder: Path) -> None:
    remove_tree(folder, marker="message.json")
