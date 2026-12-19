#!/usr/bin/env bash
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1

# Cron starts a non-interactive shell. Load root's exports before strict mode.
if (( EUID == 0 )); then
    export HOME=/root
    if [[ -r "$HOME/.bashrc" ]]; then
        source "$HOME/.bashrc"
    fi
    for profile in "$HOME/.bash_profile" "$HOME/.bash_login" "$HOME/.profile"; do
        if [[ -r "$profile" ]]; then
            source "$profile"
            break
        fi
    done
fi

set -euo pipefail
cd -- "$repo_dir"
git pull --ff-only origin main

python=.venv/bin/python
if [[ ! -x "$python" || ! -x .venv/bin/pip ]]; then
    if ! python3 -m venv .venv; then
        echo "Cannot create .venv. On Debian, install python3-venv and retry." >&2
        exit 1
    fi
fi
"$python" -m pip install -r requirements.txt

exec "$python" github-bot.py --run-daily
