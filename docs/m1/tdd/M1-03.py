"""M1-03. Exercise append-only operations and atomic recovery points."""

import sqlite3
import subprocess
import sys
import unittest

from support import RepoCase


class Storage(RepoCase):
    def setUp(self):
        super().setUp()
        self.put("spec", "one")
        self.head = self.commit()
        from loreactor.journal import Journal
        self.journal = Journal(self.repo)
        self.row = self.journal.operation("r1", "rule", {"value": "first"}, baseline="start")

    def test_T01_retry_is_idempotent_and_conflicts_do_not_overwrite(self):
        from loreactor.errors import LoreactorError
        self.journal.append([self.row], checkpoint=(self.head, "v1", 1))
        self.journal.append([dict(reversed(self.row.items()))], checkpoint=(self.head, "v1", 1))
        self.assertEqual(self.journal.pending(), [self.row])
        with self.assertRaisesRegex(LoreactorError, "OP_ID_CONFLICT"):
            self.journal.append([dict(self.row, op_id="extra"), dict(self.row, baseline="other")],
                                checkpoint=(self.head, "v1", 2))
        self.assertEqual(self.journal.all(), [self.row])
        self.assertEqual(self.journal.progress(self.head, "v1"), 1)
        self.assertEqual(self.cli("journal", "--pending")["operations"], [self.row])

    def test_T02_interruption_rolls_back_operation_index_and_progress(self):
        from loreactor.journal import Journal
        self.journal.append([self.row], checkpoint=(self.head, "v1", 1))
        second = self.journal.operation("r2", "rule", {"value": 2}, refs=["r1"])
        with self.journal.transaction() as db:
            db.execute("""CREATE TRIGGER interrupt BEFORE UPDATE ON checkpoints
                         BEGIN SELECT RAISE(ABORT, 'interruption'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "interruption"):
            self.journal.append([second], checkpoint=(self.head, "v1", 2))
        reopened = Journal(self.repo)
        self.assertEqual(reopened.all(), [self.row])
        self.assertEqual(reopened.referrers("r1"), [])
        self.assertEqual(reopened.progress(self.head, "v1"), 1)
        with reopened.transaction() as db:
            db.execute("DROP TRIGGER interrupt")
        reopened.append([second], checkpoint=(self.head, "v1", 2))
        self.assertEqual(reopened.referrers("r1"), ["r2"])
        self.assertEqual(reopened.progress(self.head, "v1"), 2)
        self.assertEqual(reopened.pending(), [self.row, second])

    def test_T03_input_rule_and_linked_worktree_are_independent(self):
        from loreactor.journal import Journal
        other = self.base / "other"
        self.git("worktree", "add", "-q", "-b", self.branch_name("other"), str(other))
        self.journal.append([self.row], checkpoint=(self.head, "v1", 1))
        self.put("spec", "two")
        later = self.commit()
        self.assertEqual(self.journal.progress(later, "v1"), 0)
        self.assertEqual(self.journal.progress(self.head, "v2"), 0)
        self.assertEqual(Journal(other).progress(self.head, "v1"), 0)
        alt = Journal(other)
        op = alt.operation("r1", "rule", {"value": "different"})
        alt.append([op], checkpoint=(self.head, "v1", 7))
        self.assertEqual(Journal(other).pending(), [op])
        self.assertEqual(Journal(other).progress(self.head, "v1"), 7)
        self.assertEqual(Journal(self.repo).pending(), [self.row])
        self.assertEqual(Journal(self.repo).progress(self.head, "v1"), 1)
        self.assertIn(".loreactor/local", str(alt.path))
        self.assertNotEqual(alt.path.resolve(), self.journal.path.resolve())

    def test_T02_A01_abrupt_exit_in_each_worktree(self):
        from loreactor.journal import Journal
        other = self.base / "linked"
        self.git("worktree", "add", "-q", "--detach", str(other))
        for index, repo in enumerate((self.repo, other)):
            book = Journal(repo)
            first = book.operation("first", "note", {"tree": index})
            book.append([first], checkpoint=(self.head, "rule", 1))
            crash = subprocess.run([sys.executable, "-B", "-c", """
import os
from loreactor.journal import Journal, insert
book = Journal()
with book.transaction() as db:
    insert(db, book.operation("next", "note", {}, refs=["first"]))
    os._exit(23)
"""], cwd=repo, env=self.env, timeout=10)
            self.assertEqual(crash.returncode, 23)
            reopened = Journal(repo)
            self.assertEqual(reopened.pending(), [first])
            self.assertEqual(reopened.referrers("first"), [])
            self.assertEqual(reopened.progress(self.head, "rule"), 1)
            row = reopened.operation("next", "note", {}, refs=["first"])
            for _ in range(2):
                reopened.append([row], checkpoint=(self.head, "rule", 2))
            self.assertEqual(Journal(repo).pending(), [first, row])
            self.assertEqual(Journal(repo).progress(self.head, "rule"), 2)
            self.assertEqual(self.git("status", "--porcelain", repo=repo), "")
        for index, repo in enumerate((self.repo, other)):
            self.assertEqual(Journal(repo).all()[0]["content"], {"tree": index})

    def test_T04_business_baselines_are_distinct_from_git(self):
        source = {"path": "spec", "version": self.git("rev-parse", "HEAD:spec")}
        data = dict(op_id="r2", kind="rule", content={"value": 2}, refs=["r1"],
                    baseline="r1", sources=[source], change_id="batch")
        self.journal.append([self.row])
        self.cli("append", data=data)
        first, second = self.journal.all()
        self.assertEqual(first["head"], second["head"])
        self.assertEqual((second["head"], second["branch"]), (self.head, self.branch))
        self.assertEqual([first["baseline"], second["baseline"]], ["start", "r1"])
        self.assertEqual(second["sources"], [source])
        self.assertEqual(second["change_id"], "batch")
        self.git("switch", "--detach", "-q", self.head)
        self.assertIsNone(self.journal.operation("r3", "rule", {})["branch"])
        self.cli("append", data=dict(data, head="forged"), error="INVALID_OPERATION")

    def test_T03_refuse_redirected_local_directory(self):
        from loreactor.errors import LoreactorError
        from loreactor.journal import Journal
        other = self.base / "other"
        self.git("worktree", "add", "-q", "--detach", str(other))
        (other / ".loreactor").symlink_to(self.repo / ".loreactor", target_is_directory=True)
        with self.assertRaisesRegex(LoreactorError, "UNSAFE_PATH"):
            Journal(other)


if __name__ == "__main__":
    unittest.main(verbosity=2)
