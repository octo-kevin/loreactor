"""Offline fixtures shared by task-local contracts. No test discovery here."""

from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.repo = self.base / "project"
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8",
                        GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                        GIT_AUTHOR_EMAIL="fixture@example.invalid",
                        GIT_COMMITTER_EMAIL="fixture@example.invalid")
        self.branch = self.branch_name("main")
        self.git("init", "-q", "-b", self.branch)

    @staticmethod
    def branch_name(label):
        return f"codex/{date.today():%Y%m%d}-test-{label}"

    def git(self, *args, repo=None):
        return subprocess.check_output(["git", *args], cwd=repo or self.repo,
                                       env=self.env, encoding="utf-8").rstrip("\n")

    def put(self, path, content):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode())

    def commit(self, message="test-save fixture"):
        self.git("add", "--", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def cli(self, *args, data=None, repo=None, error=None):
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "loreactor", *args],
            cwd=repo or self.repo, env=self.env, timeout=30, capture_output=True,
            input=json.dumps(data) if data is not None else "", encoding="utf-8",
        )
        if error:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertFalse(result.stdout)
            self.assertTrue(result.stderr.startswith("{"), result.stderr)
            body = json.loads(result.stderr)
            self.assertEqual(body["code"], error, body)
            return body
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)
