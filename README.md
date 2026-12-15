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

The command reports the highest access level returned by GitHub: `admin`,
`write` (push or maintain), or `read` (pull or triage). If GitHub omits the
permission details, the access level is shown as `unknown`.

Use the built-in help for the available command options:

```sh
python3 github-bot.py --help
python3 github-bot.py -h
```

Deactivate the virtual environment when finished with `deactivate`.
