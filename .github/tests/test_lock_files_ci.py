import unittest
from pathlib import Path

from test_release_gates import ROOT, git, load

WORKFLOW = "[repo] lock-files.yml"


def tracked(*patterns):
    return set(git(ROOT, "ls-files", "--", *patterns).splitlines())


class LockFilesCITests(unittest.TestCase):
    def test_every_tracked_lock_and_its_project_file_start_the_check(self):
        locks = tracked("uv.lock", ":(glob)**/uv.lock")
        self.assertTrue(locks)
        watched = locks | {
            (Path(lock).parent / "pyproject.toml").as_posix() for lock in locks
        }
        triggers = load(WORKFLOW)["on"]
        for event in ("push", "pull_request"):
            matched = tracked(*(f":(glob){p}" for p in triggers[event]["paths"]))
            for name in sorted(watched):
                with self.subTest(event=event, file=name):
                    self.assertIn(name, matched)

    def test_pull_requests_to_every_release_branch_are_checked(self):
        branches = load(WORKFLOW)["on"]["pull_request"]["branches"]
        self.assertEqual(set(branches), {"main", "staging", "production"})

    def test_the_check_reads_the_locks_from_git_and_cannot_be_skipped(self):
        job = load(WORKFLOW)["jobs"]["uv-locks"]
        self.assertNotIn("continue-on-error", job)
        self.assertNotIn("if", job)
        steps = [
            step for step in job["steps"] if "uv lock --check" in step.get("run", "")
        ]
        self.assertEqual(len(steps), 1)
        self.assertNotIn("continue-on-error", steps[0])
        self.assertNotIn("if", steps[0])
        self.assertIn("git ls-files", steps[0]["run"])


if __name__ == "__main__":
    unittest.main()
