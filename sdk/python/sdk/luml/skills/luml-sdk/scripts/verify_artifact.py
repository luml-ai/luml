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
import re
import shlex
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


def requirement_groups(
    spec: dict[str, Any], accelerator: str = "cpu"
) -> list[tuple[str, list[str]]]:
    """The selected requirements grouped by their pip arguments ("" for none)."""
    if accelerator not in ("cpu", "cuda"):
        raise ValueError("accelerator must be cpu or cuda")
    system = platform.system().lower()
    machine = platform.machine().lower()
    groups: dict[str, list[str]] = {}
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
        arguments = (dependency.get("extra_pip_args") or "").strip()
        groups.setdefault(arguments, []).append(dependency["package"])
    return list(groups.items())


def split_pip_arguments(arguments: str) -> tuple[list[str], list[str]]:
    """Split pip arguments into install options and per-requirement hashes."""
    tokens = shlex.split(arguments)
    options: list[str] = []
    hashes: list[str] = []
    position = 0
    while position < len(tokens):
        token = tokens[position]
        if token.startswith("--hash="):
            hashes.append(token)
        elif token == "--hash" and position + 1 < len(tokens):
            position += 1
            hashes.append(f"--hash={tokens[position]}")
        else:
            options.append(token)
        position += 1
    return options, hashes


def package_name(requirement: str) -> str:
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    return re.sub(r"[-_.]+", "-", match.group(1)).lower() if match else ""


def venv_command(spec: dict[str, Any], venv: Path) -> list[str]:
    python_version = ".".join(str(spec.get("python_version") or "3.12").split(".")[:2])
    return ["uv", "venv", "--python", python_version, str(venv)]


def run(
    command: list[str], directory: Path, environment: dict[str, str] | None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=directory,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def install_requirements(
    python: Path,
    groups: list[tuple[str, list[str]]],
    directory: Path,
    environment: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Install each group of requirements with its own pip arguments.

    Index options act on a whole install, so every group sharing pip arguments is
    installed on its own with those arguments, and the requirements without any
    come last from the default index. Packages already installed from their own
    index are pinned as constraints of every later install, so none replaces them.
    """
    result = subprocess.CompletedProcess[str]([], 0, "", "")
    constraints = directory / "constraints.txt"
    pinned: list[str] = []
    ordered = [group for group in groups if group[0]]
    ordered += [group for group in groups if not group[0]]
    for number, (arguments, packages) in enumerate(ordered):
        options, hashes = split_pip_arguments(arguments)
        requirements = directory / f"requirements-{number}.txt"
        requirements.write_text(
            "".join(" ".join([package, *hashes]) + "\n" for package in packages)
        )
        result = run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(python),
                "-r",
                str(requirements),
                *(["-c", str(constraints)] if pinned else []),
                *options,
            ],
            directory,
            environment,
        )
        if result.returncode != 0 or not arguments:
            return result
        freeze = run(
            ["uv", "pip", "freeze", "--python", str(python)], directory, environment
        )
        if freeze.returncode != 0:
            return freeze
        names = {package_name(package) for package in packages}
        pinned += [
            line for line in freeze.stdout.splitlines() if package_name(line) in names
        ]
        constraints.write_text("".join(line + "\n" for line in pinned))
    return result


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
        directory = Path(empty_directory)
        venv = directory / "venv"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        result = run(venv_command(spec, venv), directory, environment)
        if result.returncode == 0:
            groups = requirement_groups(spec, args.accelerator)
            result = install_requirements(python, groups, directory, environment)
        if result.returncode == 0:
            result = run(
                [
                    str(python),
                    "-I",
                    "-c",
                    RUNNER,
                    str(artifact),
                    str(inputs),
                    args.accelerator,
                ],
                directory,
                environment,
            )
        if result.returncode != 0:
            print(result.stderr.strip()[-3000:])
            print("FAILED: the artifact does not load or run in a fresh environment")
            return 1
    print(result.stdout.strip())
    print("OK: the artifact runs in a fresh environment")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
