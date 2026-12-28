"""acceptance checks for test-gated deployments, image publishing and promotion.

run with: uv run --with pyyaml python -m unittest discover -s .github/tests
"""

import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
BRANCHES = {"main", "staging", "production"}
PROMOTION_BRANCHES = {"staging", "production"}
DEPLOYS = {
    "[backend] deploy.yml": {"tests": "[backend] tests-and-linters.yml"},
    "[frontend] deploy.yml": {
        "tests": "[frontend] tests-and-linters.yml",
        "extras-tests": "[extras-js] tests-and-linters.yml",
    },
    "[docs] deploy.yml": {"tests": None},
}
PUBLISHERS = {
    "[satellite] publish-images.yml": {
        "kit-tests": "[satellite-kit] tests-and-linters.yml",
        "docker-tests": "[satellite-docker] tests-and-linters.yml",
        "kubernetes-tests": "[satellite-kubernetes] tests-and-linters.yml",
        "ui-tests": "[satellite-monitoring-ui] tests-and-linters.yml",
    },
    "[relay] publish-image.yml": {"tests": "[relay] tests-and-linters.yml"},
    "[model-server] publish-image.yml": {
        "tests": "[model-server] tests-and-linters.yml"
    },
    "[runner] publish-images.yml": {"tests": "[runner] tests-and-linters.yml"},
    "[gateway] publish-image.yml": {"tests": "[prisma] tests-and-linters.yml"},
}
RELEASES = {**DEPLOYS, **PUBLISHERS}
IMAGE_TAGS = {
    "[satellite] publish-images.yml": {
        "satellite/agent/v*": "luml-satellite-agent",
        "satellite/kubernetes/v*": "luml-satellite-kubernetes",
        "satellite/monitoring/v*": "luml-satellite-monitoring",
        "satellite/serving/v*": "luml-satellite-serving",
    },
    "[relay] publish-image.yml": {"luml-relay/image/v*": "luml-relay"},
    "[model-server] publish-image.yml": {
        "satellite/model-server/v*": "luml-model-server"
    },
    "[runner] publish-images.yml": {
        "runner/session/v*": "luml-session",
        "runner/client/v*": "luml-client",
    },
    "[gateway] publish-image.yml": {"gateway/v*": "luml-agent-gateway"},
}
PROMOTION = "[images] promote.yml"
PACKAGE_GATES = {
    "sdk-python/api/v*": {"api-client-tests": "[api-client] tests-and-linters.yml"},
    "sdk-python/sdk/v*": {"sdk-tests": "[sdk] tests-and-linters.yml"},
    "lumlflow/v*": {
        "lumlflow-tests": "[lumlflow] tests-and-linters.yml",
        "lumlflow-frontend-tests": "[lumlflow-frontend] tests-and-linters.yml",
    },
    "luml-prisma/v*": {"prisma-tests": "[prisma] tests-and-linters.yml"},
    "luml-mlflow/v*": {"luml-mlflow-tests": "[luml-mlflow] tests-and-linters.yml"},
    "luml-relay/v*": {"relay-tests": "[relay] tests-and-linters.yml"},
    "luml-express/v*": {"luml-express-tests": "[wasm] tests-and-linters.yml"},
}
CHART_GATES = {
    "tests": "[satellite-kubernetes] tests-and-linters.yml",
    "end-to-end": "[satellite-kubernetes] end-to-end.yml",
}
RELEASE_COVERED_SUITES = {
    "[backend] tests-and-linters.yml",
    "[frontend] tests-and-linters.yml",
    "[extras-js] tests-and-linters.yml",
    "[satellite-kit] tests-and-linters.yml",
    "[satellite-docker] tests-and-linters.yml",
    "[satellite-kubernetes] tests-and-linters.yml",
    "[satellite-monitoring-ui] tests-and-linters.yml",
    "[model-server] tests-and-linters.yml",
    "[relay] tests-and-linters.yml",
    "[runner] tests-and-linters.yml",
}
SUITE_TESTS = {
    "[backend] tests-and-linters.yml": (
        "pytest tests/unit",
        "pytest tests/integration",
    ),
    "[frontend] tests-and-linters.yml": ("npm run test:ci", "npm run test:integration"),
    "[lumlflow] tests-and-linters.yml": (
        "pytest tests/unit",
        "pytest tests/integration",
    ),
    "[lumlflow-frontend] tests-and-linters.yml": ("npm run test:ci", "vite build"),
    "[extras-js] tests-and-linters.yml": ("npm run test:ci", "npm run build-only"),
    "[satellite-monitoring-ui] tests-and-linters.yml": ("npm test", "npm run build"),
    "[prisma] tests-and-linters.yml": ("uv run --frozen pytest",),
}


def load(name):
    return yaml.load((WORKFLOWS / name).read_text(), Loader=yaml.BaseLoader)


def trigger_path(name):
    package, action = name.removeprefix("[").split("] ", 1)
    return f".github/workflows/*{package}*{action}"


def dependencies(jobs, name):
    needs = jobs[name].get("needs", [])
    if isinstance(needs, str):
        needs = [needs]
    return set(needs)


def ancestors(jobs, name):
    result = dependencies(jobs, name)
    for parent in tuple(result):
        result |= ancestors(jobs, parent)
    return result


def run_step(script, env, cwd=None):
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "output"
        summary = Path(directory) / "summary"
        result = subprocess.run(
            ["bash", "-e", "-c", script],
            env={
                **os.environ,
                "GITHUB_OUTPUT": str(output),
                "GITHUB_STEP_SUMMARY": str(summary),
                **env,
            },
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        values = {}
        if output.exists():
            for line in output.read_text().splitlines():
                key, _, value = line.partition("=")
                values[key] = value
        return result, values


def named_step(job, name):
    steps = [step for step in job["steps"] if step.get("name") == name]
    assert len(steps) == 1, name
    return steps[0]


def resolve_script(name):
    return load(name)["jobs"]["resolve-image-tag"]["steps"][0]["run"]


def render(script, ref_type, ref_name):
    return script.replace("${{ github.ref_type }}", ref_type).replace(
        "${{ github.ref_name }}", ref_name
    )


def git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "ci",
            "GIT_AUTHOR_EMAIL": "ci@example.com",
            "GIT_COMMITTER_NAME": "ci",
            "GIT_COMMITTER_EMAIL": "ci@example.com",
        },
    ).stdout.strip()


class ReleaseGateTests(unittest.TestCase):
    def test_checks_run_on_pull_requests_to_every_release_branch(self):
        paths = list(WORKFLOWS.glob("*tests-and-linters.yml"))
        paths.append(WORKFLOWS / "[satellite-kubernetes] end-to-end.yml")
        for path in paths:
            workflow = load(path.name)
            with self.subTest(workflow=path.name, event="pull_request"):
                self.assertEqual(
                    set(workflow["on"]["pull_request"]["branches"]), BRANCHES
                )
            with self.subTest(workflow=path.name, event="push"):
                if path.name in RELEASE_COVERED_SUITES:
                    self.assertNotIn("push", workflow["on"])
                else:
                    self.assertEqual(set(workflow["on"]["push"]["branches"]), {"main"})

    def test_release_covered_suites_are_gates_with_matching_paths(self):
        callers = {}
        for name, required in RELEASES.items():
            for suite in required.values():
                if suite:
                    callers.setdefault(suite, []).append(name)
        for suite in RELEASE_COVERED_SUITES:
            with self.subTest(suite=suite):
                self.assertIn(suite, callers)
                suite_paths = set(load(suite)["on"]["pull_request"]["paths"])
                suite_paths -= {
                    path for path in suite_paths if path.startswith(".github/")
                }
                covered = set()
                for name in callers[suite]:
                    covered |= set(load(name)["on"]["push"]["paths"])
                self.assertTrue(suite_paths <= covered, suite_paths - covered)

    def test_releases_require_the_relevant_checks(self):
        for name, required in RELEASES.items():
            jobs = load(name)["jobs"]
            with self.subTest(workflow=name):
                for gate, suite in required.items():
                    self.assertIn(gate, jobs)
                    self.assertNotIn("if", jobs[gate])
                    self.assertNotIn("continue-on-error", jobs[gate])
                    if suite:
                        self.assertEqual(
                            jobs[gate]["uses"], f"./.github/workflows/{suite}"
                        )
                        self.assertIn("workflow_call", load(suite)["on"])
                        commands = "\n".join(
                            step.get("run", "")
                            for check in load(suite)["jobs"].values()
                            for step in check["steps"]
                        )
                        for command in SUITE_TESTS.get(suite, ("uv run pytest",)):
                            self.assertIn(command, commands)
                        for check in load(suite)["jobs"].values():
                            self.assertNotIn("if", check)
                            self.assertNotIn("continue-on-error", check)
                            for step in check["steps"]:
                                if any(
                                    command in step.get("run", "")
                                    for command in (
                                        "pytest",
                                        "npm run test",
                                        "npm run build",
                                        "vite build",
                                    )
                                ):
                                    self.assertNotIn("if", step)
                                    self.assertNotIn("continue-on-error", step)
                                if step.get("uses", "").startswith("actions/checkout@"):
                                    self.assertNotIn("ref", step.get("with", {}))
                mutations = {"deploy", "migrate"} & jobs.keys()
                mutations |= {"push-image"} & jobs.keys()
                self.assertTrue(mutations)
                for mutation in mutations:
                    self.assertTrue(set(required) <= ancestors(jobs, mutation))

    def test_failed_cancelled_and_skipped_checks_cannot_release(self):
        # github skips jobs when any needed job did not succeed, unless if overrides it
        for name, required in RELEASES.items():
            jobs = load(name)["jobs"]
            for mutation in {"deploy", "migrate", "push-image"} & jobs.keys():
                for gate in required:
                    with self.subTest(workflow=name, job=mutation, gate=gate):
                        self.assertIn(gate, ancestors(jobs, mutation))
                        for job in ancestors(jobs, mutation) | {mutation}:
                            self.assertIn(
                                jobs[job].get("if", "success()"),
                                ("success()", "${{ success() }}"),
                            )
                            self.assertNotIn("continue-on-error", jobs[job])

    def test_environments_deployed_downstream_are_not_deployed_here(self):
        for name in ("[backend] deploy.yml", "[frontend] deploy.yml"):
            steps = load(name)["jobs"]["deploy"]["steps"]
            with self.subTest(workflow=name):
                self.assertTrue(steps)
                for step in steps:
                    self.assertEqual(
                        step["if"], "vars.DEPLOYED_FROM_DOWNSTREAM != 'true'"
                    )

    def test_deploys_run_on_every_release_branch(self):
        for name in DEPLOYS:
            workflow = load(name)
            with self.subTest(workflow=name):
                self.assertIn("workflow_dispatch", workflow["on"])
                self.assertNotIn("workflow_run", workflow["on"])
                self.assertEqual(set(workflow["on"]["push"]["branches"]), BRANCHES)

    def test_images_are_built_once_on_main_and_on_release_tags(self):
        for name, tags in IMAGE_TAGS.items():
            workflow = load(name)
            with self.subTest(workflow=name):
                self.assertIn(name, PUBLISHERS)
                self.assertIn("workflow_dispatch", workflow["on"])
                self.assertNotIn("workflow_run", workflow["on"])
                self.assertEqual(set(workflow["on"]["push"]["branches"]), {"main"})
                self.assertEqual(set(workflow["on"]["push"]["tags"]), set(tags))
                self.assertIn(trigger_path(name), workflow["on"]["push"]["paths"])
                publish = workflow["jobs"]["push-image"]
                checkouts = [
                    step
                    for step in publish["steps"]
                    if step.get("uses", "").startswith("actions/checkout@")
                ]
                self.assertEqual(len(checkouts), 1)
                self.assertNotIn("ref", checkouts[0].get("with", {}))
                builds = [
                    step
                    for step in publish["steps"]
                    if step.get("uses", "").startswith("docker/build-push-action@")
                ]
                self.assertEqual(len(builds), 1)
                self.assertEqual(builds[0]["with"]["push"], "true")
                self.assertIn("${{ github.sha }}", builds[0]["with"]["tags"])
                self.assertIn(
                    "${{ needs.resolve-image-tag.outputs.image_tag }}",
                    builds[0]["with"]["tags"],
                )

    def test_docs_checks_validate_the_production_build(self):
        jobs = load("[docs] deploy.yml")["jobs"]
        self.assertIn("tests", jobs)
        tests = jobs["tests"]
        self.assertEqual(tests["defaults"]["run"]["working-directory"], "docs")
        commands = "\n".join(step.get("run", "") for step in tests["steps"])
        for command in ("npm ci", "npm run build"):
            self.assertIn(command, commands)
        for step in tests["steps"]:
            self.assertNotIn("if", step)
            self.assertNotIn("continue-on-error", step)

    def test_image_tag_resolution_builds_main_and_release_tags_only(self):
        for name, tags in IMAGE_TAGS.items():
            script = resolve_script(name)
            cases = [
                ("branch", "main", "dev", set(tags.values())),
                ("branch", "staging", None, None),
                ("branch", "production", None, None),
                ("branch", "feature/unapproved", None, None),
                ("tag", "unrelated/v1.2.3", None, None),
            ]
            for pattern, image in tags.items():
                cases += [
                    ("tag", pattern.replace("*", "1.2.3"), "v1.2.3", {image}),
                    ("tag", pattern.replace("*", "1.2.3-rc.1"), "v1.2.3-rc.1", {image}),
                    ("tag", pattern.replace("*", "invalid"), None, None),
                ]
            for event in ("push", "workflow_dispatch"):
                for ref_type, ref_name, expected, images in cases:
                    with self.subTest(workflow=name, event=event, ref=ref_name):
                        result, values = run_step(
                            render(script, ref_type, ref_name),
                            {"GITHUB_EVENT_NAME": event},
                        )
                        if expected is None:
                            self.assertNotEqual(result.returncode, 0)
                            self.assertEqual(values, {})
                            continue
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(values["image_tag"], expected)
                        if "images" in values:
                            matrix = json.loads(values["images"])
                            self.assertEqual(
                                {entry["name"] for entry in matrix["include"]}, images
                            )
                            for entry in matrix["include"]:
                                self.assertTrue((ROOT / entry["file"]).is_file(), entry)
                                self.assertTrue(
                                    (ROOT / entry["file"]).is_relative_to(
                                        ROOT / entry["context"]
                                    ),
                                    entry,
                                )
                        else:
                            assert images is not None
                            self.assertEqual(len(images), 1)

    def test_satellite_images_build_as_a_matrix_from_the_resolved_revision(self):
        workflow = load("[satellite] publish-images.yml")
        publish = workflow["jobs"]["push-image"]
        self.assertEqual(
            publish["strategy"]["matrix"],
            "${{ fromJSON(needs.resolve-image-tag.outputs.images) }}",
        )
        build = next(
            step
            for step in publish["steps"]
            if step.get("uses", "").startswith("docker/build-push-action@")
        )
        self.assertEqual(build["with"]["context"], "${{ matrix.context }}")
        self.assertEqual(build["with"]["file"], "${{ matrix.file }}")
        self.assertIn("${{ matrix.name }}:${{ github.sha }}", build["with"]["tags"])

    def test_runner_images_build_both_targets_for_both_architectures(self):
        name = "[runner] publish-images.yml"
        publish = load(name)["jobs"]["push-image"]
        self.assertEqual(
            publish["strategy"]["matrix"],
            "${{ fromJSON(needs.resolve-image-tag.outputs.images) }}",
        )
        build = next(
            step
            for step in publish["steps"]
            if step.get("uses", "").startswith("docker/build-push-action@")
        )
        self.assertEqual(build["with"]["context"], "${{ matrix.context }}")
        self.assertEqual(build["with"]["file"], "${{ matrix.file }}")
        self.assertEqual(build["with"]["target"], "${{ matrix.target }}")
        self.assertEqual(build["with"]["platforms"], "linux/amd64,linux/arm64")
        self.assertIn("${{ matrix.name }}:${{ github.sha }}", build["with"]["tags"])
        actions = [step.get("uses", "").split("@")[0] for step in publish["steps"]]
        for action in ("docker/setup-qemu-action", "docker/setup-buildx-action"):
            self.assertLess(
                actions.index(action), actions.index("docker/build-push-action")
            )

        result, values = run_step(render(resolve_script(name), "branch", "main"), {})
        self.assertEqual(result.returncode, 0, result.stderr)
        targets = {
            entry["name"]: entry["target"]
            for entry in json.loads(values["images"])["include"]
        }
        self.assertEqual(targets, {"luml-session": "session", "luml-client": "client"})
        dockerfile = (ROOT / "runner/Dockerfile").read_text()
        protocol = (
            ROOT / "runner/protocol/luml_runner_protocol/__init__.py"
        ).read_text()
        for image, target in targets.items():
            with self.subTest(image=image):
                self.assertRegex(dockerfile, rf"(?m)^FROM \S+ AS {target}$")
                self.assertRegex(protocol, rf'(?m)^{target.upper()}_IMAGE = "{image}:')

    def test_promotion_retags_the_main_build_instead_of_rebuilding(self):
        workflow = load(PROMOTION)
        self.assertEqual(set(workflow["on"]["push"]["branches"]), PROMOTION_BRANCHES)
        self.assertIn("workflow_dispatch", workflow["on"])
        self.assertNotIn("workflow_run", workflow["on"])
        self.assertNotIn("tags", workflow["on"]["push"])
        jobs = workflow["jobs"]
        promote = jobs["promote"]
        self.assertIn("resolve-image-tag", ancestors(jobs, "promote"))
        self.assertEqual(promote.get("if", "success()"), "success()")
        self.assertNotIn("continue-on-error", promote)
        steps_text = "\n".join(step.get("run", "") for step in promote["steps"])
        self.assertNotIn("build-push-action", json.dumps(promote["steps"]))
        self.assertIn("docker manifest inspect", steps_text)
        self.assertIn("docker buildx imagetools create", steps_text)
        self.assertIn("git rev-list", steps_text)
        self.assertNotIn("--first-parent", steps_text)
        checkouts = [
            step
            for step in promote["steps"]
            if step.get("uses", "").startswith("actions/checkout@")
        ]
        self.assertEqual(len(checkouts), 1)
        self.assertEqual(checkouts[0]["with"]["fetch-depth"], "0")
        self.assertNotIn("ref", checkouts[0]["with"])

        images = {}
        for pattern_to_image in IMAGE_TAGS.values():
            for name, image in pattern_to_image.items():
                images[image] = next(
                    workflow
                    for workflow, patterns in IMAGE_TAGS.items()
                    if name in patterns
                )
        entries = {
            entry["name"]: entry for entry in promote["strategy"]["matrix"]["include"]
        }
        self.assertEqual(set(entries), set(images))
        promoted_paths = set()
        for image, publisher in images.items():
            with self.subTest(image=image):
                entry = entries[image]
                self.assertEqual(entry["built-by"], publisher)
                publisher_paths = set(load(publisher)["on"]["push"]["paths"])
                self.assertEqual(set(entry["paths"].splitlines()), publisher_paths)
                promoted_paths |= publisher_paths
        promoted_paths.add(trigger_path(PROMOTION))
        self.assertEqual(set(workflow["on"]["push"]["paths"]), promoted_paths)

    def test_promotion_tag_resolution_accepts_promotion_branches_only(self):
        workflow = load(PROMOTION)
        self.assertEqual(
            workflow["concurrency"]["group"], "promote-images-${{ github.ref }}"
        )
        step = workflow["jobs"]["resolve-image-tag"]["steps"][0]
        self.assertEqual(step["env"]["REF"], "${{ github.ref }}")
        self.assertNotIn("github.ref_name", step["run"])
        cases = [
            ("refs/heads/staging", "staging"),
            ("refs/heads/production", "latest"),
            ("refs/heads/main", None),
            ("refs/heads/feature/unapproved", None),
            ("refs/tags/staging", None),
            ("refs/tags/production", None),
        ]
        for ref, expected in cases:
            with self.subTest(ref=ref):
                result, values = run_step(step["run"], {"REF": ref})
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(values, {})
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(values, {"image_tag": expected})

    def test_promotion_retags_a_published_build_with_the_same_inputs(self):
        promote = load(PROMOTION)["jobs"]["promote"]
        script = named_step(promote, "Find the build of this revision")["run"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q", "-b", "main")

            def commit(path, message):
                target = repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(message)
                git(repo, "add", path)
                git(repo, "commit", "-q", "-m", message)
                return git(repo, "rev-parse", "HEAD")

            bin_dir = root / "bin"
            bin_dir.mkdir()
            inspected = root / "inspected"
            published = root / "published"
            docker = bin_dir / "docker"
            docker.write_text(
                "#!/bin/bash\n"
                f'echo "$3" >> "{inspected}"\n'
                f'grep -qxF "$3" "{published}"\n'
            )
            docker.chmod(0o755)
            image = "ghcr.io/example/luml-relay"
            env = {
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "IMAGE": image,
                "PATHS": next(
                    entry["paths"]
                    for entry in promote["strategy"]["matrix"]["include"]
                    if entry["name"] == "luml-relay"
                ),
                "BUILT_BY": "[relay] publish-image.yml",
                "IMAGE_TAG": "staging",
            }

            def promote_at(target, builds, paths=None):
                published.write_text("".join(f"{image}:{sha}\n" for sha in builds))
                inspected.unlink(missing_ok=True)
                rendered = script.replace("${{ github.sha }}", target)
                step_env = {**env, "PATHS": paths} if paths else env
                result, values = run_step(rendered, step_env, cwd=repo)
                checked = inspected.read_text().split() if inspected.exists() else []
                return result, values, checked

            first = commit("relay/luml_relay/app.py", "relay 1")
            changed = commit("sdk/python/api/client.py", "api change")
            unrelated = commit("backend/app.py", "unrelated")

            with self.subTest(case="each commit pushed on its own"):
                result, values, checked = promote_at(unrelated, [first, changed])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(values, {"image": image, "source": changed})
                self.assertEqual(
                    checked, [f"{image}:{unrelated}", f"{image}:{changed}"]
                )

            with self.subTest(case="batched push publishes only its tip"):
                result, values, checked = promote_at(unrelated, [first, unrelated])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(values, {"image": image, "source": unrelated})
                self.assertEqual(checked, [f"{image}:{unrelated}"])

            with self.subTest(case="a build of other inputs is never reused"):
                result, values, checked = promote_at(unrelated, [first])
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(values, {})
                self.assertIn("has the inputs of", result.stderr)
                self.assertIn(changed, result.stderr)
                self.assertNotIn(f"{image}:{first}", checked)

            with self.subTest(case="nothing reachable touches the inputs"):
                result, values, checked = promote_at(
                    unrelated, [first, changed], paths="model_servers/**\n"
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(values, {})
                self.assertEqual(checked, [])

            workflow_change = commit(
                ".github/workflows/[relay] publish-image.yml", "publisher change"
            )
            with self.subTest(case="a workflow-only change needs a new image build"):
                result, values, checked = promote_at(workflow_change, [changed])
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(values, {})
                self.assertIn(workflow_change, result.stderr)
                self.assertNotIn(f"{image}:{changed}", checked)
                result, values, _ = promote_at(workflow_change, [workflow_change])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(values, {"image": image, "source": workflow_change})

            git(repo, "checkout", "-q", "-b", "staging", first)
            commit("staging-notes.md", "staging only")
            git(repo, "merge", "-q", "--no-ff", "-m", "promote main", "main")
            merge = git(repo, "rev-parse", "HEAD")

            with self.subTest(case="main merged into a promotion branch"):
                result, values, checked = promote_at(merge, [first, workflow_change])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(values, {"image": image, "source": workflow_change})
                self.assertEqual(checked[0], f"{image}:{merge}")

    def test_flow_frontend_gate_builds_the_bundle(self):
        workflow = load("[lumlflow-frontend] tests-and-linters.yml")
        for event in ("push", "pull_request"):
            self.assertIn("lumlflow/frontend/**", workflow["on"][event]["paths"])
        steps = workflow["jobs"]["unit"]["steps"]
        self.assertTrue(
            any(
                step.get("working-directory") == "lumlflow/frontend"
                and "vite build" in step.get("run", "")
                for step in steps
            )
        )

    def test_each_python_package_tag_requires_its_own_checks(self):
        workflow = load("[python-packages] publish.yml")
        jobs = workflow["jobs"]
        self.assertEqual(set(workflow["on"]["push"]["tags"]), set(PACKAGE_GATES))
        script = jobs["resolve"]["steps"][0]["run"]
        for pattern, gates in PACKAGE_GATES.items():
            tag = pattern.replace("*", "1.2.3rc0")
            with self.subTest(tag=tag):
                result, values = run_step(script, {"GITHUB_REF_NAME": tag})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(set(values["gates"].split()), set(gates))
                self.assertEqual(values["version"], "1.2.3rc0")
                for gate, suite in gates.items():
                    self.assertEqual(jobs[gate]["uses"], f"./.github/workflows/{suite}")
                    self.assertIn("workflow_call", load(suite)["on"])
                    self.assertEqual(
                        jobs[gate]["if"],
                        f"startsWith(github.ref_name, '{pattern[:-1]}')",
                    )
        result, _ = run_step(script, {"GITHUB_REF_NAME": "unrelated/v1.2.3"})
        self.assertNotEqual(result.returncode, 0)

    def test_a_python_package_publishes_only_after_its_checks_succeed(self):
        jobs = load("[python-packages] publish.yml")["jobs"]
        publish = jobs["publish"]
        gates = {gate for gates in PACKAGE_GATES.values() for gate in gates}
        self.assertEqual(dependencies(jobs, "publish"), gates | {"resolve"})
        self.assertNotIn("continue-on-error", publish)
        self.assertEqual(publish["steps"][0]["name"], "Require the package's checks")
        script = publish["steps"][0]["run"]
        cases = [
            ({"sdk-tests": "success"}, "sdk-tests", 0),
            ({"sdk-tests": "failure"}, "sdk-tests", 1),
            ({"sdk-tests": "skipped"}, "sdk-tests", 1),
            ({"sdk-tests": "cancelled"}, "sdk-tests", 1),
            (
                {"lumlflow-tests": "success", "lumlflow-frontend-tests": "failure"},
                "lumlflow-tests lumlflow-frontend-tests",
                1,
            ),
            ({}, "", 0),
        ]
        for results, required, expected in cases:
            with self.subTest(results=results):
                needs = {gate: {"result": value} for gate, value in results.items()}
                result, _ = run_step(
                    script, {"GATES": required, "RESULTS": json.dumps(needs)}
                )
                self.assertEqual(result.returncode != 0, bool(expected), result.stderr)

    def test_a_python_package_is_installed_from_the_index_before_it_is_published(
        self,
    ):
        steps = load("[python-packages] publish.yml")["jobs"]["publish"]["steps"]
        names = [step.get("name") for step in steps]
        check = names.index("Install the wheel from the public index")
        self.assertLess(names.index("Build"), check)
        self.assertLess(check, names.index("Publish"))
        command = steps[check]["run"]
        self.assertIn("--no-sources", command)
        self.assertIn("Provides-Extra", command)
        self.assertIn("import $IMPORT_NAME", command)
        self.assertNotIn("continue-on-error", steps[check])
        self.assertNotIn("if", steps[check])

    def run_install_check(self, failures, failure):
        steps = load("[python-packages] publish.yml")["jobs"]["publish"]["steps"]
        script = steps[
            [step.get("name") for step in steps].index(
                "Install the wheel from the public index"
            )
        ]["run"]
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "dist").mkdir()
            with zipfile.ZipFile(
                work / "dist" / "pkg-1.0-py3-none-any.whl", "w"
            ) as wheel:
                wheel.writestr(
                    "pkg-1.0.dist-info/METADATA", "Name: pkg\nVersion: 1.0\n"
                )
            bin_dir = work / "bin"
            bin_dir.mkdir()
            (bin_dir / "uv").write_text(
                "#!/bin/bash\n"
                'if [[ "$1" == venv ]]; then\n'
                '  target="${@: -1}"; mkdir -p "$target/bin"\n'
                "  printf '#!/bin/sh\\nexit 0\\n' > \"$target/bin/python\"\n"
                '  chmod +x "$target/bin/python"; exit 0\n'
                "fi\n"
                'count=$(( $(cat "$UV_CALLS" 2>/dev/null || echo 0) + 1 ))\n'
                'echo "$count" > "$UV_CALLS"\n'
                'if (( count <= FAILURES )); then echo "$FAILURE" >&2; exit 1; fi\n'
            )
            (bin_dir / "sleep").write_text('#!/bin/bash\necho "$1" >> "$SLEEPS"\n')
            for tool in ("uv", "sleep"):
                (bin_dir / tool).chmod(0o755)
            runner_temp = work / "runner"
            runner_temp.mkdir()
            result, _ = run_step(
                script,
                {
                    "PATH": f"{bin_dir}:{os.environ['PATH']}",
                    "RUNNER_TEMP": str(runner_temp),
                    "IMPORT_NAME": "pkg",
                    "UV_CALLS": str(work / "uv-calls"),
                    "SLEEPS": str(work / "sleeps"),
                    "FAILURES": str(failures),
                    "FAILURE": failure,
                },
                cwd=work,
            )
            calls = int((work / "uv-calls").read_text())
            sleeps = (
                (work / "sleeps").read_text().split()
                if (work / "sleeps").exists()
                else []
            )
            return result, calls, sleeps

    def test_the_install_check_waits_for_a_sibling_release_to_reach_the_index(self):
        result, calls, sleeps = self.run_install_check(
            2, "No solution found when resolving dependencies"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, 3)
        self.assertEqual(sleeps, ["60", "60"])

    def test_the_install_check_fails_at_once_on_any_other_error(self):
        result, calls, sleeps = self.run_install_check(1, "error: Failed to build")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, 1)
        self.assertEqual(sleeps, [])

    def test_the_install_check_gives_up_after_ten_attempts(self):
        result, calls, sleeps = self.run_install_check(
            99, "No solution found when resolving dependencies"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, 10)
        self.assertEqual(len(sleeps), 9)

    def test_the_chart_publishes_only_after_the_kubernetes_checks(self):
        jobs = load("[satellite-kubernetes] publish-chart.yml")["jobs"]
        for gate, suite in CHART_GATES.items():
            with self.subTest(gate=gate):
                self.assertEqual(jobs[gate]["uses"], f"./.github/workflows/{suite}")
                self.assertIn("workflow_call", load(suite)["on"])
                self.assertNotIn("if", jobs[gate])
                self.assertIn(gate, ancestors(jobs, "publish-chart"))
        self.assertIn(
            jobs["publish-chart"].get("if", "success()"),
            ("success()", "${{ success() }}"),
        )

    def test_gate_acceptance_checks_run_in_ci(self):
        jobs = load("[repo] root-artifacts.yml")["jobs"]
        commands = "\n".join(
            step.get("run", "") for job in jobs.values() for step in job["steps"]
        )
        self.assertIn("python -m unittest discover -s .github/tests", commands)


if __name__ == "__main__":
    unittest.main()
