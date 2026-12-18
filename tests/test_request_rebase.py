import io
import unittest
from unittest import mock

import github_api
from test_github_bot import github_bot


class RequestRebaseTests(unittest.TestCase):
    def setUp(self):
        self.message = github_bot.load_message("--request-rebase")
        self.pull = dict(number=7, state="open", head={"sha": "abc"},
                         base=dict(ref="main", sha="def", repo={"default_branch": "main"}))

    @mock.patch.dict("os.environ", GH_TOKEN="token")
    @mock.patch("sys.stdout", new_callable=io.StringIO)
    @mock.patch("sys.stderr", new_callable=io.StringIO)
    def test_branch_message(self, progress, output):
        for branch in ("main", "master"):
            self.pull["base"].update(ref=branch, repo={"default_branch": branch})
            with mock.patch("github_api._request", side_effect=[
                [self.pull], {"behind_by": 2}, [], self.pull, {},
            ]) as request:
                github_bot.run(["--request-rebase", "--repo", "a/b"])
                request.assert_any_call("token", "/repos/a/b/compare/def...abc?per_page=1")
                request.assert_called_with("token", "/repos/a/b/issues/7/comments", "POST", {
                    "body": f"Please update this PR with the latest from the {branch} branch.\n\n"
                            "<!-- github-bot:request-rebase:abc -->"
                })
        self.assertIn("Rebases requested: 1", progress.getvalue())

    def test_reminder_once_per_head_commit(self):
        comments = []
        for head, behind, expected in (("abc", 1, [7]), ("abc", 2, []),
                                       ("def2", 1, [7]), ("def2", 1, []), ("def3", 0, [])):
            pull = dict(self.pull, head={"sha": head})
            with mock.patch("github_api._request", side_effect=[
                [pull], {"behind_by": behind}, comments, pull, {},
            ]) as request:
                self.assertEqual(list(github_api.request_rebase("token", "a/b", self.message)), expected)
                if expected:
                    comments.append(request.call_args.args[3])

    def test_skips(self):
        for responses in (
            [[dict(self.pull, draft=True), dict(self.pull, base={"ref": "release"}),
              dict(self.pull, base=dict(self.pull["base"], ref="master"))]],
            [[self.pull], {"behind_by": 0}],
            [[self.pull], {"behind_by": 1}, [], dict(self.pull, state="closed")],
            [[self.pull], {"behind_by": 1}, [], dict(self.pull, head={"sha": "new"})],
        ):
            with mock.patch("github_api._request", side_effect=responses) as request:
                self.assertEqual(list(github_api.request_rebase("token", "a/b", self.message)), [])
                self.assertTrue(all(len(call.args) == 2 for call in request.call_args_list))
