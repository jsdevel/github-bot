from pathlib import Path
import subprocess
import tempfile
import unittest


class CronTests(unittest.TestCase):
    def test_root_cron_environment(self):
        script = (Path(__file__).resolve().parents[1] / "run-daily.sh").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            repo = home / "checkout"
            repo.mkdir()
            # Simulate root without reading real credentials or running live commands.
            runner = repo / "run-daily.sh"
            runner.write_text(script.replace("EUID == 0", "1").replace("HOME=/root", 'HOME="$PWD"'))
            (home / ".bashrc").write_text('export FROM_RC="loaded"\n')
            (home / ".profile").write_text('export FROM_LOGIN="fallback"\n')
            log = '#!/bin/bash\necho "$FROM_RC $FROM_LOGIN $PWD ${0##*/} $*"\n'
            (home / "git").write_text(log)
            (home / "git").chmod(0o700)
            (home / "python3").write_text(log + """
[[ "$*" == "-m venv .venv" ]] || exit 1
mkdir -p .venv/bin
cp "$HOME/git" .venv/bin/python
cp "$HOME/git" .venv/bin/pip
""")
            (home / "python3").chmod(0o700)
            for expected in ("fallback", "preferred"):
                if expected == "preferred":
                    (home / ".bash_profile").write_text('export FROM_LOGIN="preferred"\n')
                result = subprocess.run(
                    ["/bin/bash", str(runner)], cwd=home, check=True, capture_output=True,
                    text=True, env={"PATH": f"{home}:/usr/bin:/bin"},
                )
                commands = ["git pull --ff-only origin main"]
                if expected == "fallback":
                    commands.append("python3 -m venv .venv")
                commands.extend(["python -m pip install -r requirements.txt",
                                 "python github-bot.py --run-daily"])
                self.assertEqual(result.stdout.splitlines(), [
                    f"loaded {expected} {repo} {args}" for args in commands
                ])
