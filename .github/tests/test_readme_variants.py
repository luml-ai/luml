"""acceptance checks for the readme variant tags.

run with: uv run --with pyyaml python -m unittest discover -s .github/tests
"""

import tempfile
import unittest
from pathlib import Path

from test_release_gates import ROOT, git, load, named_step, run_step

WORKFLOW = "[repo] readme-variants.yml"
VARIANTS = ROOT / ".github/landing"


class ReadmeVariantTagTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.origin = Path(directory.name) / "origin.git"
        self.repo = Path(directory.name) / "repo"
        git(
            Path(directory.name), "init", "-q", "--bare", "-b", "main", str(self.origin)
        )
        git(Path(directory.name), "init", "-q", "-b", "main", str(self.repo))
        git(self.repo, "remote", "add", "origin", str(self.origin))
        self.write("README.md", "main readme\n")
        self.write("src/app.py", "print('app')\n")
        self.write(".github/landing/notebooks.md", "notebooks readme\n")
        self.commit("chore: first (#1)")
        self.script = named_step(
            load(WORKFLOW)["jobs"]["publish"], "Move variant tags"
        )["run"]

    def write(self, name: str, content: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def commit(self, message: str) -> str:
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", message)
        git(self.repo, "push", "-q", "origin", "main")
        return git(self.repo, "rev-parse", "HEAD")

    def move_tags(self) -> None:
        result, _ = run_step(self.script, {}, cwd=self.repo)
        self.assertEqual(result.returncode, 0, result.stderr)

    def tag(self, name: str) -> str:
        return git(self.origin, "rev-parse", f"refs/tags/for/{name}")

    def test_tag_is_head_plus_a_readme_swap(self) -> None:
        head = git(self.repo, "rev-parse", "HEAD")
        self.move_tags()
        tag = self.tag("notebooks")
        self.assertEqual(git(self.origin, "rev-parse", f"{tag}^"), head)
        self.assertEqual(
            git(self.origin, "diff", "--name-only", head, tag), "README.md"
        )
        self.assertEqual(
            git(self.origin, "show", f"{tag}:README.md"), "notebooks readme"
        )
        self.assertEqual(
            git(self.origin, "log", "-1", "--format=%B", tag), "chore: update readme"
        )

    def test_main_and_the_checkout_stay_untouched(self) -> None:
        head = git(self.repo, "rev-parse", "HEAD")
        self.move_tags()
        self.assertEqual(git(self.origin, "rev-parse", "refs/heads/main"), head)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual((self.repo / "README.md").read_text(), "main readme\n")

    def test_rerun_keeps_the_same_commit(self) -> None:
        self.move_tags()
        first = self.tag("notebooks")
        self.move_tags()
        self.assertEqual(self.tag("notebooks"), first)

    def test_tag_follows_main(self) -> None:
        self.move_tags()
        self.write("src/app.py", "print('changed')\n")
        head = self.commit("fix: second (#2)")
        self.move_tags()
        tag = self.tag("notebooks")
        self.assertEqual(git(self.origin, "rev-parse", f"{tag}^"), head)
        self.assertEqual(
            git(self.origin, "diff", "--name-only", head, tag), "README.md"
        )

    def test_a_branch_contains_the_tagged_commit(self) -> None:
        self.move_tags()
        self.write("src/app.py", "print('changed')\n")
        self.commit("fix: second (#2)")
        self.move_tags()
        self.assertEqual(
            git(self.origin, "rev-parse", "refs/heads/agent/for/notebooks"),
            self.tag("notebooks"),
        )

    def test_each_variant_gets_its_own_tag(self) -> None:
        self.write(".github/landing/tracking.md", "tracking readme\n")
        self.commit("chore: third (#3)")
        self.move_tags()
        for name in ("notebooks", "tracking"):
            with self.subTest(variant=name):
                self.assertEqual(
                    git(self.origin, "show", f"{self.tag(name)}:README.md"),
                    f"{name} readme",
                )

    def test_no_variants_is_not_an_error(self) -> None:
        git(self.repo, "rm", "-q", "-r", ".github/landing")
        self.commit("chore: fourth (#4)")
        self.move_tags()
        self.assertEqual(git(self.origin, "tag", "--list"), "")


class ReadmeVariantRepoTests(unittest.TestCase):
    def test_only_the_publish_job_on_main_can_write(self) -> None:
        workflow = load(WORKFLOW)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertEqual(list(workflow["jobs"]), ["publish"])
        job = workflow["jobs"]["publish"]
        self.assertEqual(job["permissions"], {"contents": "write"})
        self.assertEqual(job["if"], "github.ref == 'refs/heads/main'")
        self.assertEqual(workflow["on"]["push"], {"branches": ["main"]})

    def test_every_run_builds_from_the_main_head(self) -> None:
        steps = load(WORKFLOW)["jobs"]["publish"]["steps"]
        checkout = next(
            step
            for step in steps
            if step.get("uses", "").startswith("actions/checkout@")
        )
        self.assertEqual(checkout["with"], {"ref": "main"})

    def test_variant_names_are_valid_tag_names(self) -> None:
        variants = list(VARIANTS.glob("*"))
        self.assertTrue(variants)
        for path in variants:
            with self.subTest(variant=path.name):
                self.assertRegex(path.name, r"^[a-z0-9]+(-[a-z0-9]+)*\.md$")

    def test_root_readme_is_not_shadowed(self) -> None:
        # GitHub shows a README placed directly in .github instead of the root one.
        shadows = [
            path.name
            for path in (ROOT / ".github").iterdir()
            if path.is_file() and path.stem.lower() == "readme"
        ]
        self.assertEqual(shadows, [])


if __name__ == "__main__":
    unittest.main()
