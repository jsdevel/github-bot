from datetime import datetime, timezone
import io
import unittest
from unittest import mock

import github_api
from test_github_bot import github_bot


class CloseIssuesTests(unittest.TestCase):
    @mock.patch.dict("os.environ", GH_TOKEN="token")
    @mock.patch("sys.stderr", new_callable=io.StringIO)
    @mock.patch("sys.stdout", new_callable=io.StringIO)
    @mock.patch("github_api._request")
    @mock.patch("github_api.PER_PAGE", 2)
    @mock.patch("github_api.datetime", wraps=datetime)
    def test_close_only_inactive_issues(self, clock, request, output, progress):
        clock.now.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
        old = dict(number=1, created_at="2026-09-01T00:00:00Z", updated_at="2026-10-31T23:59:59Z")
        request.side_effect = [
            [{"full_name": "a/b"}],
            [old, dict(old, number=2, pull_request={})],
            [dict(old, number=3, updated_at="2026-11-01T00:00:00Z")],
            [], dict(old, state="open"), {}, {},
        ]
        github_bot.main(["--close-issues"])
        calls = request.call_args_list
        self.assertIn("/repos/a/b/issues?state=open", calls[1].args[1])
        self.assertIn("page=2", calls[2].args[1])
        message = github_bot.load_message("--close-issues")
        self.assertIn("submitting a PR", message)
        self.assertEqual(calls[5:], [
            mock.call("token", "/repos/a/b/issues/1/comments", "POST", {"body": message}),
            mock.call("token", "/repos/a/b/issues/1", "PATCH", {"state": "closed"}),
        ])
        self.assertIn("Issues closed: 1", progress.getvalue())

    def test_comment_failure_leaves_issue_open(self):
        old = dict(number=1, updated_at="2000-01-01T00:00:00Z")
        with mock.patch("github_api._request", side_effect=[
            [old], [], dict(old, state="open"), github_api.GitHubAPIError("denied")
        ]) as request:
            with self.assertRaises(github_api.GitHubAPIError):
                list(github_api.close_old_issues("token", "a/b", "message"))
        self.assertEqual(request.call_count, 4)
        self.assertEqual(request.call_args.args[2], "POST")

    def test_skip_items_changed_during_scan(self):
        old = dict(number=1, updated_at="2001-01-01T00:00:00Z", state="open")
        for close in (github_api.close_old_issues, github_api.close_old_prs):
            for current in (dict(old, updated_at="2026-01-01T00:00:00Z"), dict(old, state="closed")):
                with self.subTest(close=close, current=current), mock.patch(
                    "github_api._request", side_effect=[[old], [], current]
                ):
                    self.assertEqual(list(close("token", "o/r", "msg")), [])
