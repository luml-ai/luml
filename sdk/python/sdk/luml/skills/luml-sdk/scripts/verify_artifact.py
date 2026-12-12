"""Load a LUML model artifact in a fresh environment and run it on sample inputs.

The environment holds only the pip dependencies the artifact declares, and the
model runs from an empty temporary directory with PYTHONPATH cleared, so a local
module or package that was not bundled fails here instead of after deployment.

    python verify_artifact.py model.luml inputs.json [--accelerator cpu|cuda]

`inputs.json` maps each input name to a list of values, e.g. {"x": [1.0, 2.0]}.
Needs `uv` on PATH.
"""

# ruff: noqa: T201  (a command-line script: its output is the report)

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

RUNNER = """
import json, sys
from fnnx.runtime import Runtime
inputs = json.loads(open(sys.argv[2]).read())
outputs = Runtime(sys.argv[1], device_map=sys.argv[3]).compute(
    inputs, dynamic_attributes={}
)
def plain(value):
    return value.tolist() if hasattr(value, "tolist") else str(value)
print(json.dumps(outputs, default=plain))
"""


def environment_spec(artifact: Path) -> dict[str, Any]:
    with tarfile.open(artifact) as archive:
        member = archive.extractfile("env.json")
        if member is None:
            raise SystemExit(f"{artifact} has no env.json")
        spec: dict[str, Any] = json.load(member)
    return spec.get("python3::conda_pip", spec)


def requirements_text(spec: dict[str, Any], accelerator: str = "cpu") -> str:
    if accelerator not in ("cpu", "cuda"):
        raise ValueError("accelerator must be cpu or cuda")
    system = platform.system().lower()
    machine = platform.machine().lower()
    lines = []
    pip_arguments: set[str] = set()
    dependencies: list[dict[str, Any]] = spec.get("dependencies") or [
        {"package": "fnnx[core]"}
    ]
    for dependency in dependencies:
        condition = dependency.get("condition") or {}
        if condition.get("os") and system not in [
            value.lower() for value in condition["os"]
        ]:
            continue
        if condition.get("platform") and not any(
            value.lower() in machine for value in condition["platform"]
        ):
            continue
        if condition.get("accelerator") and accelerator not in [
            value.lower() for value in condition["accelerator"]
        ]:
            continue
        if (
            arguments := dependency.get("extra_pip_args")
        ) and arguments not in pip_arguments:
            # index options apply only on their own requirement-file lines
            lines.append(arguments)
            pip_arguments.add(arguments)
        lines.append(dependency["package"])
    return "\n".join(lines) + "\n"


def uv_commands(
    spec: dict[str, Any], requirements: Path, venv: Path
) -> list[list[str]]:
    python_version = ".".join(str(spec.get("python_version") or "3.12").split(".")[:2])
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return [
        ["uv", "venv", "--python", python_version, str(venv)],
        ["uv", "pip", "install", "--python", str(python), "-r", str(requirements)],
    ]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("--accelerator", choices=("cpu", "cuda"), default="cpu")
    if not argv:
        print(__doc__)
        return 2
    args = parser.parse_args(argv)
    if shutil.which("uv") is None:
        print("uv is required: pip install uv")
        return 2
    artifact, inputs = args.artifact.resolve(), args.inputs.resolve()
    spec = environment_spec(artifact)
    if spec.get("build_dependencies"):
        print("note: conda build dependencies are not installed by this check")
    environment = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    with tempfile.TemporaryDirectory() as empty_directory:
        requirements = Path(empty_directory) / "requirements.txt"
        requirements.write_text(requirements_text(spec, args.accelerator))
        venv = Path(empty_directory) / "venv"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        commands = [
            *uv_commands(spec, requirements, venv),
            [
                str(python),
                "-I",
                "-c",
                RUNNER,
                str(artifact),
                str(inputs),
                args.accelerator,
            ],
        ]
        for command in commands:
            result = subprocess.run(
                command,
                cwd=empty_directory,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                print(result.stderr.strip()[-3000:])
                print(
                    "FAILED: the artifact does not load or run in a fresh environment"
                )
                return 1
    print(result.stdout.strip())
    print("OK: the artifact runs in a fresh environment")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
