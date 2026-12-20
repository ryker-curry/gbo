"""
Write build_info.json before every commit (Dec 20 2026, Ryker -- Admin
dashboard's deployed-version check). Run by the git pre-commit hook that
scripts/install_hooks.sh installs; also safe to run by hand.

Posit Connect Cloud doesn't tell the app which commit it's running, so the
commit carries its own stamp: "parent" is HEAD at commit time (the commit
being made is the one right after it), and the Admin dashboard asks GitHub
how far shiny-migration is ahead of that parent.
"""

import json
import os
import subprocess
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def main():
    try:
        parent = _git("rev-parse", "HEAD")
    except subprocess.CalledProcessError:
        parent = None   # very first commit
    info = {
        "parent": parent,
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "committed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    path = os.path.join(ROOT, "build_info.json")
    with open(path, "w") as f:
        json.dump(info, f, indent=2)
        f.write("\n")
    _git("add", "build_info.json")


if __name__ == "__main__":
    main()
