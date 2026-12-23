"""acceptance checks for the contributor license agreement workflow."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from test_release_gates import BRANCHES, ROOT, load, named_step, run_step

WORKFLOW = "[repo] cla.yml"
DOCUMENT_URL_PREFIX = "https://github.com/luml-ai/luml/blob/main/"
SIGN_PHRASE = "I have read the CLA Document and I hereby sign the CLA"
REPOSITORY = "luml-ai/luml"
HEAD = "c" * 40

Account = dict[str, Any]
Commit = dict[str, Any]

OUTSIDER: Account = {"login": "outsider", "databaseId": 501}
SIGNER: Account = {"login": "signer", "databaseId": 502}
DEPENDABOT: Account = {"login": "dependabot[bot]", "databaseId": 49699333}
COPILOT: Account = {"login": "Copilot", "databaseId": 198982749}
APP: Account = {"__typename": "Bot", "login": "copilot-swe-agent"}
FAKE_GH = r"""#!/bin/bash
echo "${*//$'\n'/ }" >> "$GH_CALLS"
case "$*" in
  *graphql*) cat "$GH_PAGES" ;;
  */contents/*) cat "$GH_SIGNATURES" ;;
  */pulls/*) cat "$GH_PULL" ;;
  *"/actions/runs "*) cat "$GH_RUNS" ;;
  */rerun) exit "${GH_RERUN_STATUS:-0}" ;;
esac
"""


def opener(account: Account) -> Account:
    return {"__typename": "User", **account}


def commit(
    author: Account | None, committer: Account | None = None, oid: str = "a" * 40
) -> Commit:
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


def run_with_fake_gh(
    script: str, env: dict[str, str], responses: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        gh = root / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        calls = root / "calls"
        calls.touch()
        for name, body in responses.items():
            (root / name).write_text(body)
        result, _ = run_step(
            script,
            {
                **env,
                "PATH": f"{root}:{os.environ['PATH']}",
                "GH_CALLS": str(calls),
                "GH_PAGES": str(root / "pages"),
                "GH_SIGNATURES": str(root / "signatures"),
                "GH_PULL": str(root / "pull"),
                "GH_RUNS": str(root / "runs"),
                "REPOSITORY": REPOSITORY,
                "PULL_REQUEST": "7",
            },
        )
        return result, calls.read_text().splitlines()


class ClaWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = load(WORKFLOW)
        self.job = self.workflow["jobs"]["cla"]
        self.action, self.verify, self.rerun = self.job["steps"]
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
        for step in (self.verify, self.rerun):
            with self.subTest(step=step["name"]):
                self.assertNotIn("uses", step)
                self.assertNotIn("env", step)
                self.assertNotIn("${{", step["run"])
        self.assertEqual(
            self.job["env"],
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
        # "edited" is the event of a changed base branch.
        self.assertEqual(
            set(self.workflow["on"]["pull_request_target"]["types"]),
            {"opened", "synchronize", "reopened", "edited", "closed"},
        )

    def test_verification_decides_the_result_of_every_run(self) -> None:
        # A run that skips the verification passes, and its result shows on
        # every pull request with the same head commit, closed or not.
        self.assertEqual(self.action["continue-on-error"], "true")
        for key in ("if", "continue-on-error"):
            with self.subTest(key=key):
                self.assertNotIn(key, self.verify)

    def test_only_a_comment_reruns_the_check(self) -> None:
        self.assertEqual(self.rerun["if"], "github.event_name == 'issue_comment'")
        self.assertNotIn("continue-on-error", self.rerun)

    def test_job_runs_for_every_pull_request_event(self) -> None:
        # A skipped job passes, so a condition on the pull request event would
        # turn a failed check into a passed one. A comment can end in
        # whitespace, so the two comments are matched by their start.
        self.assertEqual(
            self.job["if"],
            "github.event_name == 'pull_request_target'"
            " || (github.event.issue.pull_request"
            " && (startsWith(github.event.comment.body, 'recheck')"
            f" || startsWith(github.event.comment.body, '{SIGN_PHRASE}')))",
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

    def verify(
        self,
        author: Account | None,
        *pages: list[Commit],
        signed: tuple[Account, ...] = (SIGNER,),
        from_fork: bool = True,
        total: int | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        count = sum(len(page) for page in pages) if total is None else total
        responses = {
            "pages": "".join(
                json.dumps(
                    {
                        "data": {
                            "repository": {
                                "pullRequest": {
                                    "isCrossRepository": from_fork,
                                    "author": author,
                                    "commits": {
                                        "totalCount": count,
                                        "nodes": [{"commit": entry} for entry in page],
                                    },
                                }
                            }
                        }
                    }
                )
                for page in pages
            ),
            "signatures": json.dumps(
                {
                    "signedContributors": [
                        {"name": account["login"], "id": account["databaseId"]}
                        for account in signed
                    ]
                },
                indent=3,
            ),
        }
        return run_with_fake_gh(self.script, self.env, responses)

    def problems(
        self, author: Account | None, *pages: list[Commit], **pull: Any
    ) -> list[str]:
        result, _ = self.verify(author, *pages, **pull)
        lines = result.stdout.splitlines()
        self.assertEqual(result.returncode, 1 if lines else 0, result.stderr)
        return lines

    def test_covered_pull_requests_pass(self) -> None:
        team = self.team
        cases: dict[str, tuple[Account, list[Commit]]] = {
            "team": (opener(team), [commit(team, team)]),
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

    def test_app_vouches_for_its_branch_in_the_repository(self) -> None:
        # The coding agent of Copilot commits as an account without "[bot]".
        commits = [commit(COPILOT), commit(None)]
        self.assertEqual(self.problems(APP, commits, from_fork=False), [])
        self.assertEqual(
            self.problems(APP, commits),
            [
                "::error::Commit aaaaaaa is not linked to a GitHub account.",
                not_signed(COPILOT),
            ],
        )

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

    def test_unread_commits_need_a_team_member(self) -> None:
        commits = [commit(SIGNER, SIGNER)] * 2
        unread = (
            "::error::This pull request has 3 commits and the check can read"
            " only 2 of them."
        )
        self.assertEqual(self.problems(opener(SIGNER), commits, total=3), [unread])
        self.assertEqual(self.problems(opener(self.team), commits, total=3), [])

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

    def test_signature_file_larger_than_one_argument(self) -> None:
        # Linux limits one command line argument to 128 KiB.
        signed = tuple(
            {"login": f"contributor-{number}", "databaseId": 1000 + number}
            for number in range(2000)
        )
        last = signed[-1]
        self.assertEqual(
            self.problems(opener(last), [commit(last, last)], signed=signed), []
        )

    def test_failed_api_call_fails_the_job(self) -> None:
        page = json.dumps(
            {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "isCrossRepository": False,
                            "author": opener(self.team),
                            "commits": {"totalCount": 0, "nodes": []},
                        }
                    }
                }
            }
        )
        signatures = json.dumps({"signedContributors": []})
        cases = {
            "pull request": {"signatures": signatures},
            "signatures": {"pages": page},
        }
        for name, responses in cases.items():
            with self.subTest(failed=name):
                result, _ = run_with_fake_gh(self.script, self.env, responses)
                self.assertNotEqual(result.returncode, 0)
        result, _ = run_with_fake_gh(
            self.script, self.env, {"pages": page, "signatures": signatures}
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reads_the_signatures_the_action_writes(self) -> None:
        _, calls = self.verify(opener(self.team), [commit(self.team, self.team)])
        graphql, signatures = calls
        self.assertIn("--paginate", graphql)
        self.assertIn("number=7", graphql)
        self.assertTrue(
            signatures.endswith(
                f"repos/{REPOSITORY}/contents/{self.env['SIGNATURES_PATH']}"
                f"?ref={self.env['SIGNATURES_BRANCH']}"
            )
        )


class ClaRerunTests(unittest.TestCase):
    def setUp(self) -> None:
        workflow = load(WORKFLOW)
        self.name: str = workflow["name"]
        self.script: str = named_step(
            workflow["jobs"]["cla"], "Rerun the check on the pull request"
        )["run"]

    def rerun(
        self, *runs: dict[str, Any], refused: bool = False
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        return run_with_fake_gh(
            self.script,
            {"GITHUB_WORKFLOW": self.name, "GH_RERUN_STATUS": str(int(refused))},
            {
                "pull": json.dumps({"head": {"sha": HEAD}, "body": "'$(exit 1)'"}),
                "runs": json.dumps({"workflow_runs": list(runs)}),
            },
        )

    def rerun_calls(self, *runs: dict[str, Any]) -> list[str]:
        result, calls = self.rerun(*runs)
        self.assertEqual(result.returncode, 0, result.stderr)
        pull, listing, *rest = calls
        self.assertTrue(pull.endswith(f"repos/{REPOSITORY}/pulls/7"))
        self.assertIn("event=pull_request_target", listing)
        self.assertIn(f"head_sha={HEAD}", listing)
        return rest

    def test_reruns_the_latest_unsuccessful_run_of_this_workflow(self) -> None:
        for conclusion in ("failure", "cancelled", "timed_out"):
            with self.subTest(conclusion=conclusion):
                calls = self.rerun_calls(
                    {"id": 9, "name": "PR Labeler", "conclusion": "failure"},
                    {"id": 8, "name": self.name, "conclusion": conclusion},
                    {"id": 7, "name": self.name, "conclusion": "failure"},
                )
                self.assertEqual(
                    calls, [f"api -X POST repos/{REPOSITORY}/actions/runs/8/rerun"]
                )

    def test_leaves_a_run_that_passed_or_still_runs(self) -> None:
        for conclusion in ("success", None):
            with self.subTest(conclusion=conclusion):
                calls = self.rerun_calls(
                    {"id": 8, "name": self.name, "conclusion": conclusion},
                    {"id": 7, "name": self.name, "conclusion": "failure"},
                )
                self.assertEqual(calls, [])

    def test_pull_request_without_a_run(self) -> None:
        self.assertEqual(self.rerun_calls(), [])

    def test_refused_rerun_fails_the_job(self) -> None:
        # GitHub refuses to rerun a run that is older than 30 days.
        result, _ = self.rerun(
            {"id": 8, "name": self.name, "conclusion": "failure"}, refused=True
        )
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
