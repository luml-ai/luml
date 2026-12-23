"""acceptance checks for the contributor license agreement workflow."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from test_release_gates import BRANCHES, ROOT, load, named_step, run_step

WORKFLOW = "[repo] cla.yml"
DOCUMENT_URL_PREFIX = "https://github.com/luml-ai/luml/blob/main/"
SIGN_PHRASE = "I have read the CLA Document and I hereby sign the CLA"
REPOSITORY = "luml-ai/luml"

Account = dict[str, Any]

OUTSIDER: Account = {"login": "outsider", "databaseId": 501}
SIGNER: Account = {"login": "signer", "databaseId": 502}
DEPENDABOT: Account = {"login": "dependabot[bot]", "databaseId": 49699333}
FAKE_GH = """#!/bin/bash
echo "${*//$'\n'/ }" >> "$GH_CALLS"
case "$*" in
  *graphql*) cat "$GH_PAGES" ;;
  *) cat "$GH_SIGNATURES" ;;
esac
"""


def opener(account: Account, kind: str = "User") -> Account:
    return {"__typename": kind, **account}


def commit(
    author: Account | None, committer: Account | None = None, oid: str = "a" * 40
) -> dict[str, Any]:
    return {
        "oid": oid,
        "author": {"user": author},
        "committer": {"user": committer},
    }


def not_signed(account: Account) -> str:
    return f"::error::{account['login']} has not signed the CLA."


def must_author_a_commit(account: Account) -> str:
    login = account["login"]
    return (
        f"::error::{login} opened this pull request and has not signed the CLA. "
        f"To sign, {login} must be the author of a commit in it."
    )


class ClaWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = load(WORKFLOW)
        self.job = self.workflow["jobs"]["cla"]
        self.action, self.verify = self.job["steps"]
        self.inputs = self.action["with"]

    def test_job_never_runs_code_or_text_from_the_pull_request(self) -> None:
        # pull_request_target hands a write token to the base repository, so the
        # job must never check out the pull request or expand its text in a script.
        self.assertIn("pull_request_target", self.workflow["on"])
        self.assertNotIn("pull_request", self.workflow["on"])
        self.assertNotIn("run", self.action)
        self.assertTrue(
            self.action["uses"].startswith("contributor-assistant/github-action@")
        )
        self.assertNotIn("uses", self.verify)
        self.assertNotIn("${{", self.verify["run"])
        self.assertEqual(
            self.verify["env"],
            {
                "GH_TOKEN": "${{ github.token }}",
                "REPOSITORY": "${{ github.repository }}",
                "PULL_REQUEST": (
                    "${{ github.event.pull_request.number"
                    " || github.event.issue.number }}"
                ),
            },
        )
        self.assertEqual(
            self.job["permissions"],
            {"actions": "write", "contents": "write", "pull-requests": "write"},
        )

    def test_reopened_pull_requests_are_checked_again(self) -> None:
        # A closed pull request skips both steps, which leaves a passed job behind.
        self.assertEqual(
            set(self.workflow["on"]["pull_request_target"]["types"]),
            {"opened", "synchronize", "reopened", "closed"},
        )

    def test_verification_decides_the_result(self) -> None:
        self.assertEqual(self.action["continue-on-error"], "true")
        self.assertNotIn("continue-on-error", self.verify)
        self.assertEqual(
            self.verify["if"],
            "${{ !cancelled() && github.event.action != 'closed' }}",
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

    def test_only_the_exact_sign_phrase_signs(self) -> None:
        # The default matcher of the action accepts the phrase anywhere in a
        # one-line comment; the custom one compares the whole comment.
        self.assertEqual(self.inputs["custom-pr-sign-comment"], SIGN_PHRASE)
        self.assertNotIn("use-dco-flag", self.inputs)
        self.assertIn(f"== '{SIGN_PHRASE}'", self.job["if"])
        for name in ("CLA.md", "CONTRIBUTING.md"):
            with self.subTest(document=name):
                self.assertIn(SIGN_PHRASE, (ROOT / name).read_text())

    def test_signatures_stay_off_the_release_branches(self) -> None:
        env = self.workflow["env"]
        self.assertEqual(self.inputs["branch"], "${{ env.SIGNATURES_BRANCH }}")
        self.assertEqual(
            self.inputs["path-to-signatures"], "${{ env.SIGNATURES_PATH }}"
        )
        self.assertNotIn(env["SIGNATURES_BRANCH"], BRANCHES)
        self.assertRegex(env["SIGNATURES_PATH"], r"^signatures/v\d+/cla\.json$")

    def test_merged_internal_pull_requests_stay_unlocked(self) -> None:
        condition = self.action["if"]
        self.assertIn("github.event.action != 'closed'", condition)
        self.assertIn("github.event.pull_request.merged", condition)
        self.assertIn("env.INTERNAL_CONTRIBUTORS", condition)
        self.assertNotIn("lock-pullrequest-aftermerge", self.inputs)


class ClaVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        workflow = load(WORKFLOW)
        self.env: dict[str, str] = workflow["env"]
        self.script: str = named_step(
            workflow["jobs"]["cla"], "Verify the author and every commit"
        )["run"]
        login = self.env["INTERNAL_CONTRIBUTORS"].split(",")[0]
        self.team: Account = {"login": login, "databaseId": 1}

    def problems(
        self,
        author: Account | None,
        *pages: list[dict[str, Any]],
        signed: tuple[Account, ...] = (SIGNER,),
    ) -> list[str]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gh = root / "gh"
            gh.write_text(FAKE_GH)
            gh.chmod(0o755)
            (root / "pages").write_text(
                "".join(
                    json.dumps(
                        {
                            "data": {
                                "repository": {
                                    "pullRequest": {
                                        "author": author,
                                        "commits": {
                                            "nodes": [
                                                {"commit": entry} for entry in page
                                            ]
                                        },
                                    }
                                }
                            }
                        }
                    )
                    for page in pages
                )
            )
            (root / "signatures").write_text(
                json.dumps(
                    {
                        "signedContributors": [
                            {"name": account["login"], "id": account["databaseId"]}
                            for account in signed
                        ]
                    }
                )
            )
            result, _ = run_step(
                self.script,
                {
                    **self.env,
                    "PATH": f"{root}:{os.environ['PATH']}",
                    "GH_CALLS": str(root / "calls"),
                    "GH_PAGES": str(root / "pages"),
                    "GH_SIGNATURES": str(root / "signatures"),
                    "REPOSITORY": REPOSITORY,
                    "PULL_REQUEST": "7",
                },
            )
            self.calls = (root / "calls").read_text().splitlines()
        lines = result.stdout.splitlines()
        self.assertEqual(result.returncode, 1 if lines else 0, result.stderr)
        return lines

    def test_covered_pull_requests_pass(self) -> None:
        team, bot = self.team, opener({"login": "dependabot"}, "Bot")
        cases: dict[str, tuple[Account, list[dict[str, Any]]]] = {
            "team": (opener(team), [commit(team, team)]),
            "bot": (bot, [commit(DEPENDABOT)]),
            "signed contributor": (opener(SIGNER), [commit(SIGNER, SIGNER)]),
            "bot commit of a signed contributor": (
                opener(SIGNER),
                [commit(SIGNER, SIGNER), commit(DEPENDABOT)],
            ),
            "team commits an outside author": (opener(team), [commit(OUTSIDER, team)]),
            "team opens a commit without an account": (opener(team), [commit(None)]),
        }
        for name, (author, commits) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.problems(author, commits), [])

    def test_contributor_must_sign(self) -> None:
        self.assertEqual(
            self.problems(opener(OUTSIDER), [commit(OUTSIDER, OUTSIDER)]),
            [not_signed(OUTSIDER)],
        )

    def test_forged_commit_authors_do_not_cover_the_pull_request_author(self) -> None:
        # The author of a commit is unverified: anyone can use the address of a
        # team member, a bot or a contributor who signed.
        for forged in (self.team, DEPENDABOT, SIGNER):
            with self.subTest(forged=forged["login"]):
                self.assertEqual(
                    self.problems(opener(OUTSIDER), [commit(forged, forged)]),
                    [must_author_a_commit(OUTSIDER)],
                )

    def test_every_commit_author_must_be_covered(self) -> None:
        cases = {
            "contributor": opener(SIGNER),
            "team": opener(self.team),
        }
        for name, author in cases.items():
            with self.subTest(opened_by=name):
                self.assertEqual(
                    self.problems(
                        author,
                        [commit(author, author), commit(OUTSIDER, OUTSIDER)],
                    ),
                    [not_signed(OUTSIDER)],
                )

    def test_contributor_does_not_vouch_for_another_author(self) -> None:
        self.assertEqual(
            self.problems(
                opener(SIGNER), [commit(SIGNER, SIGNER), commit(OUTSIDER, SIGNER)]
            ),
            [not_signed(OUTSIDER)],
        )

    def test_commits_after_the_first_page_are_checked(self) -> None:
        first = [commit(SIGNER, SIGNER)] * 100
        self.assertEqual(
            self.problems(opener(SIGNER), first, [commit(OUTSIDER, OUTSIDER)]),
            [not_signed(OUTSIDER)],
        )

    def test_contributor_commits_need_a_github_account(self) -> None:
        # The action would match its allowlist against the Git author name here.
        self.assertEqual(
            self.problems(
                opener(SIGNER),
                [commit(SIGNER, SIGNER), commit(None, oid="0123456789" * 4)],
            ),
            ["::error::Commit 0123456 is not linked to a GitHub account."],
        )

    def test_deleted_pull_request_author_fails(self) -> None:
        self.assertEqual(
            self.problems(None, [commit(self.team, self.team)]),
            ["::error::The account that opened this pull request no longer exists."],
        )

    def test_reads_the_signatures_the_action_writes(self) -> None:
        self.problems(opener(self.team), [commit(self.team, self.team)])
        graphql, signatures = self.calls
        self.assertIn("--paginate", graphql)
        self.assertIn("number=7", graphql)
        self.assertTrue(
            signatures.endswith(
                f"repos/{REPOSITORY}/contents/{self.env['SIGNATURES_PATH']}"
                f"?ref={self.env['SIGNATURES_BRANCH']}"
            )
        )


if __name__ == "__main__":
    unittest.main()
