"""acceptance checks for the contributor license agreement workflow."""

import unittest

from test_release_gates import BRANCHES, ROOT, load

WORKFLOW = "[repo] cla.yml"
DOCUMENT_URL_PREFIX = "https://github.com/luml-ai/luml/blob/main/"
SIGN_PHRASE = "I have read the CLA Document and I hereby sign the CLA"


class ClaWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = load(WORKFLOW)
        self.job = self.workflow["jobs"]["cla"]
        (self.step,) = self.job["steps"]
        self.inputs = self.step["with"]

    def test_job_runs_only_the_pinned_action_with_its_write_token(self) -> None:
        # pull_request_target hands a write token to the base repository, so the
        # job must never check out or run code from the pull request.
        self.assertIn("pull_request_target", self.workflow["on"])
        self.assertNotIn("pull_request", self.workflow["on"])
        self.assertNotIn("run", self.step)
        self.assertTrue(
            self.step["uses"].startswith("contributor-assistant/github-action@")
        )
        self.assertEqual(
            self.job["permissions"],
            {"actions": "write", "contents": "write", "pull-requests": "write"},
        )

    def test_internal_contributors_are_exact_logins(self) -> None:
        logins = self.workflow["env"]["INTERNAL_CONTRIBUTORS"].split(",")
        self.assertEqual(len(logins), len(set(logins)))
        for login in logins:
            with self.subTest(login=login):
                self.assertRegex(login, r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$")

    def test_wildcards_exempt_only_bots(self) -> None:
        allowlist = self.inputs["allowlist"]
        self.assertTrue(allowlist.startswith("${{ env.INTERNAL_CONTRIBUTORS }},"))
        patterns = allowlist.split(",")[1:]
        self.assertIn("*[bot]", patterns)
        for pattern in patterns:
            with self.subTest(pattern=pattern):
                self.assertIn("[bot]", pattern)

    def test_document_is_in_the_repository(self) -> None:
        url = self.inputs["path-to-document"]
        self.assertTrue(url.startswith(DOCUMENT_URL_PREFIX))
        self.assertTrue((ROOT / url.removeprefix(DOCUMENT_URL_PREFIX)).is_file())

    def test_sign_phrase_matches_the_action_and_the_guide(self) -> None:
        self.assertNotIn("custom-pr-sign-comment", self.inputs)
        self.assertNotIn("use-dco-flag", self.inputs)
        self.assertIn(f"== '{SIGN_PHRASE}'", self.job["if"])
        for name in ("CLA.md", "CONTRIBUTING.md"):
            with self.subTest(document=name):
                self.assertIn(SIGN_PHRASE, (ROOT / name).read_text())

    def test_signatures_stay_off_the_release_branches(self) -> None:
        self.assertNotIn(self.inputs["branch"], BRANCHES)
        self.assertRegex(
            self.inputs["path-to-signatures"], r"^signatures/v\d+/cla\.json$"
        )

    def test_merged_internal_pull_requests_stay_unlocked(self) -> None:
        condition = self.step["if"]
        self.assertIn("github.event.action != 'closed'", condition)
        self.assertIn("github.event.pull_request.merged", condition)
        self.assertIn("env.INTERNAL_CONTRIBUTORS", condition)
        self.assertNotIn("lock-pullrequest-aftermerge", self.inputs)


if __name__ == "__main__":
    unittest.main()
