import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def build_wheel(
    wheel_directory: str,
    config_settings: dict[str, str | list[str]] | None = None,
    metadata_directory: str | None = None,
) -> str:
    # Backport the poll hook to the pinned client without editing prisma/
    root = Path(__file__).resolve().parent
    source = root.parents[1] / "prisma"
    output = Path(wheel_directory).resolve()
    with TemporaryDirectory() as temp:
        stage = Path(temp)
        shutil.copy(source / "pyproject.toml", stage)
        shutil.copy(source / "README.md", stage)
        shutil.copytree(source / "src", stage / "src")
        messages = stage / "src/luml_prisma/messages.py"
        if "luml_prisma.poll_handlers" not in messages.read_text():
            subprocess.run(
                ["patch", "-Np1", "-i", root / "poll.patch"], cwd=stage, check=True
            )
        subprocess.run(
            [sys.executable, "-m", "hatchling", "build", "-t", "wheel", "-d", output],
            cwd=stage,
            check=True,
        )
    return next(output.glob("luml_prisma-*.whl")).name
