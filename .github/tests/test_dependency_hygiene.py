"""acceptance checks for dependency locks and local development bindings."""

import ipaddress
import json
import re
import shlex
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

import yaml
from test_release_gates import load

ROOT = Path(__file__).resolve().parents[2]


def project_file(relative):
    return tomllib.loads((ROOT / relative).read_text())


def dependency(relative, name):
    requirements = project_file(relative)["project"]["dependencies"]
    return next(
        name + requirement[len(found) :]
        for requirement in requirements
        for found in re.findall(r"^[A-Za-z0-9_.-]+", requirement)
        if re.sub(r"[-_.]+", "-", found).lower() == name
    )


def uv_image_tags(dockerfile):
    return [
        tag or "latest"
        for line in dockerfile.splitlines()
        if not line.lstrip().startswith("#")
        for tag in re.findall(r"ghcr\.io/astral-sh/uv(?:[:@](\S+))?", line)
    ]


class DependencyHygieneTests(unittest.TestCase):
    def test_lumlflow_commits_a_complete_dependency_lock(self):
        lock = project_file("lumlflow/uv.lock")
        packages = {package["name"]: package for package in lock["package"]}
        for name in ("lumlflow", "luml-sdk", "luml-api", "pytest", "ruff", "pyarrow"):
            with self.subTest(package=name):
                self.assertIn(name, packages)
        self.assertTrue(packages["pyarrow"]["wheels"])
        self.assertNotIn(
            "uv.lock", (ROOT / "lumlflow/.gitignore").read_text().splitlines()
        )
        ignored = subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", "lumlflow/uv.lock"],
            cwd=ROOT,
            check=False,
        )
        self.assertEqual(ignored.returncode, 1)

    def test_lumlflow_direct_dependencies_have_upper_bounds(self):
        project = project_file("lumlflow/pyproject.toml")
        groups = [project["project"]["dependencies"]]
        groups.extend(project["project"]["optional-dependencies"].values())
        groups.extend(project["dependency-groups"].values())
        for group in groups:
            for requirement in group:
                with self.subTest(requirement=requirement):
                    self.assertRegex(requirement, r"(?:<\s*\d|==\s*\d+\.\d+\.\d+(?:$|;))")

    def test_lumlflow_workflow_freezes_all_uv_commands(self):
        jobs = load("[lumlflow] tests-and-linters.yml")["jobs"]
        commands = []
        for name, job in jobs.items():
            for step in job["steps"]:
                for line in step.get("run", "").splitlines():
                    words = shlex.split(line)
                    if words[:2] in (["uv", "sync"], ["uv", "run"]):
                        commands.append(words)
                        with self.subTest(job=name, command=line):
                            self.assertIn("--frozen", words[2:])
        self.assertTrue(commands)

    def test_lumlflow_examples_require_the_luml_sdk_range_of_lumlflow(self):
        expected = dependency("lumlflow/pyproject.toml", "luml-sdk")
        examples = sorted((ROOT / "lumlflow/examples").glob("*/pyproject.toml"))
        self.assertTrue(examples)
        for path in examples:
            with self.subTest(example=path.parent.name):
                self.assertEqual(
                    dependency(path.relative_to(ROOT), "luml-sdk"), expected
                )

    def test_luml_mlflow_requires_the_luml_ranges_of_lumlflow(self):
        for name in ("luml-sdk", "luml-api"):
            with self.subTest(package=name):
                self.assertEqual(
                    dependency("extras/python/luml-mlflow/pyproject.toml", name),
                    dependency("lumlflow/pyproject.toml", name),
                )

    def test_dependency_is_found_under_either_spelling_of_its_name(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "pyproject.toml"
            manifest.write_text(
                '[project]\ndependencies = ["luml_api>=0.7.0rc0,<0.8.0"]\n'
            )
            self.assertEqual(
                dependency(manifest, "luml-api"), "luml-api>=0.7.0rc0,<0.8.0"
            )

    def test_development_ports_only_publish_on_loopback(self):
        for relative in ("backend/docker-compose.yml", "dev/docker-compose.yml"):
            config = yaml.safe_load((ROOT / relative).read_text())
            ports = [
                port
                for service in config["services"].values()
                for port in service.get("ports", [])
            ]
            self.assertTrue(ports)
            for port in ports:
                with self.subTest(file=relative, port=port):
                    if isinstance(port, dict):
                        host = port.get("host_ip", "0.0.0.0")
                    else:
                        parts = port.rsplit(":", 2)
                        self.assertEqual(
                            len(parts), 3, "loopback host must be explicit"
                        )
                        host = parts[0].strip("[]")
                    self.assertTrue(ipaddress.ip_address(host).is_loopback)

    def test_sdk_excludes_vulnerable_arrow_versions_and_locks_resolution(self):
        sdk = "sdk/python/sdk"
        project = project_file(f"{sdk}/pyproject.toml")
        for group, floor in (
            (project["project"]["optional-dependencies"]["datasets"], (17, 0, 0)),
            (project["dependency-groups"]["dev"], (23, 0, 1)),
        ):
            requirement = next(item for item in group if item.startswith("pyarrow"))
            minimum = re.search(r">=\s*(\d+\.\d+\.\d+)", requirement)
            self.assertIsNotNone(minimum)
            self.assertGreaterEqual(tuple(map(int, minimum[1].split("."))), floor)
        lock = project_file(f"{sdk}/uv.lock")
        arrow = next(p for p in lock["package"] if p["name"] == "pyarrow")
        self.assertGreaterEqual(
            tuple(map(int, arrow["version"].split("."))), (23, 0, 1)
        )
        self.assertTrue(arrow["wheels"])
        ignored = (ROOT / sdk / ".gitignore").read_text().splitlines()
        self.assertNotIn("uv.lock", ignored)

    def test_backend_locks_current_dnspython(self):
        lock = project_file("backend/uv.lock")
        package = next(p for p in lock["package"] if p["name"] == "dnspython")
        self.assertGreaterEqual(
            tuple(map(int, package["version"].split("."))), (2, 9, 2)
        )

    def test_backend_locks_patched_starlette_and_opentelemetry(self):
        lock = project_file("backend/uv.lock")
        packages = {package["name"]: package for package in lock["package"]}
        self.assertGreaterEqual(
            tuple(map(int, packages["starlette"]["version"].split("."))), (1, 3, 1)
        )
        telemetry = [
            p for p in lock["package"] if p["name"].startswith("opentelemetry-")
        ]
        self.assertTrue(telemetry)
        for package in telemetry:
            with self.subTest(package=package["name"]):
                version = package["version"]
                if "b" in version:
                    self.assertGreaterEqual(
                        tuple(map(int, re.findall(r"\d+", version))), (0, 66, 1)
                    )
                else:
                    self.assertGreaterEqual(
                        tuple(map(int, version.split("."))), (1, 45, 1)
                    )

    def test_backend_image_starts_from_built_production_environment(self):
        dockerfile = (ROOT / "backend/Dockerfile").read_text()
        builder, runtime = dockerfile.split("FROM base AS runtime", 1)
        sync = re.search(r"\buv sync ([^\n]+)", builder)
        self.assertIsNotNone(sync)
        self.assertIn("--frozen", shlex.split(sync[1]))
        self.assertIn("--no-dev", shlex.split(sync[1]))
        self.assertIn("COPY --from=builder /app/.venv /app/.venv", runtime)
        self.assertIn('PATH="/app/.venv/bin:$PATH"', runtime)
        self.assertRegex(runtime, r"\bUV_NO_SYNC=1\b")
        self.assertNotRegex(runtime, r"(?m)^ENTRYPOINT\b")
        commands = re.findall(r"(?m)^CMD (.+)$", runtime)
        self.assertEqual(len(commands), 1)
        command = json.loads(commands[0])
        self.assertEqual(command[0], "uvicorn")
        self.assertIn("luml.server:app", command)

    def test_jupyter_locks_patched_lite_packages(self):
        lock = project_file("wasm/jupyter/uv.lock")
        packages = {package["name"]: package for package in lock["package"]}
        for name in ("jupyterlite", "jupyterlite-core"):
            with self.subTest(package=name):
                self.assertGreaterEqual(
                    tuple(map(int, packages[name]["version"].split("."))), (0, 8, 4)
                )

    def test_jupyter_image_uses_complete_lock_with_patched_starlette(self):
        jupyter = "wasm/jupyter"
        lock = project_file(f"{jupyter}/uv.lock")
        packages = {package["name"]: package for package in lock["package"]}
        self.assertGreaterEqual(
            tuple(map(int, packages["starlette"]["version"].split("."))), (1, 3, 1)
        )
        for name in ("fastapi", "uvicorn", "jupyterlite", "jupyterlite-pyodide-kernel"):
            self.assertIn(name, packages)
        dockerfile = (ROOT / jupyter / "Dockerfile").read_text()
        self.assertRegex(dockerfile, r"COPY [^\n]*pyproject\.toml[^\n]*uv\.lock")
        self.assertRegex(dockerfile, r"RUN uv sync --frozen --no-dev")
        self.assertNotIn("pip install", dockerfile)

    def test_dockerfiles_use_one_uv_image_tag(self):
        dockerfiles = subprocess.run(
            ["git", "ls-files", "*Dockerfile*"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.split()
        tags = {}
        for relative in dockerfiles:
            for tag in uv_image_tags((ROOT / relative).read_text()):
                tags.setdefault(tag, []).append(relative)
        self.assertEqual(len(tags), 1, tags)

    def test_uv_image_tags_cover_untagged_references_and_skip_comments(self):
        dockerfile = (
            "# FROM ghcr.io/astral-sh/uv:0.9.5 AS uv\n"
            "FROM ghcr.io/astral-sh/uv AS uv\n"
            "COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /uvx /bin/\n"
        )
        self.assertEqual(uv_image_tags(dockerfile), ["latest", "0.12.23"])


if __name__ == "__main__":
    unittest.main()
