"""GitHub repository API and permission helpers."""

from datetime import datetime, timedelta, timezone
import json
import urllib.error
import urllib.parse
import urllib.request


API_URL = "https://api.github.com"
PER_PAGE = 100


class GitHubAPIError(Exception):
    """A GitHub request failed."""


def _request(token, path, method="GET", body=None):
    request = urllib.request.Request(
        f"{API_URL}{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "github-bot",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        details = error.read().decode("utf-8", errors="replace").strip()
        raise GitHubAPIError(
            f"GitHub API request failed (HTTP {error.code}): {details or error.reason}"
        ) from error
    except urllib.error.URLError as error:
        raise GitHubAPIError(f"could not connect to GitHub API: {error.reason}") from error


def _list_pages(token, path, **params):
    items = []
    page = 1
    while True:
        query = urllib.parse.urlencode(dict(params, per_page=PER_PAGE, page=page))
        batch = _request(token, f"{path}?{query}")
        if not isinstance(batch, list):
            raise GitHubAPIError(f"Expected a list from {path}")
        items.extend(batch)
        if len(batch) < PER_PAGE:
            return items
        page += 1


def get_repositories(token):
    return _list_pages(token, "/user/repos", affiliation="owner,collaborator,organization_member")


def close_old_prs(token, repo, message):
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    base = f"/repos/{repo}"
    # Collect all pages before closing PRs changes the open list.
    pulls = _list_pages(token, f"{base}/pulls", state="open")
    for pull in pulls:
        created = datetime.fromisoformat(pull["created_at"].replace("Z", "+00:00"))
        if created >= cutoff:
            continue
        number = pull["number"]
        _request(token, f"{base}/issues/{number}/comments", "POST", {"body": message})
        _request(token, f"{base}/pulls/{number}", "PATCH", {"state": "closed"})
        yield number


def repository_access(repository):
    permissions = repository.get("permissions") or {}
    if permissions.get("admin"):
        return "admin"
    if permissions.get("push") or permissions.get("maintain"):
        return "write"
    if permissions.get("pull") or permissions.get("triage"):
        return "read"
    return "unknown"
