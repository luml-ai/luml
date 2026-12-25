import asyncio
import signal
from pathlib import Path
from uuid import uuid4

from luml_session_runner import docker


async def main() -> None:
    assert docker.enabled()
    root = Path("/data")
    (root / "identity.json").write_text("client only")
    agent = root / uuid4().hex
    workspace = agent / "workspaces" / "repo"
    workspace.mkdir(parents=True)
    folder = agent / "sessions" / uuid4().hex
    (folder / "home").mkdir(parents=True)
    (folder / "skills").mkdir()
    (folder / "secret-names.json").write_text('["PRIVATE"]')
    runtime = docker.DockerRuntime(folder, [workspace], root / "memory")
    runtime.environment = {"PRIVATE": "only-inside"}
    try:
        runtime.start(
            workspace,
            ["/bin/sh", "-c", 'echo "$PRIVATE"; read -r answer; echo "got $answer"'],
        )
        assert runtime.execute(["id", "-u"]).strip() != b"0"
        runtime.execute(
            [
                "/bin/sh",
                "-ec",
                "test ! -e /data/identity.json && test ! -e /var/run/docker.sock && "
                'test ! -w "$HOME/../skills" && '
                'touch "$HOME/file" file /data/memory/note '
                "&& git --version && uv --version && claude --version",
            ]
        )
        await runtime.send_signal(signal.SIGSTOP)
        await runtime.send_signal(signal.SIGCONT)
        async with (
            asyncio.timeout(15),
            runtime.attach(readonly=False) as (output, write, _),
        ):
            transcript = b""
            async for data in output:
                assert isinstance(data, bytes)
                transcript += data
                if b"[REDACTED:PRIVATE]" in transcript:
                    await write(b"answer\r")
                    break
            async for data in output:
                assert isinstance(data, bytes)
                transcript += data
                if b"got answer" in transcript:
                    break
            assert b"got answer" in transcript
            assert b"[REDACTED:PRIVATE]" in transcript
            assert b"only-inside" not in transcript
        assert (workspace / "file").is_file()
        assert (folder / "home" / "file").is_file()
        assert (root / "memory" / "note").is_file()
    finally:
        await runtime.stop()


if __name__ == "__main__":
    asyncio.run(main())
