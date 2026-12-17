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
    def test_close_only_old_issues(self, clock, request, output, progress):
        clock.now.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
        old = dict(number=1, created_at="2026-10-31T23:59:59Z")
        request.side_effect = [
            [{"full_name": "a/b"}],
            [old, dict(old, number=2, pull_request={})],
            [dict(number=3, created_at="2026-11-01T00:00:00Z")],
            {}, {},
        ]
        github_bot.main(["--close-issues"])
        calls = request.call_args_list
        self.assertIn("/repos/a/b/issues?state=open", calls[1].args[1])
        self.assertIn("page=2", calls[2].args[1])
        message = github_bot.load_message("--close-issues")
        self.assertIn("save humanity here :P", message)
        self.assertEqual(calls[3:], [
            mock.call("token", "/repos/a/b/issues/1/comments", "POST", {"body": message}),
            mock.call("token", "/repos/a/b/issues/1", "PATCH", {"state": "closed"}),
        ])
        self.assertIn("Issues closed: 1", progress.getvalue())

    def test_comment_failure_leaves_issue_open(self):
        old = dict(number=1, created_at="2000-01-01T00:00:00Z")
        with mock.patch("github_api._request", side_effect=[
            [old], github_api.GitHubAPIError("denied")
        ]) as request:
            with self.assertRaises(github_api.GitHubAPIError):
                list(github_api.close_old_issues("token", "a/b", "message"))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[2], "POST")
