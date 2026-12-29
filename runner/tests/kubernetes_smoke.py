import asyncio
import shutil
import signal
from pathlib import Path
from uuid import uuid4

from luml_session_runner.kubernetes import KubernetesRuntime


async def main() -> None:
    agent = Path("/data") / uuid4().hex
    workspace = agent / "workspaces" / "repo"
    workspace.mkdir(parents=True)
    memory = agent / "memory"
    memory.mkdir()
    folder = agent / "sessions" / uuid4().hex
    (folder / "home").mkdir(parents=True)
    (folder / "skills").mkdir()
    (folder / "secret-names.json").write_text('["PRIVATE"]')
    runtime = KubernetesRuntime(folder, [workspace], memory, "scripted")
    runtime.environment = {"PRIVATE": "only-inside"}
    try:
        runtime.start(
            workspace,
            [
                "/bin/sh",
                "-ec",
                'read -r answer; echo "got $answer $PRIVATE"; read -r end',
            ],
        )
        assert runtime.execute(["id", "-u"]).strip() != b"0"
        runtime.execute(
            [
                "/bin/sh",
                "-ec",
                "test ! -e /data/identity.json && test ! -e /var/run/docker.sock && "
                "test ! -e /var/run/secrets/kubernetes.io/serviceaccount/token && "
                'test ! -w "$HOME/../skills" && '
                f'touch "$HOME/file" file {memory}/note '
                "&& git --version && uv --version && claude --version",
            ]
        )
        await runtime.send_signal(signal.SIGSTOP)
        await runtime.send_signal(signal.SIGCONT)
        async with (
            asyncio.timeout(15),
            runtime.attach(readonly=False) as (output, write, _),
        ):
            await write(b"answer\r")
            transcript = b""
            async for data in output:
                assert isinstance(data, bytes)
                transcript += data
                if b"got answer [REDACTED:PRIVATE]" in transcript:
                    break
            assert b"got answer [REDACTED:PRIVATE]" in transcript
            assert b"only-inside" not in transcript
        assert (workspace / "file").is_file()
        assert (folder / "home" / "file").is_file()
        assert (memory / "note").is_file()
    finally:
        await runtime.stop()
        shutil.rmtree(agent)


if __name__ == "__main__":
    asyncio.run(main())
