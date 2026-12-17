from datetime import datetime
import io
from pathlib import Path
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
            print("Repositories: 1 | Issues closed: 1")
            self.clock.now.return_value = datetime(2026, 1, 1, 0)
            print("today only")
        github_bot.main(["--daily"])
        mail = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(mail["To"], "me@example.com")
        self.assertIn("2025-12-31", mail["Subject"])
        self.assertIn("Issues closed: 1", mail.get_body().get_content())
        attachment, = mail.iter_attachments()
        self.assertIn("Closed owner/project#1", attachment.get_content())
        self.assertNotIn("today only", attachment.get_content())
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
        self.assertIn("No activity", client.send_message.call_args.args[0].get_content())
