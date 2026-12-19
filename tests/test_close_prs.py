from datetime import datetime, timezone
import io
import json
import unittest
from unittest import mock

import github_api
from test_github_bot import github_bot


@mock.patch.dict("os.environ", GH_TOKEN="test-token")
class ClosePullRequestsTests(unittest.TestCase):
    @mock.patch("sys.stderr", new_callable=io.StringIO)
    @mock.patch("sys.stdout", new_callable=io.StringIO)
    @mock.patch("github_api.close_old_prs")
    @mock.patch("github_api.get_repositories")
    def test_all_repos_progress_and_partial_failure(self, repos, close, output, progress):
        repos.return_value = [
            {"full_name": "a/one", "permissions": {"admin": True}},
            {"full_name": "a/two", "archived": True},
            {"full_name": "b/three", "permissions": {"pull": True}},
            {"full_name": "b/four", "permissions": {"push": True}},
        ]
        close.side_effect = [github_api.GitHubAPIError("denied"), [5, 6]]
        with self.assertRaises(SystemExit) as error:
            github_bot.main(["--close-prs"])
        self.assertEqual(error.exception.code, 1)
        repos.assert_called_once_with("test-token")
        self.assertEqual([call.args[1] for call in close.call_args_list], ["a/one", "b/four"])
        self.assertIn("[1/4] a/one failed: denied", progress.getvalue())
        self.assertIn("[4/4] b/four scanning", progress.getvalue())
        self.assertIn("Skipped: 2 | Failed: 1 | PRs closed: 2", progress.getvalue())
        self.assertIn("Closed b/four#6", output.getvalue())

    @mock.patch("sys.stderr", new_callable=io.StringIO)
    @mock.patch("github_api.get_repositories", return_value=[])
    def test_empty_list(self, repos, progress):
        github_bot.main(["--close-prs"])
        self.assertIn("Repositories: 0", progress.getvalue())

    @mock.patch("urllib.request.urlopen")
    @mock.patch("github_api.PER_PAGE", 2)
    @mock.patch("github_api.datetime", wraps=datetime)
    def test_collects_pages_then_comments_and_closes_only_inactive_prs(self, clock, open_url):
        clock.now.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
        pulls = [
            {"number": 1, "updated_at": "2026-10-31T23:59:59Z"},
            {"number": 2, "updated_at": "2026-11-01T00:00:00Z"},
            {"number": 3, "created_at": "2026-09-01T00:00:00Z", "updated_at": "2026-11-02T00:00:00Z"},
        ]
        open_url.side_effect = [
            io.BytesIO(json.dumps(data).encode()) for data in (pulls[:2], pulls[2:], [],
                dict(pulls[0], state="open", draft=True), {}, {})
        ]
        with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            github_bot.main(["--close-prs", "--repo", "owner/project"])
        self.assertEqual(output.getvalue(), "Closed owner/project#1\n")
        first, second, history, detail, comment, close = [call.args[0] for call in open_url.call_args_list]
        self.assertIn("/repos/owner/project/pulls?state=open", first.full_url)
        self.assertIn("&page=2", second.full_url)
        self.assertEqual(comment.get_method(), "POST")
        self.assertTrue(comment.full_url.endswith("/repos/owner/project/issues/1/comments"))
        self.assertEqual(json.loads(comment.data), {"body": github_bot.load_message("--close-prs")})
        self.assertEqual(close.get_method(), "PATCH")
        self.assertTrue(close.full_url.endswith("/repos/owner/project/pulls/1"))
        self.assertEqual(json.loads(close.data), {"state": "closed"})

    def test_failed_comment_prevents_close(self):
        pulls = [{"number": 1, "updated_at": "2001-01-01T00:00:00Z"}]
        with mock.patch.object(github_api, "_request", side_effect=[
            pulls, [], dict(pulls[0], state="open", draft=True), github_api.GitHubAPIError("comment failed")
        ]) as request:
            with self.assertRaisesRegex(github_api.GitHubAPIError, "comment failed"):
                list(github_api.close_old_prs("token", "owner/project", "message"))
        self.assertEqual(request.call_count, 4)
        self.assertEqual(request.call_args.args[2], "POST")

    def test_protect_ready_and_unknown_prs(self):
        old = dict(number=1, updated_at="2001-01-01T00:00:00Z", state="open",
                   head={"sha": "abc"}, mergeable=True, mergeable_state="clean")
        for current in (old, dict(old, mergeable=None), dict(old, mergeable_state="unknown")):
            with self.subTest(current=current), mock.patch("github_api._request", side_effect=[
                [old], [], current, {"check_runs": []}, {"total_count": 1, "state": "success"}
            ]) as request:
                self.assertEqual(list(github_api.close_old_prs("token", "o/r", "msg")), [])
                self.assertTrue(all(len(call.args) == 2 for call in request.call_args_list))

    def test_close_blocked_pr_without_repeating_comment(self):
        old = dict(number=1, updated_at="2001-01-01T00:00:00Z", state="open",
                   mergeable=True, mergeable_state="blocked")
        with mock.patch("github_api._request", side_effect=[
            [old], [{"body": "msg"}], old, {}
        ]) as request:
            self.assertEqual(list(github_api.close_old_prs("token", "o/r", "msg")), [1])
            self.assertEqual(request.call_args.args[2], "PATCH")
