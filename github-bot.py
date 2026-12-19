#!/usr/bin/env python3
"""Command-line entry point for github-bot."""

import argparse
import os
from pathlib import Path
import re
import smtplib
import sys

import activity
import github_api


def format_repositories(repositories):
    if not repositories:
        return "No accessible repositories found."

    rows = [
        (repository.get("full_name", "(unknown repository)"), github_api.repository_access(repository))
        for repository in repositories
    ]
    name_width = max(len("REPOSITORY"), *(len(name) for name, _ in rows))
    return "\n".join(
        [
            f"{'REPOSITORY':<{name_width}}  ACCESS",
            f"{'-' * name_width}  ------",
            *(f"{name:<{name_width}}  {access}" for name, access in rows),
        ]
    )


def status(text):
    print(text, file=sys.stderr, flush=True)


def run_repositories(token, repo, command):
    builds = command == "--run-pr-builds"
    message = None if builds else load_message(command)
    scan = "open PRs"
    if builds:
        scan = "pending PR builds"
        action, metric = "approved", "Builds approved"
    elif command == "--close-issues":
        scan = "open issues"
        action, metric, process = "closed", "Issues closed", github_api.close_old_issues
    elif command == "--request-rebase":
        action, metric, process = "commented on", "Rebases requested", github_api.request_rebase
    elif command == "--update-prs":
        action, metric, process = "commented on", "PRs updated", github_api.update_prs
    else:
        action, metric, process = "closed", "PRs closed", github_api.close_old_prs
    if repo is None:
        status("Loading accessible repositories...")
        repositories = github_api.get_repositories(token)
    else:
        if not re.fullmatch(r"[\w-]+/[\w.-]+", repo) or repo.split("/")[1] in (".", ".."):
            raise ValueError("expected --repo OWNER/REPO")
        repositories = [{"full_name": repo}]

    total = len(repositories)
    completed = skipped = failed = 0
    for index, repository in enumerate(repositories, 1):
        name = repository["full_name"]
        label = f"[{index}/{total}] {name}"
        if repository.get("archived") or github_api.repository_access(repository) == "read":
            skipped += 1
            status(f"{label} skipped (archived or read-only)")
            continue

        status(f"{label} scanning {scan}...")
        before = completed
        errors = False
        try:
            if builds:
                for run_id in github_api.pending_pr_builds(token, name):
                    try:
                        github_api.approve_build(token, name, run_id)
                    except github_api.GitHubAPIError as error:
                        status(f"{label} run {run_id} failed: {error}")
                        errors = True
                        continue
                    completed += 1
                    print(f"Approved https://github.com/{name}/actions/runs/{run_id}", flush=True)
            else:
                for number in process(token, name, message):
                    completed += 1
                    print(f"{action.capitalize()} {name}#{number}", flush=True)
        except (github_api.GitHubAPIError, OSError, ValueError) as error:
            status(f"{label} failed: {error}")
            errors = True
        if errors:
            failed += 1
        status(f"{label} {action} {completed - before}")

    status(f"Repositories: {total} | Skipped: {skipped} | Failed: {failed} | {metric}: {completed}")
    if failed:
        raise SystemExit(1)


def load_message(command):
    content = Path(__file__).with_name("messages.md").read_text(encoding="utf-8")
    sections = re.split(r"^## (.+)$", content, flags=re.MULTILINE)
    message = dict(zip(sections[1::2], sections[2::2])).get(command, "").strip()
    if not message:
        raise ValueError(f"missing message for {command} in messages.md")
    return message


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    with activity.logged_command(argv):
        run(argv)


def email_report(*args):
    try:
        return activity.send_daily(*args)
    except smtplib.SMTPAuthenticationError as error:
        print(f"Daily email failed: SMTP authentication failed ({error.smtp_code}). "
              "Check GITHUB_BOT_SMTP_USER and GITHUB_BOT_SMTP_PASSWORD "
              "for the account running the bot. Retry with --daily.",
              file=sys.stderr)
        raise SystemExit(1) from None


def run_daily(token):
    scan = activity.merge_report()
    failed = False
    # Close inactive PRs before reminders can reset their inactivity window.
    for command in ("--run-pr-builds", "--close-prs", "--update-prs",
                    "--request-rebase", "--close-issues"):
        try:
            run_repositories(token, None, command)
        except (github_api.GitHubAPIError, OSError, ValueError, SystemExit) as error:
            status(f"{command} failed: {error}")
            failed = True
    day = email_report(scan)
    print(f"Submitted activity report for {day} to SMTP server")
    if failed:
        raise SystemExit(1)


def run(argv):
    parser = argparse.ArgumentParser(description="Manage GitHub repositories, issues and pull requests.")
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument(
        "--run-daily", action="store_true", help="run all maintenance commands and email the report",
    )
    commands.add_argument(
        "--daily", action="store_true", help="email actions from the last 24 hours and merge-ready PRs",
    )
    commands.add_argument(
        "--list-repos",
        action="store_true",
        help="list accessible repositories and show your access level",
    )
    commands.add_argument(
        "--close-issues", dest="command", action="store_const", const="--close-issues",
        help="comment on and close open issues inactive for more than 30 days",
    )
    commands.add_argument(
        "--close-prs", dest="command", action="store_const", const="--close-prs",
        help="comment on and close PRs that are not merge-ready and have been inactive for more than 30 days",
    )
    commands.add_argument(
        "--run-pr-builds", dest="command", action="store_const", const="--run-pr-builds",
        help="approve pending GitHub Actions runs for open PRs (executes contributor code)",
    )
    commands.add_argument(
        "--update-prs", dest="command", action="store_const", const="--update-prs",
        help="comment on failing open PRs with no subsequent author activity or commits",
    )
    commands.add_argument(
        "--request-rebase", dest="command", action="store_const", const="--request-rebase",
        help="ask authors of non-draft PRs behind main or master to update their branch",
    )
    parser.add_argument("--repo", metavar="OWNER/REPO", help="limit an issue or PR command to one repository")
    commands.add_argument("--show-forks", action="store_true", help="list only accessible forks")
    args = parser.parse_args(argv)
    if args.repo is not None and (args.list_repos or not args.command):
        parser.error("--repo requires an issue or PR command")
    if args.daily:
        try:
            day = email_report()
        except (OSError, ValueError) as error:
            parser.error(f"daily email failed: {error}")
        print(f"Submitted activity report for {day} to SMTP server")
        return
    if not (args.list_repos or args.show_forks or args.command or args.run_daily):
        return

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        parser.error("set GH_TOKEN or GITHUB_TOKEN to a GitHub personal access token")

    try:
        if args.run_daily:
            run_daily(token)
        elif args.list_repos or args.show_forks:
            repositories = github_api.get_repositories(token)
            if args.show_forks:
                repositories = github_api.fork_repositories(repositories)
            print(format_repositories(repositories))
        else:
            run_repositories(token, args.repo, args.command)
    except (github_api.GitHubAPIError, OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
