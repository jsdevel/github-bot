#!/usr/bin/env python3
"""Command-line entry point for github-bot."""

import argparse
import json
import os
import urllib.error
import urllib.parse
import urllib.request


API_URL = "https://api.github.com/user/repos"
PER_PAGE = 100


def get_repositories(token):
    repositories = []
    page = 1

    while True:
        query = urllib.parse.urlencode(
            {
                "affiliation": "owner,collaborator,organization_member",
                "per_page": PER_PAGE,
                "page": page,
            }
        )
        request = urllib.request.Request(
            f"{API_URL}?{query}",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "github-bot",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            page_repositories = json.load(response)

        if not isinstance(page_repositories, list):
            raise ValueError("GitHub API returned an unexpected repository list.")
        repositories.extend(page_repositories)
        if len(page_repositories) < PER_PAGE:
            return repositories
        page += 1


def repository_access(repository):
    permissions = repository.get("permissions") or {}
    if permissions.get("admin"):
        return "admin"
    if permissions.get("push") or permissions.get("maintain"):
        return "write"
    if permissions.get("pull") or permissions.get("triage"):
        return "read"
    return "unknown"


def format_repositories(repositories):
    if not repositories:
        return "No accessible repositories found."

    rows = [
        (repository.get("full_name", "(unknown repository)"), repository_access(repository))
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


def main(argv=None):
    parser = argparse.ArgumentParser(description="List GitHub repositories and your access level.")
    parser.add_argument(
        "--list-repos",
        action="store_true",
        help="list accessible repositories and show your access level",
    )
    args = parser.parse_args(argv)

    if args.list_repos:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not token:
            parser.error("set GH_TOKEN or GITHUB_TOKEN to a GitHub personal access token")

        try:
            repositories = get_repositories(token)
        except urllib.error.HTTPError as error:
            details = error.read().decode("utf-8", errors="replace").strip()
            parser.error(
                f"GitHub API request failed (HTTP {error.code}): {details or error.reason}"
            )
        except urllib.error.URLError as error:
            parser.error(f"could not connect to GitHub API: {error.reason}")

        print(format_repositories(repositories))


if __name__ == "__main__":
    main()
