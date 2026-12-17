import io
import json
import unittest
from unittest import mock

import github_api
from test_github_bot import github_bot


@mock.patch.dict("os.environ", GH_TOKEN="token")
@mock.patch("sys.stderr", new_callable=io.StringIO)
@mock.patch("sys.stdout", new_callable=io.StringIO)
class BuildTests(unittest.TestCase):
    @mock.patch("urllib.request.urlopen")
    def test_only_pending_current_open_heads(self, request, output, progress):
        run = dict(event="pull_request", conclusion="action_required", head_sha="abc",
                   pull_requests=[{"number": 4}])
        fork = dict(run, pull_requests=[], head_repository={"id": 8}, head_branch="fix")
        runs = [
            dict(run, id=1), dict(fork, id=2),
            dict(run, id=3, head_sha="old"),
            dict(run, id=4, pull_requests=[{"number": 99}]),
            dict(run, id=5, event="push"),
            dict(run, id=6, conclusion="success"),
            dict(fork, id=7, head_repository={"id": 9}),
        ]
        pulls = [{"number": 4, "head": {"sha": "abc", "repo": {"id": 8}, "ref": "fix"}}]
        request.side_effect = [
            io.BytesIO(json.dumps({"workflow_runs": runs}).encode()),
            io.BytesIO(json.dumps(pulls).encode()), io.BytesIO(b""), io.BytesIO(b"{}"),
        ]
        github_bot.main(["--run-pr-builds", "--repo", "a/b"])
        scan, prs, first, second = [call.args[0] for call in request.call_args_list]
        self.assertIn("status=action_required", scan.full_url)
        self.assertIn("event=pull_request", scan.full_url)
        self.assertIn("state=open", prs.full_url)
        for i, req in enumerate([first, second], 1):
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.full_url, f"https://api.github.com/repos/a/b/actions/runs/{i}/approve")
        self.assertIn("Builds approved: 2", progress.getvalue())

    @mock.patch("github_api._request")
    def test_multiple_repos_and_partial_failure(self, request, output, progress):
        runs = [dict(id=i, event="pull_request", conclusion="action_required",
                     head_sha="abc", pull_requests=[{"number": 4}]) for i in (1, 2)]
        request.side_effect = [
            [{"full_name": "a/b"}, {"full_name": "c/d"}],
            {"workflow_runs": runs}, [{"number": 4, "head": {"sha": "abc"}}],
            github_api.GitHubAPIError("denied"), {}, {"workflow_runs": []},
        ]
        with self.assertRaises(SystemExit) as error:
            github_bot.main(["--run-pr-builds"])
        self.assertEqual(error.exception.code, 1)
        self.assertIn("a/b/actions/runs/2", output.getvalue())
        self.assertIn("[2/2] c/d", progress.getvalue())
        self.assertIn("Failed: 1 | Builds approved: 1", progress.getvalue())
