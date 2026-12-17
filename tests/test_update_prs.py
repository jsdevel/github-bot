import io
import unittest
from unittest import mock

import github_api
from test_github_bot import github_bot


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.pull = dict(number=7, head={"sha": "abc"}, user={"id": 42}, state="open")
        self.run = dict(head_sha="abc", event="pull_request", pull_requests=[{"number": 7}],
                        workflow_id=10, run_number=1, status="completed", conclusion="failure",
                        updated_at="2026-01-02T00:00:00Z")
        self.message = github_bot.load_message("--update-prs")
        self.reply = dict(user={"id": 42}, created_at="2026-01-03T00:00:00Z")

    @mock.patch.dict("os.environ", GH_TOKEN="token")
    @mock.patch("sys.stdout", new_callable=io.StringIO)
    @mock.patch("sys.stderr", new_callable=io.StringIO)
    @mock.patch("github_api._request")
    def test_comment_across_repos(self, request, progress, output):
        request.side_effect = [
            [{"full_name": "a/b"}, {"full_name": "a/c"}],
            [self.pull], {"workflow_runs": [self.run]},
            [dict(self.reply, created_at="2026-01-01T00:00:00Z"), dict(self.reply, user={"id": 2})],
            [], [], self.pull, {}, [],
        ]
        github_bot.main(["--update-prs"])
        self.assertIn("PRs updated: 1", progress.getvalue())
        self.assertIn("Commented on a/b#7", output.getvalue())
        request.assert_any_call("token", "/repos/a/b/issues/7/comments", "POST", {"body": self.message})

    def assert_skipped(self, runs, *responses):
        with mock.patch("github_api._request", side_effect=[
            [self.pull], {"workflow_runs": runs}, *responses
        ]) as request:
            self.assertEqual(list(github_api.update_prs("token", "a/b", self.message)), [])
            self.assertTrue(all(len(call.args) == 2 for call in request.call_args_list))

    def test_activity_or_duplicate(self):
        self.assert_skipped([self.run], [self.reply])
        self.assert_skipped([self.run], [], [self.reply])
        self.assert_skipped([self.run], [], [], [dict(self.reply, submitted_at=self.reply["created_at"])])
        self.assert_skipped([self.run], [dict(self.reply, user={"id": 2}, body=self.message)])

    def test_new_commit_or_closed(self):
        self.assert_skipped([dict(self.run, head_sha="old")])
        self.assert_skipped([self.run], [], [], [], dict(self.pull, head={"sha": "new"}))
        self.assert_skipped([self.run], [], [], [], dict(self.pull, state="closed"))

    def test_superseded_failure(self):
        self.assert_skipped([])
        self.assert_skipped([dict(self.run, run_number=2, conclusion="success"), self.run])
        self.assert_skipped([self.run, dict(self.run, run_number=2, status="in_progress", conclusion=None)])
