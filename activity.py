"""Local calendar-day activity logs and SMTP reports."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from datetime import datetime as Timestamp
from email.message import EmailMessage
from html import escape
import os
import re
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
        return {}, None, ["Repository scan unavailable. Set GH_TOKEN or GITHUB_TOKEN."]
    errors = (github_api.GitHubAPIError, OSError, ValueError)
    try:
        repos = github_api.get_repositories(token)
    except errors as error:
        return {}, None, [f"Repository scan failed: {error}"]
    results = {}
    warnings = []
    for repo in repos:
        if repo.get("archived") or github_api.repository_access(repo) == "read":
            continue
        name = repo["full_name"]
        try:
            for pull in github_api.ready_prs(token, name):
                results.setdefault(name, []).append(
                    (f"#{pull['number']}", pull["html_url"], pull["title"]))
        except errors as error:
            warnings.append(f"Scan incomplete for {name}: {error}")
    forks = sorted({repo["full_name"] for repo in github_api.fork_repositories(repos)})
    return results, forks, warnings


def forks_for_review(forks, day):
    if len(forks) <= 3:
        return forks
    start = day.toordinal() * 3 % len(forks)
    return [forks[(start + offset) % len(forks)] for offset in range(3)]


def action_report(records):
    groups = {}
    warnings = []
    for _, text in records:
        item = re.fullmatch(r"(Closed|Commented on) ([\w.-]+/[\w.-]+)#(\d+)", text)
        run = re.fullmatch(r"Approved https://github.com/([\w.-]+/[\w.-]+)/actions/runs/(\d+)", text)
        if item:
            action, repo, number = item.groups()
            # GitHub's issue URLs also resolve PRs in the shared number space.
            url = f"https://github.com/{repo}/issues/{number}"
            entry = (f"#{number}", url, action)
        elif run:
            repo, number = run.groups()
            entry = (f"Run {number}", text.removeprefix("Approved "), "Build approved")
        elif text.startswith("Failed with ") or " failed:" in text:
            warnings.append(text)
            continue
        else:
            continue
        groups.setdefault(repo, []).append(entry)
    return groups, warnings


def daily_report(end, scan=None):
    start = end - timedelta(hours=24)
    records = list(recent_log(start, end))
    actions, failures = action_report(records)
    ready, forks, warnings = merge_report() if scan is None else scan
    message = EmailMessage()
    status = "Scan incomplete" if warnings else f"{sum(map(len, ready.values()))} ready to merge"
    message["Subject"] = f"GitHub bot · {end:%Y-%m-%d} · {status}"
    plain = []
    html = ['<div style="font:15px/1.5 Arial,sans-serif">']
    for title, groups, empty in (
        ("Ready to merge", ready, "No matching PRs found." if not warnings else "No confirmed matches."),
        ("Actions in the last 24 hours", actions, "No activity recorded." if not records else "No actions recorded."),
    ):
        plain.append(title)
        html.append(f'<h2 style="font-size:18px">{title}</h2>')
        if not groups:
            plain.append(empty)
            html.append(f"<em>{empty}</em>")
        for repo, entries in sorted(groups.items()):
            plain.append(repo)
            html.append(f'<strong>{escape(repo)}</strong><ul style="margin-top:4px">')
            for label, url, description in entries:
                plain.append(f"  - {label} {description} ({url})")
                detail = escape(description)
                if groups is actions:
                    detail = f"<em>{detail}</em>"
                html.append(f'<li><a href="{escape(url)}">{escape(label)}</a> {detail}</li>')
            html.append("</ul>")
        plain.append("")
    if forks is not None:
        plain.append("Forks to review")
        html.append('<h2 style="font-size:18px">Forks to review</h2>')
        if forks:
            html.append("<ul>")
            for name in forks_for_review(forks, end.date()):
                url = f"https://github.com/{name}"
                plain.append(f"  - {url}")
                html.append(f'<li><a href="{escape(url)}">{escape(name)}</a></li>')
            html.append("</ul>")
        else:
            plain.append("No forks found.")
            html.append("<em>No forks found.</em>")
        plain.append("")
    if failures or warnings:
        plain.extend(["Warnings", *failures, *warnings])
        html.append("<strong>Warnings</strong><ul>")
        html.extend(f"<li><em>{escape(note)}</em></li>" for note in failures + warnings)
        html.append("</ul>")
    html.append("</div>")
    message.set_content("\n".join(plain))
    message.add_alternative("\n".join(html), subtype="html")
    if records:
        log = "".join(line + "\n" for line, _ in records)
        message.add_attachment(log, subtype="plain", filename="last-24-hours.log")
    return message


def send_daily(scan=None):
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
    message = daily_report(end, scan)
    message["To"] = recipient
    message["From"] = os.getenv("GITHUB_BOT_EMAIL_FROM") or user or recipient
    with smtplib.SMTP(host, port, timeout=30) as smtp:
        if host != "localhost" or user:
            smtp.starttls(context=ssl.create_default_context())
        if user:
            smtp.login(user, password)
        smtp.send_message(message)
    return end
