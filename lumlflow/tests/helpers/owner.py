import subprocess
import sys
import textwrap
from pathlib import Path

# Another lumlflow: opens the notebook, says so with its own pid, and holds it
# until told to close (or until it is killed). The pid comes from the child
# itself: on Windows a venv's python.exe is a launcher that runs the real
# interpreter as its own child, so Popen.pid is not the pid that holds the lock.
_OWNER = textwrap.dedent(
    """
    import os
    import sys
    from pathlib import Path
    from lumlflow.flow.store.flowstore import FlowStore

    store = FlowStore.open(Path(sys.argv[1]))
    print("open", os.getpid(), flush=True)
    sys.stdin.readline()
    store.close()
    print("closed", flush=True)
    sys.stdin.readline()
    """
)


class Owner:
    def __init__(self, flow_dir: Path) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-c", _OWNER, str(flow_dir)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        opened = self._read().split()
        assert opened[:1] == ["open"] and len(opened) == 2, opened
        self.pid = int(opened[1])

    def close_store(self) -> None:
        self._send()
        self._expect("closed")

    def kill(self) -> None:
        # SIGKILL on POSIX: nothing of the owner runs on the way out.
        self.process.kill()
        self.process.wait(timeout=10)

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=10)

    def _send(self) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write("\n")
        self.process.stdin.flush()

    def _expect(self, line: str) -> None:
        assert self._read() == line

    def _read(self) -> str:
        assert self.process.stdout is not None
        return self.process.stdout.readline().strip()
