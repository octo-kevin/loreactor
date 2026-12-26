"""M1-04. Seal only the selected operations, without changing the Git index."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from support import RepoCase


class Batches(RepoCase):
    def setUp(self):
        super().setUp()
        self.put("note", "before")
        self.commit()
        from loreactor.journal import Journal
        from loreactor.batches import export
        self.book = Journal(self.repo)
        self.export = export
        self.one = self.book.operation("op0", "note", {"text": '中文 "line"\nnext'})

    def rows(self, count):
        return [dict(self.one, op_id=f"op{i:05}") for i in range(count)]

    def verify(self, batch, original, max_lines=1000, max_bytes=1024*1024):
        self.assertEqual(batch["total"], len(batch["parts"]))
        manifest = self.repo / batch["manifest"]
        self.assertEqual(json.loads(manifest.read_bytes()), batch)
        self.assertEqual(manifest.parent.name, batch["batch"][:2])
        seen = []
        for i, part in enumerate(batch["parts"]):
            self.assertEqual(i, part["index"])
            content = (self.repo / part["file"]).read_bytes()
            self.assertEqual(len(content), part["bytes"])
            self.assertLessEqual(len(content), max_bytes)
            self.assertTrue(content.endswith(b"\n"))
            self.assertIn("中文".encode(), content)
            records = [json.loads(line) for line in content.splitlines()]
            self.assertLessEqual(len(records), max_lines)
            self.assertEqual([r["op_id"] for r in records], part["ops"])
            seen.extend(records)
        self.assertEqual(seen, original)

    def test_T01_limits_include_newline_and_real_bytes(self):
        from loreactor.batches import encode_line
        rows = self.rows(6)
        self.book.append(rows)
        size = len(encode_line(rows[0]))
        by_line = self.export(self.book, [r["op_id"] for r in rows[:3]], max_lines=2)
        self.verify(by_line, rows[:3], max_lines=2)
        self.assertEqual([len(p["ops"]) for p in by_line["parts"]], [2, 1])
        by_bytes = self.export(self.book, max_bytes=size * 2 - 1)
        self.verify(by_bytes, rows[3:], max_bytes=size * 2 - 1)
        self.assertEqual(by_bytes["total"], 3)
        self.assertEqual(self.book.pending(), [])
        self.assertEqual(self.book.uncommitted(), rows)

    def test_T02_interrupt_retry_and_never_overwrite_a_sealed_part(self):
        from loreactor import batches
        from loreactor.errors import LoreactorError
        from loreactor.journal import Journal
        rows = self.rows(3)
        self.book.append(rows)
        publish = batches.publish

        def interrupted(path, raw):
            if path.name.endswith("-0001.jsonl"):
                raise OSError("interrupted")
            return publish(path, raw)

        with patch.object(batches, "publish", interrupted):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.export(self.book, max_lines=1)
        reopened = Journal(self.repo)
        self.assertEqual(reopened.pending(), rows)
        plan = reopened.export_plan()
        self.assertEqual(len(list(self.repo.rglob("*.jsonl"))), 1)
        self.assertFalse((self.repo / plan["manifest"]).exists())
        part = self.repo / plan["parts"][0]["file"]
        inode = part.stat().st_ino
        with self.assertRaisesRegex(LoreactorError, "BATCH_MISMATCH"):
            self.export(reopened, [rows[1]["op_id"]], batch_id=plan["batch"])
        batch = self.export(reopened)
        self.assertEqual(plan, batch)
        self.assertEqual(part.stat().st_ino, inode)
        self.assertEqual(self.export(reopened, batch_id=plan["batch"]), plan)
        self.verify(batch, rows, max_lines=1)
        part.write_bytes(b"other\n")
        with self.assertRaisesRegex(LoreactorError, "BATCH_MISMATCH"):
            self.export(reopened, batch_id=plan["batch"])
        self.assertEqual(part.read_bytes(), b"other\n")

    def test_T03_two_worktrees_and_unrelated_staged_changes(self):
        from loreactor.journal import Journal
        other = self.base / "linked"
        self.git("worktree", "add", "-q", "--detach", str(other))
        self.put("note", "staged")
        self.git("add", "--", "note")
        index = self.git("ls-files", "--stage")
        self.book.append(self.rows(2))
        second = Journal(other)
        second.append([second.operation("new", "note", {})])
        with ThreadPoolExecutor(2) as workers:
            first = workers.submit(self.export, self.book, ["op00000"])
            another = workers.submit(self.export, second)
        left, right = first.result(), another.result()
        self.assertNotEqual(left["batch"], right["batch"])
        self.assertFalse((other / left["manifest"]).exists())
        self.assertFalse((self.repo / right["manifest"]).exists())
        self.assertEqual(self.book.pending(), self.rows(2)[1:])
        self.assertEqual(self.git("ls-files", "--stage"), index)
        self.assertEqual(self.cli("journal", "--uncommitted")["operations"], self.rows(1))

    def test_T04_oversize_and_empty_selection(self):
        self.book.append([self.one])
        self.assertIsNone(self.export(self.book, []))
        rejected = self.cli("export", "--max-bytes", "8", error="OP_TOO_LARGE")
        self.assertEqual(rejected["op_id"], self.one["op_id"])
        self.assertEqual(self.book.pending(), [self.one])
        self.assertFalse((self.repo / ".loreactor/records").exists())
        self.verify(self.cli("export", "--op-id", "op0"), [self.one])
        self.assertIsNone(self.export(self.book))

    def test_T01_A01_ten_thousand_then_byte_limit(self):
        rows = self.rows(10000)
        self.book.append(rows)
        batch = self.export(self.book)
        self.verify(batch, rows)
        self.assertEqual(batch["total"], 10)
        large = [dict(self.one, op_id=f"large{i}", content={"text": "中文"*100000}) for i in range(2)]
        self.book.append(large)
        split = self.export(self.book)
        self.verify(split, large)
        self.assertEqual(split["total"], 2)
        print("A01", len(rows), batch["total"], max(p["bytes"] for p in batch["parts"]),
              [p["bytes"] for p in split["parts"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
