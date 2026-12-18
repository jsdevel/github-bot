"""Local calendar-day activity logs and SMTP reports."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from datetime import datetime as Timestamp
from email.message import EmailMessage
import os
from pathlib import Path
import shlex
import smtplib
import ssl
import sys

import github_api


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


def recent_log(start, end):
    day = start.astimezone().date()
    while day <= end.astimezone().date():
        path = LOG_DIR / f"{day}.log"
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                stamp, _, text = line.partition(" ")
                try:
                    when = Timestamp.strptime(f"{day} {stamp}", "%Y-%m-%d %H:%M:%S%z")
                except ValueError:
                    continue
                if start < when <= end and text != "Started --daily":
                    yield f"{day} {line}", text
        day += timedelta(days=1)


def merge_report():
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if not token:
        return "PR scan skipped. Set GH_TOKEN or GITHUB_TOKEN."
    errors = (github_api.GitHubAPIError, OSError, ValueError)
    try:
        repos = github_api.get_repositories(token)
    except errors as error:
        return f"PR scan failed: {error}"
    results = []
    warnings = []
    for repo in repos:
        if repo.get("archived") or github_api.repository_access(repo) == "read":
            continue
        name = repo["full_name"]
        try:
            for pull in github_api.ready_prs(token, name):
                results.append(f"{name}#{pull['number']} {pull['title']}\n{pull['html_url']}")
        except errors as error:
            warnings.append(f"Scan incomplete for {name}: {error}")
    if not results:
        results.append("No matching PRs found.")
    if warnings:
        results.extend(["", "Scan warnings", *warnings])
    return "\n".join(results)


def daily_report(end):
    start = end - timedelta(hours=24)
    records = list(recent_log(start, end))
    message = EmailMessage()
    message["Subject"] = f"GitHub bot activity for the last 24 hours ending {end:%Y-%m-%d %H:%M %z}"
    summary = [line for line, text in records if text.startswith(
        ("Closed ", "Approved ", "Commented on ", "Started ", "Repositories:", "Failed with ")
    ) or " failed:" in text]
    body = [f"Activity from {start.astimezone()} to {end}", *summary]
    if not summary:
        body.append("No activity recorded." if not records else "No actions recorded.")
    body.extend(["", "Open PRs ready to merge with passing builds", merge_report()])
    message.set_content("\n".join(body))
    if records:
        log = "".join(line + "\n" for line, _ in records)
        message.add_attachment(log, subtype="plain", filename="last-24-hours.log")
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

    end = datetime.now().astimezone()
    message = daily_report(end)
    message["To"] = recipient
    message["From"] = os.getenv("GITHUB_BOT_EMAIL_FROM") or user or recipient
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        if host != "localhost" or user:
            smtp.starttls(context=ssl.create_default_context())
        if user:
            smtp.login(user, password)
        smtp.send_message(message)
    return end
