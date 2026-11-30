import subprocess
import sys
import textwrap
from pathlib import Path

# Another lumlflow: opens the notebook, says so, and holds it until told to
# close (or until it is killed).
_OWNER = textwrap.dedent(
    """
    import sys
    from pathlib import Path
    from lumlflow.flow.store.flowstore import FlowStore

    store = FlowStore.open(Path(sys.argv[1]))
    print("open", flush=True)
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
        self._expect("open")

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
        assert self.process.stdout is not None
        assert self.process.stdout.readline().strip() == line
