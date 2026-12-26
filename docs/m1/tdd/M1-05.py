"""M1-05. Recover a closed set of immutable records, independent of file order."""

import unittest

from support import RepoCase
from loreactor.batches import export, plan_batch
from loreactor.codec import canonical
from loreactor.errors import LoreactorError
from loreactor.journal import Journal


def bundle(rows, batch="1", limit=1):
    plan, parts = plan_batch(rows, batch*32, limit, 1024*1024)
    files = {p["file"]: raw for p, raw in zip(plan["parts"], parts)}
    files[plan["manifest"]] = canonical(plan) + b"\n"
    return files


class Recovery(RepoCase):
    def setUp(self):
        super().setUp()
        self.put("note", "start")
        self.head = self.commit()
        from loreactor import restore
        self.api = restore
        self.book = Journal(self.repo)
        self.rows = [self.book.operation(key, "rule", {"together": ["a", "b"]},
                                         change_id="pair", refs=refs)
                     for key, refs in (("a", ["b"]), ("b", []))]
        self.valid = bundle(self.rows[:1]) | bundle(self.rows[1:], "2")

    def test_T01_order_and_duplicate_independence(self):
        expected = {r["op_id"]: r for r in self.rows}
        duplicated = self.valid | bundle(self.rows[:1], "3")
        backwards = dict(reversed(list(duplicated.items())))
        self.assertEqual(self.api.inspect(backwards), expected)
        self.assertEqual(self.api.inspect(duplicated), expected)
        self.assertEqual(self.api.restore_files(self.book, backwards), 2)
        self.assertEqual(self.api.restore_files(self.book, self.valid), 0)
        self.assertEqual(self.book.all(), self.rows)
        self.assertEqual(self.book.pending(), [])
        self.assertEqual(self.book.referrers("b"), ["a"])

    def test_T02_corruption_is_located_before_writing(self):
        a, b = self.rows
        full = bundle([a, b])
        filename = next(f for f in full if f.endswith("-0001.jsonl"))
        missing = full.copy()
        del missing[filename]
        manifest = next(f for f in full if f.endswith(".json"))
        malformed = {**full, filename: b"no json\n"}
        clash = self.valid | bundle([dict(b, baseline="different")], "4")
        for files, code, field, value in (
            (missing, "MISSING_PART", "file", filename),
            (malformed, "INVALID_LINE", "line", 1),
            (clash, "OP_ID_CONFLICT", "op_id", "b"),
            (bundle([dict(a, content={})]), "MISSING_REFERENCE", "target", "b"),
            (bundle([b]), "INCOMPLETE_GROUP", "target", "a"),
            ({filename: full[filename]}, "MISSING_MANIFEST", "file", filename),
            ({**full, manifest: b"[]"}, "INVALID_MANIFEST", "file", manifest),
            ({**full, filename: full[filename]+b" "}, "INVALID_LINE", "file", filename),
            ({**full, filename: full[filename].replace(b'"rule"', b'"note"')},
             "PART_MISMATCH", "file", filename),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(LoreactorError, code) as caught:
                self.api.restore_files(self.book, files)
            self.assertEqual(caught.exception.details[field], value)
            self.assertEqual(self.book.all(), [])

    def test_T03_local_pending_data_and_progress_survive_a_conflict(self):
        local = dict(self.rows[1], content={"local": True})
        self.book.append([local], checkpoint=(self.head, "r", 1))
        with self.assertRaisesRegex(LoreactorError, "OP_ID_CONFLICT"):
            self.api.restore_files(self.book, self.valid)
        self.assertEqual(self.book.all(), [local])
        self.assertEqual(self.book.pending(), [local])
        self.assertEqual(self.book.referrers("b"), [])
        self.assertEqual(self.book.progress(self.head, "r"), 1)
        good = self.book.operation("ok", "note", {"later": True})
        self.assertEqual(self.api.restore_files(self.book, bundle([good])), 1)
        self.assertEqual(self.book.pending(), [local])

    def test_T03_confirm_only_batches_read_back_from_head(self):
        self.book.append(self.rows)
        batch = export(self.book, max_lines=1)
        pending = self.book.operation("local", "note", {"later": True})
        self.book.append([pending])
        self.git("add", "--", ".loreactor/records")
        self.cli("restore", "--ref", "HEAD", error="NO_RECORDS")
        self.assertEqual(self.book.uncommitted(), self.rows)
        self.git("commit", "-qm", "test-commit records")
        (self.repo / batch["parts"][0]["file"]).write_bytes(b"dirty\n")
        self.cli("restore", "--ref", "HEAD")
        self.assertEqual(self.book.uncommitted(), [])
        self.assertEqual(self.book.pending(), [pending])

    def test_T04_read_only_without_a_local_database(self):
        fresh = self.base / "fresh"
        self.git("worktree", "add", "-q", "--detach", str(fresh))
        for path, data in self.valid.items():
            file = fresh / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        self.git("add", "--", ".loreactor/records", repo=fresh)
        self.git("commit", "-qm", "test-save records", repo=fresh)
        result = self.cli("inspect", "--ref", "HEAD", repo=fresh)
        self.assertEqual(result["operations"], {r["op_id"]: r for r in self.rows})
        self.assertFalse((fresh / ".loreactor/local").exists())
        self.assertEqual(self.git("status", "--porcelain", repo=fresh), "")

    def test_T01_A01_merge_two_batches_into_a_new_worktree(self):
        branches = []
        for name, row in zip(("left", "right"), self.rows):
            branch = self.branch_name(name)
            folder = self.base / name
            self.git("worktree", "add", "-q", "-b", branch, str(folder), self.head)
            book = Journal(folder)
            book.append([row])
            export(book)
            self.git("add", "--", ".loreactor/records", repo=folder)
            self.git("commit", "-qm", "test-record partial group", repo=folder)
            branches.append(branch)
        for branch in branches:
            self.git("merge", "--no-ff", "-qm", "test-combine batches", branch)
        fresh = self.base / "restore"
        self.git("worktree", "add", "-q", "--detach", str(fresh))
        for expected in (2, 0):
            result = self.cli("restore", "--ref", "HEAD", repo=fresh)
            self.assertEqual(result["imported"], expected)
        restored = Journal(fresh)
        self.assertEqual({r["op_id"]: canonical(r) for r in restored.all()},
                         {r["op_id"]: canonical(r) for r in self.rows})
        self.assertEqual(restored.pending(), [])
        self.assertEqual(restored.uncommitted(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
