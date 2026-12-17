"""Local calendar-day activity logs and SMTP reports."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from email.message import EmailMessage
import os
from pathlib import Path
import shlex
import smtplib
import ssl
import sys


LOG_DIR = Path(__file__).resolve().parent / "logs"


def record(text):
    now = datetime.now().astimezone()
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "GITHUB_BOT_SMTP_PASSWORD"):
        secret = os.getenv(key)
        if secret:
            text = text.replace(secret, "[redacted]")
    path = LOG_DIR / f"{now.date()}.log"
    with path.open("a", encoding="utf-8") as log:
        log.write(f"{now:%H:%M:%S%z} {text}\n")


class LoggedStream:
    """Keep console output intact and record complete lines in the daily log."""

    def __init__(self, stream):
        self.stream = stream
        self.pending = ""

    def write(self, text):
        count = self.stream.write(text)
        lines = (self.pending + text).split("\n")
        self.pending = lines.pop()
        for line in lines:
            record(line)
        return count

    def flush(self):
        self.stream.flush()
        if self.pending:
            record(self.pending)
            self.pending = ""


@contextmanager
def logged_command(argv):
    LOG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    record("Started " + " ".join(shlex.quote(arg) for arg in argv))
    out, err = LoggedStream(sys.stdout), LoggedStream(sys.stderr)
    result = "Finished successfully"
    try:
        with redirect_stdout(out), redirect_stderr(err):
            yield
    except SystemExit as exc:
        if exc.code:
            result = f"Failed with exit code {exc.code}"
        raise
    except BaseException as exc:
        result = f"Failed with {type(exc).__name__}"
        raise
    finally:
        out.flush()
        err.flush()
        record(result)


def daily_report(day):
    path = LOG_DIR / f"{day}.log"
    try:
        log = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        log = ""
    message = EmailMessage()
    message["Subject"] = f"GitHub bot activity for {day}"
    if not log.strip():
        message.set_content(f"No activity recorded for {day}.")
        return message

    lines = [line.partition(" ")[2] for line in log.splitlines()]
    summary = [line for line in lines if line.startswith(
        ("Started ", "Repositories:", "Failed with ", "Finished successfully")
    ) or " failed:" in line]
    message.set_content(f"GitHub bot activity for {day}\n\n" + "\n".join(summary)
                        + "\n\nFull activity log attached.")
    message.add_attachment(log, subtype="plain", filename=path.name)
    return message


def send_daily():
    recipient = os.getenv("GITHUB_BOT_EMAIL", "").strip()
    if not recipient:
        raise ValueError("set GITHUB_BOT_EMAIL to the report recipient")
    host = os.getenv("GITHUB_BOT_SMTP_HOST", "localhost")
    port = int(os.getenv("GITHUB_BOT_SMTP_PORT", "25" if host == "localhost" else "587"))
    user = os.getenv("GITHUB_BOT_SMTP_USER")
    password = os.getenv("GITHUB_BOT_SMTP_PASSWORD")
    if bool(user) != bool(password):
        raise ValueError("set both GITHUB_BOT_SMTP_USER and GITHUB_BOT_SMTP_PASSWORD")

    day = datetime.now().date() - timedelta(days=1)
    message = daily_report(day)
    message["To"] = recipient
    message["From"] = os.getenv("GITHUB_BOT_EMAIL_FROM") or user or recipient
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        if host != "localhost" or user:
            smtp.starttls(context=ssl.create_default_context())
        if user:
            smtp.login(user, password)
        smtp.send_message(message)
    return day
