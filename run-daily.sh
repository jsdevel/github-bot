#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
git pull --ff-only origin main

python=python3
if [[ -x .venv/bin/python ]]; then
    python=.venv/bin/python
fi
"$python" -m pip install -r requirements.txt

# Close stale items before approving builds or contacting PR authors.
# Keep going after individual failures so the report includes them.
status=0
for command in --close-prs --close-issues --run-pr-builds --update-prs --request-rebase --daily; do
    "$python" github-bot.py "$command" || status=1
done
exit "$status"
