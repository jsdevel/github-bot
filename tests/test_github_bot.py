import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock
import urllib.parse

import github_api


SCRIPT_PATH = pathlib.Path(__file__).resolve().parents[1] / "github-bot.py"
SPEC = importlib.util.spec_from_file_location("github_bot", SCRIPT_PATH)
github_bot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(github_bot)

# Keep mocked CLI runs out of real daily reports.
_test_logs = tempfile.TemporaryDirectory()
github_bot.activity.LOG_DIR = pathlib.Path(_test_logs.name)


class RepositoryAccessTests(unittest.TestCase):
    def test_access_level_uses_highest_permission(self):
        self.assertEqual(
            github_api.repository_access(
                {"permissions": {"admin": True, "push": True, "pull": True}}
            ),
            "admin",
        )
        self.assertEqual(
            github_api.repository_access(
                {"permissions": {"maintain": True, "pull": True}}
            ),
            "write",
        )
        self.assertEqual(
            github_api.repository_access({"permissions": {"triage": True}}),
            "read",
        )
        self.assertEqual(github_api.repository_access({}), "unknown")

    def test_lists_all_pages_with_bearer_token(self):
        first_page = [{"full_name": f"owner/repo-{index}"} for index in range(100)]
        second_page = [{"full_name": "owner/last-repo"}]
        responses = [
            io.BytesIO(json.dumps(first_page).encode()),
            io.BytesIO(json.dumps(second_page).encode()),
        ]
        with mock.patch.object(github_api.urllib.request, "urlopen", side_effect=responses) as open_url:
            repositories = github_api.get_repositories("test-token")

        self.assertEqual(len(repositories), 101)
        first_request = open_url.call_args_list[0].args[0]
        second_request = open_url.call_args_list[1].args[0]
        self.assertEqual(first_request.get_header("Authorization"), "Bearer test-token")
        self.assertEqual(
            urllib.parse.parse_qs(urllib.parse.urlparse(second_request.full_url).query)["page"],
            ["2"],
        )

    def test_request_failure_becomes_cli_error(self):
        failure = github_api.urllib.error.URLError("offline")
        with mock.patch.dict("os.environ", GH_TOKEN="test-token"), mock.patch(
            "urllib.request.urlopen", side_effect=failure
        ), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            with self.assertRaises(SystemExit) as error:
                github_bot.main(["--list-repos"])
        self.assertEqual(error.exception.code, 2)
        self.assertIn("could not connect to GitHub API: offline", stderr.getvalue())

    def test_formats_accessible_repositories(self):
        output = github_bot.format_repositories(
            [
                {"full_name": "alice/project", "permissions": {"push": True}},
                {"full_name": "org/private", "permissions": {"admin": True}},
            ]
        )

        self.assertRegex(output, r"(?m)^alice/project\s+write$")
        self.assertRegex(output, r"(?m)^org/private\s+admin$")
        self.assertEqual(
            github_bot.format_repositories([]),
            "No accessible repositories found.",
        )

    def test_show_forks_lists_only_forks(self):
        repos = [{"full_name": "owner/project"}, {"full_name": "owner/copy", "fork": True}]
        with mock.patch.dict("os.environ", GH_TOKEN="test-token"), mock.patch.object(
            github_api, "get_repositories", return_value=repos
        ):
            for command, expected in [("--show-forks", repos[1:]), ("--list-repos", repos)]:
                with self.subTest(command=command), mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                    github_bot.main([command])
                    self.assertEqual(output.getvalue().strip(), github_bot.format_repositories(expected))

    def test_show_forks_is_a_separate_command(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as error:
            github_bot.main(["--show-forks", "--list-repos"])
        self.assertEqual(error.exception.code, 2)

    def test_list_repos_requires_token(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(SystemExit) as error, mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
                github_bot.main(["--list-repos"])

        self.assertEqual(error.exception.code, 2)
        self.assertIn("set GH_TOKEN or GITHUB_TOKEN", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
