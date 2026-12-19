from datetime import datetime
import io
from pathlib import Path
import smtplib
import tempfile
import unittest
from unittest import mock

import activity
from test_github_bot import github_bot


class ActivityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name) / "logs"
        for patch in (
            mock.patch.object(activity, "LOG_DIR", self.logs),
            mock.patch.dict("os.environ", {}, clear=True),
            mock.patch("sys.stdout", new_callable=io.StringIO),
            mock.patch("sys.stderr", new_callable=io.StringIO),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        clock = mock.patch.object(activity, "datetime")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.now.return_value = datetime(2026, 1, 1, 1)

    @mock.patch.dict("os.environ", GH_TOKEN="token")
    @mock.patch("github_api.get_repositories")
    def test_daily_fork_rotation(self, repositories):
        forks = [dict(full_name=f"owner/f{i}", fork=True, archived=True) for i in range(6)]
        repositories.return_value = forks + [dict(full_name="owner/source", archived=True)]
        scan = activity.merge_report()
        end = self.clock.now().astimezone()
        selections = []
        for day in (end, end + activity.timedelta(days=1)):
            report = activity.daily_report(day, scan)
            plain = report.get_body(("plain",)).get_content()
            html = report.get_body().get_content()
            self.assertIn("Forks to review", plain)
            self.assertNotIn("owner/source", plain + html)
            links = {line.strip()[2:] for line in plain.splitlines() if line.startswith("  - ")}
            self.assertEqual(len(links), 3)
            for url in links:
                self.assertIn(f'href="{url}"', html)
            selections.append(links)
        self.assertEqual(set.union(*selections), {f"https://github.com/owner/f{i}" for i in range(6)})
        repositories.assert_called_once_with("token")

    def test_fewer_than_three_forks(self):
        for forks in ([], ["owner/a"], ["owner/a", "owner/b"]):
            self.assertEqual(activity.forks_for_review(forks, self.clock.now().date()), forks)

    def test_append_errors_and_redaction(self):
        with self.assertRaises(SystemExit):
            github_bot.main(["--list-repos"])
        with mock.patch.dict("os.environ", GH_TOKEN="sensitive-value"):
            with activity.logged_command(["--future"]):
                print("result sensitive-value")
        log = (self.logs / "2026-01-01.log").read_text()
        self.assertIn("Started --list-repos", log)
        self.assertIn("set GH_TOKEN", log)
        self.assertIn("Failed with exit code 2", log)
        self.assertIn("Started --future", log)
        self.assertIn("result [redacted]", log)
        self.assertNotIn("sensitive-value", log)

    @mock.patch.dict("os.environ", GITHUB_BOT_EMAIL="me@example.com")
    @mock.patch("activity.smtplib.SMTP")
    def test_daily(self, smtp):
        self.clock.now.return_value = datetime(2025, 12, 31, 23)
        with activity.logged_command(["--close-issues"]):
            print("Closed owner/project#1")
            print("Repositories: 2 | Skipped: 1 | Issues closed: 1")
            self.clock.now.return_value = datetime(2026, 1, 1, 0)
            print("today only")
        self.clock.now.return_value = datetime(2026, 1, 1, 1)
        github_bot.main(["--daily"])
        mail = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(mail["To"], "me@example.com")
        self.assertIn("2026-01-01", mail["Subject"])
        self.assertIn('href="https://github.com/owner/project/issues/1">#1</a> <em>Closed</em>', mail.get_body().get_content())
        for kind in ("html", "plain"):
            self.assertNotIn("Skipped", mail.get_body((kind,)).get_content())
        attachment, = mail.iter_attachments()
        self.assertIn("Closed owner/project#1", attachment.get_content())
        self.assertIn("today only", attachment.get_content())
        self.assertIn("Started --daily", (self.logs / "2026-01-01.log").read_text())

    @mock.patch("activity.smtplib.SMTP")
    def test_no_recipient(self, smtp):
        with self.assertRaises(SystemExit):
            github_bot.main(["--daily"])
        smtp.assert_not_called()

    @mock.patch.dict("os.environ", GITHUB_BOT_EMAIL="me@example.com",
                     GITHUB_BOT_SMTP_HOST="smtp.example.com",
                     GITHUB_BOT_SMTP_USER="user@example.com", GITHUB_BOT_SMTP_PASSWORD="password")
    @mock.patch("activity.smtplib.SMTP")
    def test_no_activity_and_authenticated_delivery(self, smtp):
        github_bot.main(["--daily"])
        client = smtp.return_value.__enter__.return_value
        client.starttls.assert_called_once()
        client.login.assert_called_once_with("user@example.com", "password")
        self.assertIn("No activity", client.send_message.call_args.args[0].get_body().get_content())

    @mock.patch.dict("os.environ", GH_TOKEN="token")
    @mock.patch("github_api._request")
    def test_ready_links_and_window(self, request):
        self.logs.mkdir()
        end = self.clock.now().astimezone()
        start = (end - activity.timedelta(hours=24)).astimezone()
        (self.logs / f"{start.date()}.log").write_text(
            f"{start:%H:%M:%S%z} Closed old#1\n"
            f"{start:%H:%M}:01{start:%z} Commented on owner/project#2\n")
        pull = dict(number=3, state="open", mergeable=True, mergeable_state="clean",
                    head={"sha": "abc"}, title="Fix build", html_url="https://github.com/o/r/pull/3")
        request.side_effect = [
            [{"full_name": "o/r"}, {"full_name": "o/other"}],
            [{"draft": True}, {"number": 4}, {"number": 3}],
            dict(pull, mergeable_state="blocked"), pull,
            {"check_runs": [{"status": "completed", "conclusion": "success"}]},
            {"total_count": 0, "state": "pending"},
            activity.github_api.GitHubAPIError("unavailable"),
        ]
        report = activity.daily_report(end)
        body = report.get_body().get_content()
        self.assertIn("#2</a> <em>Commented on</em>", body)
        self.assertNotIn("old#1", report.as_string())
        self.assertEqual(body.count(pull["html_url"]), 1)
        self.assertIn("Scan incomplete for o/other", body)

    @mock.patch("github_api._request")
    def test_build_states(self, request):
        for conclusion, state, expected in [
            ("success", "failure", False), ("success", "pending", False),
            ("failure", "success", False), (None, "success", False),
            ("skipped", None, False), ("neutral", "success", True),
            ("absent", None, False), ("absent", "success", True),
        ]:
            with self.subTest(conclusion=conclusion, state=state):
                runs = [] if conclusion == "absent" else [
                    dict(status="completed" if conclusion else "queued", conclusion=conclusion)]
                request.side_effect = [{"check_runs": runs}, dict(total_count=int(bool(state)), state=state)]
                self.assertEqual(activity.github_api._passing_builds("token", "/repos/o/r", "abc"), expected)

    @mock.patch("activity.merge_report")
    def test_grouped_links_and_escaping(self, scan):
        scan.return_value = ({"o/r": [
            ("#1", "https://github.com/o/r/pull/1", "<fix> & test"),
            ("#2", "https://github.com/o/r/pull/2", "Another change"),
        ]}, [], ["Error <details>"])
        report = activity.daily_report(self.clock.now().astimezone())
        html = report.get_body().get_content()
        self.assertEqual(html.count("<strong>o/r</strong>"), 1)
        self.assertIn('<li><a href="https://github.com/o/r/pull/1">#1</a> &lt;fix&gt; &amp; test</li>', html)
        self.assertIn("#2</a> Another change", html)
        self.assertIn("<em>Error &lt;details&gt;</em>", html)
        self.assertIn("https://github.com/o/r/pull/2", report.get_body(("plain",)).get_content())

    @mock.patch.dict("os.environ", GH_TOKEN="token")
    def test_maintenance_order_and_report_after_failure(self):
        calls = mock.Mock()
        calls.process.side_effect = [None, SystemExit(1), None, None, None]
        with mock.patch.object(activity, "merge_report", calls.scan), \
             mock.patch.object(github_bot, "run_repositories", calls.process), \
             mock.patch.object(activity, "send_daily", calls.email), \
             self.assertRaises(SystemExit) as error:
            github_bot.main(["--run-daily"])
        self.assertEqual(error.exception.code, 1)
        self.assertEqual(calls.mock_calls, [
            mock.call.scan(),
            mock.call.process("token", None, "--run-pr-builds"),
            mock.call.process("token", None, "--close-prs"),
            mock.call.process("token", None, "--update-prs"),
            mock.call.process("token", None, "--request-rebase"),
            mock.call.process("token", None, "--close-issues"),
            mock.call.email(calls.scan.return_value),
        ])

    @mock.patch.dict("os.environ", GH_TOKEN="token")
    @mock.patch.object(activity, "merge_report")
    @mock.patch.object(github_bot, "run_repositories")
    @mock.patch.object(activity, "send_daily")
    def test_smtp_authentication_failure(self, send, process, scan):
        send.side_effect = smtplib.SMTPAuthenticationError(535, b"private server response")
        for command in ("--daily", "--run-daily"):
            with self.subTest(command=command), mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
                with self.assertRaises(SystemExit) as error:
                    github_bot.main([command])
                self.assertEqual(error.exception.code, 1)
                output = stderr.getvalue()
                self.assertIn("SMTP authentication failed (535)", output)
                self.assertIn("Retry with --daily", output)
                self.assertNotIn("usage:", output)
                self.assertNotIn("private server response", output)
