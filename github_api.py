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
            payload = response.read()
            return json.loads(payload) if payload.strip() else None
    except urllib.error.HTTPError as error:
        details = error.read().decode("utf-8", errors="replace").strip()
        raise GitHubAPIError(
            f"GitHub API request failed (HTTP {error.code}): {details or error.reason}"
        ) from error
    except urllib.error.URLError as error:
        raise GitHubAPIError(f"could not connect to GitHub API: {error.reason}") from error


def _list_pages(token, path, *, key=None, **params):
    items = []
    page = 1
    while True:
        query = urllib.parse.urlencode(dict(params, per_page=PER_PAGE, page=page))
        batch = _request(token, f"{path}?{query}")
        if key and isinstance(batch, dict):
            batch = batch.get(key)
        if not isinstance(batch, list):
            raise GitHubAPIError(f"Expected a list from {path}")
        items.extend(batch)
        if len(batch) < PER_PAGE:
            return items
        page += 1


def get_repositories(token):
    return _list_pages(token, "/user/repos", affiliation="owner,collaborator,organization_member")


def fork_repositories(repositories):
    return [repo for repo in repositories if repo.get("fork")]


def close_old_prs(token, repo, message):
    return _close_old_items(token, repo, message, "pulls")


def close_old_issues(token, repo, message):
    return _close_old_items(token, repo, message, "issues")


def _close_old_items(token, repo, message, resource):
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    base = f"/repos/{repo}"
    # Collect all pages before closing items changes the open list.
    items = _list_pages(token, f"{base}/{resource}", state="open")
    for item in items:
        # GitHub includes pull requests in the issues endpoint.
        if resource == "issues" and "pull_request" in item:
            continue
        updated = datetime.fromisoformat(item["updated_at"].replace("Z", "+00:00"))
        if updated >= cutoff:
            continue
        number = item["number"]
        path = f"{base}/{resource}/{number}"
        comments = f"{base}/issues/{number}/comments"
        history = _list_pages(token, comments)
        current = _request(token, path)
        if current["state"] != "open" or current["updated_at"] != item["updated_at"]:
            continue
        if resource == "pulls" and _merge_ready(token, base, current) is not False:
            continue

        # A previous comment may have succeeded while the close failed.
        if not history or (history[-1].get("body") or "").strip() != message:
            _request(token, comments, "POST", {"body": message})
        _request(token, path, "PATCH", {"state": "closed"})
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


def pending_pr_builds(token, repo):
    base = f"/repos/{repo}"
    runs = _list_pages(
        token, f"{base}/actions/runs", key="workflow_runs",
        event="pull_request", status="action_required",
    )
    if not runs:
        return

    pulls = _list_pages(token, f"{base}/pulls", state="open")
    heads = {pr["number"]: pr["head"] for pr in pulls}
    # Fork runs can have an empty pull_requests array.
    forks = {
        (head["repo"]["id"], head["ref"], head["sha"])
        for head in heads.values() if head.get("repo")
    }
    for run in runs:
        if run.get("event") != "pull_request" or run.get("conclusion") != "action_required":
            continue
        sha = run.get("head_sha")
        if not sha:
            continue
        if run.get("pull_requests"):
            if not any(heads.get(pr["number"], {}).get("sha") == sha
                       for pr in run["pull_requests"]):
                continue
        else:
            source = run.get("head_repository") or {}
            if (source.get("id"), run.get("head_branch"), sha) not in forks:
                continue
        yield run["id"]


def approve_build(token, repo, run_id):
    _request(token, f"/repos/{repo}/actions/runs/{run_id}/approve", "POST")


def _failure_time(token, base, pull):
    sha = pull["head"]["sha"]
    runs = _list_pages(
        token, f"{base}/actions/runs", key="workflow_runs",
        event="pull_request", head_sha=sha,
    )
    latest = {}
    for run in runs:
        if run["head_sha"] != sha or run["event"] != "pull_request":
            continue
        links = run.get("pull_requests")
        if links and not any(pr["number"] == pull["number"] for pr in links):
            continue
        if not links:
            source = run.get("head_repository") or {}
            head = pull["head"]
            if source.get("id") != (head.get("repo") or {}).get("id") or run.get("head_branch") != head.get("ref"):
                continue
        workflow = run["workflow_id"]
        if workflow not in latest or run["run_number"] > latest[workflow]["run_number"]:
            latest[workflow] = run

    # GitHub returns UTC timestamps in the same ISO 8601 format.
    return max(
        (run["updated_at"] for run in latest.values()
         if run["status"] == "completed" and run["conclusion"] in ("failure", "timed_out")),
        default=None,
    )


def _has_activity(token, base, pull, since, message):
    number = pull["number"]
    author = pull["user"]["id"]
    for path, timestamp in (
        (f"issues/{number}/comments", "created_at"),
        (f"pulls/{number}/comments", "created_at"),
        (f"pulls/{number}/reviews", "submitted_at"),
    ):
        for comment in _list_pages(token, f"{base}/{path}"):
            if (comment.get(timestamp) or "") < since:
                continue
            if (comment.get("user") or {}).get("id") == author:
                return True
            if (comment.get("body") or "").strip() == message:
                return True
    return False


def update_prs(token, repo, message):
    base = f"/repos/{repo}"
    for pull in _list_pages(token, f"{base}/pulls", state="open"):
        failed_at = _failure_time(token, base, pull)
        if not failed_at or _has_activity(token, base, pull, failed_at, message):
            continue

        # A new commit or closure may have arrived during the scan.
        number = pull["number"]
        current = _request(token, f"{base}/pulls/{number}")
        if current["state"] != "open" or current["head"]["sha"] != pull["head"]["sha"]:
            continue
        _request(token, f"{base}/issues/{number}/comments", "POST", {"body": message})
        yield number


def request_rebase(token, repo, message):
    base = f"/repos/{repo}"
    for pull in _list_pages(token, f"{base}/pulls", state="open"):
        target = pull["base"]
        branch = target["ref"]
        if pull.get("draft") or branch not in ("main", "master"):
            continue
        if branch != target["repo"]["default_branch"]:
            continue

        head = pull["head"]["sha"]
        comparison = _request(token, f"{base}/compare/{target['sha']}...{head}?per_page=1")
        if not comparison["behind_by"]:
            continue

        number = pull["number"]
        comments = f"{base}/issues/{number}/comments"
        marker = f"<!-- github-bot:request-rebase:{head} -->"
        if any(marker in (item.get("body") or "") for item in _list_pages(token, comments)):
            continue
        body = message.replace("<main>", branch) + "\n\n" + marker

        # Recheck both commits in case the PR changed during the scan.
        current = _request(token, f"{base}/pulls/{number}")
        if current["state"] != "open" or current.get("draft") or current["head"]["sha"] != head:
            continue
        if current["base"]["ref"] != branch or current["base"]["sha"] != target["sha"]:
            continue
        _request(token, comments, "POST", {"body": body})
        yield number


def _passing_builds(token, base, sha):
    commit = f"{base}/commits/{sha}"
    runs = _list_pages(token, f"{commit}/check-runs", key="check_runs", filter="latest")
    passed = False
    for run in runs:
        if run["status"] != "completed" or run["conclusion"] not in ("success", "neutral", "skipped"):
            return False
        passed |= run["conclusion"] == "success"
    # GitHub reports pending even when there are no legacy commit statuses.
    status = _request(token, f"{commit}/status")
    return status["state"] == "success" if status["total_count"] else passed


def _merge_ready(token, base, pull):
    if pull["state"] != "open" or pull.get("draft"):
        return False
    if pull.get("mergeable") is None or pull.get("mergeable_state") in (None, "unknown"):
        return None
    return (pull["mergeable"] and pull["mergeable_state"] == "clean"
            and _passing_builds(token, base, pull["head"]["sha"]))


def ready_prs(token, name):
    base = f"/repos/{name}"
    unknown = []
    for item in _list_pages(token, f"{base}/pulls", state="open"):
        if item.get("draft"):
            continue
        path = f"{base}/pulls/{item['number']}"
        pull = _request(token, path)
        ready = _merge_ready(token, base, pull)
        if ready is None:
            # GitHub may still be computing mergeability on the first request.
            pull = _request(token, path)
            ready = _merge_ready(token, base, pull)
        if ready is None:
            unknown.append(str(item["number"]))
        elif ready:
            yield pull
    if unknown:
        raise GitHubAPIError("Mergeability unknown for PRs " + ", ".join(unknown))
