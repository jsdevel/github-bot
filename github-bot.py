#!/usr/bin/env python3
"""Command-line entry point for github-bot."""

import argparse
import os
from pathlib import Path
import re
import sys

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


def run_close_prs(token, repo):
    message = load_message("--close-prs")
    if repo is None:
        status("Loading accessible repositories...")
        repositories = github_api.get_repositories(token)
    else:
        if not re.fullmatch(r"[\w-]+/[\w.-]+", repo) or repo.split("/")[1] in (".", ".."):
            raise ValueError("expected --repo OWNER/REPO")
        repositories = [{"full_name": repo}]

    total = len(repositories)
    closed = skipped = failed = 0
    for index, repository in enumerate(repositories, 1):
        name = repository["full_name"]
        label = f"[{index}/{total}] {name}"
        if repository.get("archived") or github_api.repository_access(repository) == "read":
            skipped += 1
            status(f"{label} skipped (archived or read-only)")
            continue

        status(f"{label} scanning open PRs...")
        before = closed
        try:
            for number in github_api.close_old_prs(token, name, message):
                closed += 1
                print(f"Closed {name}#{number}", flush=True)
        except (github_api.GitHubAPIError, OSError, ValueError) as error:
            failed += 1
            status(f"{label} failed: {error}")
            continue
        status(f"{label} closed {closed - before} PRs")

    status(f"Repositories: {total} | Skipped: {skipped} | Failed: {failed} | PRs closed: {closed}")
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
    parser = argparse.ArgumentParser(description="Manage GitHub repositories and pull requests.")
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument(
        "--list-repos",
        action="store_true",
        help="list accessible repositories and show your access level",
    )
    commands.add_argument(
        "--close-prs", action="store_true",
        help="comment on and close open PRs created more than 30 days ago",
    )
    parser.add_argument("--repo", metavar="OWNER/REPO", help="target for --close-prs (default: all listed repositories)")
    args = parser.parse_args(argv)
    if args.repo is not None and not args.close_prs:
        parser.error("--repo requires --close-prs")
    if not (args.list_repos or args.close_prs):
        return

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        parser.error("set GH_TOKEN or GITHUB_TOKEN to a GitHub personal access token")

    try:
        if args.list_repos:
            print(format_repositories(github_api.get_repositories(token)))
        else:
            run_close_prs(token, args.repo)
    except (github_api.GitHubAPIError, OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
