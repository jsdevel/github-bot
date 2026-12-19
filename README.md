# github-bot
Automation for my Github repos

## Running the Python bot

The command-line entry point requires Python 3 and works in a POSIX-compatible
shell on Linux and other Unix-like systems.

### Linux setup

On Debian or Ubuntu, install Python 3, pip, and virtual environment support:

```sh
sudo apt update
sudo apt install python3 python3-pip python3-venv
```

Other Linux distributions can install the equivalent Python 3, pip, and venv
packages using their system package manager. On macOS or BSD, install Python 3
using the platform's package manager if it is not already available.

From the repository directory, create and activate a virtual environment, then
install the project's dependencies:

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Set a GitHub token in `GH_TOKEN` or `GITHUB_TOKEN` (if both are set, `GH_TOKEN`
takes precedence), then list repositories and your access level:

```sh
export GH_TOKEN="github_pat_your_token"
python3 github-bot.py --list-repos
```

The token is sent to GitHub's REST API over HTTPS and is not saved by the
script. Prefer a **fine-grained personal access token** limited to the account
that owns the repositories and to the repositories you want to list. For this
read-only command, grant only the repository **Metadata: Read-only** permission.
The token must include every repository you expect to see; an organization may
also require approval or single sign-on authorization.

Alternatively, a classic personal access token needs the `repo` scope to list
private repositories (or `public_repo` for public repositories only). The
classic `repo` scope is broader than this command needs, so prefer a fine-grained
token when possible. Do not grant write or Actions permissions for the current
repository-listing functionality.

Use `python3 github-bot.py --show-forks` to list only forks and their access levels.
`--list-repos` lists all accessible repositories, including forks.

The command reports the highest access level returned by GitHub: `admin`,
`write` (push or maintain), or `read` (pull or triage). If GitHub omits the
permission details, the access level is shown as `unknown`.

Use the built-in help for the available command options:

```sh
python3 github-bot.py --help
python3 github-bot.py -h
```

Deactivate the virtual environment when finished with `deactivate`.

## Close old pull requests

With a token that has **Pull requests: Read and write** for each target repository,
run one of these commands. Each makes live changes immediately.

```sh
python3 github-bot.py --close-prs                     # all accessible repositories, including forks
python3 github-bot.py --close-prs --repo OWNER/REPO   # explicit repository
```

The bot closes PRs, including drafts, only when GitHub’s `updated_at` timestamp
is more than 30 days old. It leaves merge-ready PRs and PRs with unknown
mergeability open. Grant read access to checks and commit statuses so the
bot can apply the same readiness criteria as the daily report.
The bot posts the text under `## --close-prs` in [messages.md](messages.md)
before closing each PR. A failed comment leaves that PR open.
If closing fails after the comment succeeds, the comment restarts the 30-day window.

The default includes organization and collaborator repositories. Archived
repositories and those marked read-only are skipped to avoid leaving comments
where the bot cannot close PRs. Progress and totals go to stderr, and each
successful closure goes to stdout. A repository error stops work on that
repository, continues with the next one, and results in exit code 1.

## Approve pending PR builds

**Approval can execute unreviewed contributor code.** Review workflow changes
and runner access before using this command, especially on self-hosted runners.
Grant the fine-grained token **Actions: Read and write** and **Pull requests:
Read-only** for the intended repositories.

```sh
python3 github-bot.py --run-pr-builds --repo OWNER/REPO
python3 github-bot.py --run-pr-builds
```

Without `--repo`, the bot scans all listed repositories except archived and
read-only ones. It [approves GitHub Actions fork workflows](https://docs.github.com/en/rest/actions/workflow-runs#approve-a-workflow-run-for-a-fork-pull-request)
marked `action_required` that match an open PR's current head commit.
It skips unmatched runs, older commits, and deployment approvals. It does
not rerun failed builds or submit PR reviews. Progress goes to stderr and
approved run links go to stdout. A failed approval yields exit code 1 after
the remaining runs and repositories have been processed.

## Remind authors about failing builds

```sh
python3 github-bot.py --update-prs
python3 github-bot.py --update-prs --repo OWNER/REPO
```

This posts the `--update-prs` text from [messages.md](messages.md) across
the same repositories as `--close-prs`. Grant **Actions: Read** and **Pull
requests: Read and write**. The command checks GitHub Actions `pull_request`
runs on each open PR's current commit. It considers the newest run of each
workflow and uses the latest failure or timeout's update time as the cutoff.

A conversation comment, inline comment, or submitted review by the author
at or after that cutoff suppresses the reminder. So does an identical
reminder already posted since that failure. A new failure can trigger a new
reminder. The command only comments. It never starts builds or merges PRs.

## Request a PR update

```sh
python3 github-bot.py --request-rebase
python3 github-bot.py --request-rebase --repo OWNER/REPO
```

Grant **Contents: Read** and **Pull requests: Read and write**. The bot
checks open, non-draft PRs targeting the repository's default branch when
that branch is `main` or `master`. If the PR is missing commits from that
branch, the bot posts the [message](messages.md) with `<main>` replaced by
the branch name. A hidden comment records the PR head commit so repeated
runs skip that commit. After a new push, the next run reminds the author
again if the PR is still behind. The command leaves the PR branch unchanged.

## Close old issues

Grant the token **Issues: Read and write** on the target repositories.

```sh
python3 github-bot.py --close-issues
python3 github-bot.py --close-issues --repo OWNER/REPO
```

By default, the bot scans the same repositories as `--close-prs`. It posts the
`--close-issues` message from [messages.md](messages.md) before closing each
open issue whose `updated_at` timestamp is more than 30 days old. Pull
requests are excluded. A failed comment leaves the issue open.

Before closing a PR or issue, the bot checks that it is still open and its
update timestamp has not changed since the scan. If the latest conversation
comment already matches the closure message, the bot skips posting it again.

## Daily maintenance

`run-daily.sh` updates the checkout, creates `.venv` if needed, and installs
`requirements.txt` into that environment on every run. On Debian and Raspberry
Pi OS, install `python3-venv` once with `sudo apt install python3-venv`.
The script uses the virtual environment’s Python to run
`python3 github-bot.py --run-daily`. This makes live changes across repositories,
including approving workflows that can execute contributor code.

The bot scans for merge-ready PRs first, approves pending builds, and closes
inactive PRs before reminders can restart their inactivity windows. It then
posts build and rebase reminders and closes inactive issues last. The email
uses the opening readiness scan and includes actions through the end of the run.
If a maintenance command fails, the bot continues, attempts delivery, and exits
with a failure status. Use `--daily` alone to send only the report.

### Running from the github-bot crontab

On Debian or Raspberry Pi OS, create a dedicated account without sudo access.
Run these commands as an administrator. You can leave the optional account
details blank.

```sh
sudo adduser --disabled-password --shell /bin/bash github-bot
sudo -iu github-bot
```

In the new shell, `~/` is the bot's home directory. Create a fresh checkout
so the bot owns its files and virtual environment.

```sh
git clone https://github.com/jsdevel/github-bot.git ~/github-bot
touch ~/.bash_profile
chmod 600 ~/.bash_profile
nano ~/.bash_profile
```

Add the required exports to `~/.bash_profile`, replacing the example values.
Include any additional SMTP settings from the daily report section below.

```sh
export GH_TOKEN='your-token'
export GITHUB_BOT_EMAIL='you@example.com'
```

The script sources `~/.bashrc` when readable, then the first readable file
among `~/.bash_profile`, `~/.bash_login`, and `~/.profile`. Keep exports before
any early return for non-interactive shells. For a private checkout, configure
non-interactive Git read access separately. The script pulls and runs code
from `main`, so restrict who can update that branch.

Run `crontab -e` in the bot's shell and add this line for 5 AM daily.

```cron
0 5 * * * ~/github-bot/run-daily.sh
```

Run `exit` to return to your administrator account. If migrating an existing
job, remove its old entry with `sudo crontab -e` to avoid duplicate runs.

## Daily activity reports

Every CLI invocation appends its command, console output, and outcome to
`logs/YYYY-MM-DD.log` beside the script. Dates follow the machine's local
time, including when a command runs across midnight. The bot creates the
directory automatically. Git ignores it. Logs can include private repository
names and error details, so use a trusted mailbox.

With a local SMTP relay on localhost port 25, set the recipient and run:

```sh
export GITHUB_BOT_EMAIL="you@example.com"
python3 github-bot.py --daily
```

For an external SMTP provider, configure these variables before running
`--daily`. Supply the password through your secret manager or environment.

```sh
export GITHUB_BOT_SMTP_HOST="smtp.example.com"
export GITHUB_BOT_SMTP_PORT=587
export GITHUB_BOT_SMTP_USER="bot@example.com"
export GITHUB_BOT_EMAIL_FROM="bot@example.com"
# Set GITHUB_BOT_SMTP_PASSWORD to the provider's SMTP password.
```

Remote delivery uses STARTTLS (default port 587). The sender defaults to
the SMTP username or, without authentication, the recipient.

Each run emails the last 24 hours of local bot actions grouped by repository with linked item numbers,
with a time-filtered log attached when available. Schedule it once a day
with access to the same logs and environment.

Set `GH_TOKEN` or `GITHUB_TOKEN` in the scheduled job to include PR and fork links.
Both daily commands include **Forks to review** with up to three repository
links from `--show-forks`. The selection advances three places through the
alphabetical list each local day and wraps around. Deletion is manual.

For PR links, the token needs read access to pull requests, checks and commit
statuses. The scan follows the bot's repository filters, skipping archived
and read-only repositories. It includes open, non-draft PRs that GitHub
reports as mergeable and clean, with at least one successful check or
commit status on the head commit. Pending or failed checks exclude a PR.
Skipped and neutral checks alone do not qualify. The email flags missing
credentials or incomplete scans and still delivers the activity report.

If SMTP returns 535, check the provider's SMTP credentials in the cron
account's Bash profile, including any required app password. After updating
the exports, open a fresh login shell as that account and run
`cd ~/github-bot && .venv/bin/python github-bot.py --daily` to send a fresh
report. Check the earlier log entries for maintenance failures. Retrying
with `--run-daily` repeats live repository operations.
