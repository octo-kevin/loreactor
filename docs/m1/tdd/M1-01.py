"""M1-01 black-box scan contract. Run explicitly after the preparation check."""

from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[3]


class ScanContract(unittest.TestCase):
    def setUp(self):
        repo = TemporaryDirectory()
        self.addCleanup(repo.cleanup)
        self.repo = Path(repo.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8")
        self.branch = f"codex/{date.today():%Y%m%d}-test-scan"
        self.git("init", "-q", "-b", self.branch)
        (self.repo / "README.md").write_text("recorded\n", encoding="utf-8")
        self.initial = self.commit()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Scan fixture", "-c", "user.email=fixture@example.invalid",
             *args], cwd=self.repo, env=self.env, encoding="utf-8"
        ).strip()

    def commit(self):
        self.git("add", "--", ".")
        self.git("commit", "-qm", "docs-add fixture files")
        return self.git("rev-parse", "HEAD")

    def scan(self, ref):
        return subprocess.run(
            [sys.executable, "-B", "-S", "-m", "loreactor", "scan", "--ref", ref],
            cwd=self.repo, env=self.env, capture_output=True, encoding="utf-8", timeout=15,
        )

    def inventory(self, ref):
        result = self.scan(ref)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["commit"], self.git("rev-parse", ref))
        return data["files"], result.stdout

    def test_T01_committed_files_only(self):
        path = self.repo / "README.md"
        path.write_text("staged", encoding="utf-8")
        self.git("add", "--", "README.md")
        path.unlink()
        (self.repo / "draft.md").write_text("untracked", encoding="utf-8")

        def state():
            return (self.git("rev-parse", "HEAD"), self.git("branch", "--show-current"),
                    self.git("ls-files", "--stage"), self.git("status", "--porcelain"),
                    (self.repo / "draft.md").read_bytes())

        before = state()
        files, _ = self.inventory(self.branch)
        self.assertEqual(state(), before)
        self.assertEqual([row["path"] for row in files], ["README.md"])
        self.assertEqual(files[0]["mode"], "100644")
        self.assertEqual(files[0]["oid"], self.git("rev-parse", "HEAD:README.md"))

    def test_T02_binary_and_special_paths(self):
        special = "资料\t图.bin"
        (self.repo / special).write_bytes(bytes([0, 255, 128]))
        (self.repo / "LICENSE").write_bytes(b"sample")
        (self.repo / "link").symlink_to("README.md")
        files, _ = self.inventory(self.commit())
        self.assertEqual([row["path"] for row in files], sorted([special, "README.md", "LICENSE", "link"]))
        for row in files:
            self.assertEqual(row["mode"], "120000" if row["path"] == "link" else "100644")
            self.assertEqual(row["oid"], self.git("rev-parse", "HEAD:" + row["path"]))

    def test_T02_reader_rejects_mismatches_and_links(self):
        sys.path.insert(0, str(ROOT))
        self.addCleanup(sys.path.pop, 0)
        from loreactor.snapshot import Snapshot, LoreactorError

        path = self.repo / "资料\n备份"
        path.write_bytes(b"\xff\x00")
        (self.repo / "link").symlink_to("README.md")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.initial},sub")
        self.git("add", "--", path.name, "link")
        self.git("commit", "-qm", "test-record special entries")
        pinned = Snapshot.scan("HEAD", self.repo)
        entries = {entry.path: entry for entry in pinned.files}
        path.write_bytes(b"uncommitted")
        self.assertEqual(pinned.read(path.name, entries[path.name].oid), b"\xff\x00")
        self.assertEqual(entries["sub"].mode, "160000")
        for name in ("sub", "link"):
            with self.assertRaisesRegex(LoreactorError, "NOT_REGULAR"):
                pinned.read(name, entries[name].oid)
        with self.assertRaisesRegex(LoreactorError, "ENTRY_MISMATCH"):
            pinned.read(path.name, entries["README.md"].oid)

    def test_T03_pinned_repeatable_scan(self):
        internal = self.repo / ".loreactor" / "records"
        internal.mkdir(parents=True)
        (internal / "fixture.jsonl").write_bytes(b"{}\n")
        pinned = self.commit()
        files, first = self.inventory(pinned)
        (self.repo / "later.md").write_bytes(b"later")
        self.commit()
        _, second = self.inventory(pinned)
        self.assertEqual(first, second)
        self.assertEqual([row["path"] for row in files], ["README.md"])

    def test_T04_unknown_ref(self):
        result = self.scan("does-not-exist")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.lstrip().startswith("{"), result.stderr)
        self.assertEqual(json.loads(result.stderr)["code"], "REF_NOT_FOUND")


if __name__ == "__main__":
    unittest.main(verbosity=2)
