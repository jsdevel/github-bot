## General
- Any data downloaded from Github (comments, code, etc.), should not cause injection
  attacks when consumed i.e. a comment should NEVER be used blindly in a command.
- Progress is good.  Stagnation is bad.  Encourage activity that leads to progress.
- Simplicity is favored over being clever.

## Repository listing
- List only accessible forks with the standalone `--show-forks` command.
- Keep all accessible repositories in `--list-repos`, including forks.

- Both daily emails link to up to three distinct forks from `--show-forks` for
  manual review. Rotate through the list daily. Never delete forks automatically.

## Leaving Comments
- They should be short, concise, and to the point.
- They should invite action by the reader.
- We don't repeat ourselves. Skip the closure message if it matches the latest
  conversation comment.
- Before closing a PR or issue, confirm it is still open and its updated_at
  timestamp has not changed since the scan.

## Pull Requests
- Workflows should be approved for run early and often.
- Work that is ready to merge is prioritized above all other activity.
- Close only PRs that are not ready to merge and have been inactive for more
  than 30 days according to GitHub's updated_at timestamp. Leave PRs open
  when mergeability is unknown.
- Scan for merge-ready PRs first during daily maintenance, then approve builds.
  Check inactive PRs before posting reminders. Handle issues last and include
  the opening scan and completed actions in the daily email.

## Issues
- Not as favored as Pull Requests.
- Should accompany action from the community to submit a PR.
- Close after more than 30 days of inactivity, determined by GitHub's updated_at timestamp.

## Scheduling
- Schedule daily maintenance under an unprivileged github-bot account.
- Load the invoking user's Bash environment from ~/ before running Git or Python.
- Create or reuse .venv and install requirements.txt there before daily maintenance. Never install into system Python.
- For both daily commands, report SMTP authentication failures with the status code and retry guidance, omit server response text and CLI usage, and exit 1.
