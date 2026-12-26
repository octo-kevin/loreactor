"""Obtain an independent, offline copy of the committed Loreactor history."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def environment():
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    base.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid",
                PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    return base


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, env=environment(),
                                   encoding="utf-8").rstrip("\n")


@contextmanager
def isolated(ref, source=ROOT):
    with TemporaryDirectory() as tmp:
        repo = Path(tmp) / "copy"
        commit = git(source, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
        git(tmp, "clone", "-q", "--no-local", "--no-checkout", str(source), str(repo))
        git(repo, "switch", "--detach", "-q", commit)
        yield repo, commit
