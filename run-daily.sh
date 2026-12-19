#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
git pull --ff-only origin main

python=python3
if [[ -x .venv/bin/python ]]; then
    python=.venv/bin/python
fi
"$python" -m pip install -r requirements.txt

exec "$python" github-bot.py --run-daily
