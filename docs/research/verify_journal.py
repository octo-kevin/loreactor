"""Offline storage experiment. Run with python3 -B docs/research/verify_journal.py."""

import csv
import io
import json
import sqlite3
import subprocess
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .verify_model import git
else:
    from verify_model import git


RECORDS = ".loreactor/records"


def event(op_id, rule, value, base=None):
    return {
        "op_id": op_id, "change": "C04", "target": rule, "base": base,
        "value": value, "refs": ["R04", "R07"],
    }


def encode(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def import_rows(db, rows):
    """Replaying the same operation is harmless. Reusing its ID is not."""
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS ops (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        for row in rows:
            key, body = row["op_id"], encode(row)
            old = db.execute("SELECT body FROM ops WHERE id=?", (key,)).fetchone()
            if old is None:
                db.execute("INSERT INTO ops VALUES (?, ?)", (key, body))
            elif old[0] != body:
                raise ValueError(f"conflicting operation ID: {key}")


def contents(db):
    return dict(db.execute("SELECT id, body FROM ops"))


def batches(rows, max_rows=1000, max_bytes=1024 * 1024):
    data = bytearray()
    count = 0
    for row in rows:
        line = (encode(row) + "\n").encode()
        if len(line) > max_bytes:
            raise ValueError("oversized operation")
        if count == max_rows or len(data) + len(line) > max_bytes:
            yield bytes(data)
            data.clear()
            count = 0
        data.extend(line)
        count += 1
    if data:
        yield bytes(data)


def export(tree, layout, batch_id, rows):
    folder = tree / RECORDS
    folder.mkdir(parents=True, exist_ok=True)
    if layout == "shared":
        with (folder / "all.jsonl").open("ab") as stream:
            stream.writelines(batches(rows))
    elif layout == "single":
        for row in rows:
            (folder / (row["op_id"] + ".json")).write_text(encode(row) + "\n", encoding="utf-8")
    elif layout == "batch":
        for part, data in enumerate(batches(rows)):
            path = folder / f"{batch_id}-{part:04}.jsonl"
            if not path.exists():
                path.write_bytes(data)
            elif path.read_bytes() != data:
                raise ValueError("cannot rewrite a sealed batch")
    else:
        raise ValueError(layout)


def index_rows(tree):
    # Read the proposed commit, including unchanged files, without reading working copies.
    for name in git(tree, "ls-files", "--", RECORDS).splitlines():
        for line in git(tree, "show", ":" + name).split("\n"):
            yield json.loads(line)


def matches_index(tree, db):
    with closing(sqlite3.connect(":memory:")) as rebuilt:
        import_rows(rebuilt, index_rows(tree))
        return contents(db) == contents(rebuilt)


def record(tree, layout, batch_id, pending):
    with closing(sqlite3.connect(tree / "local.db")) as db:
        existing = list(index_rows(tree))
        exported = {row["op_id"] for row in existing}
        import_rows(db, existing)
        import_rows(db, pending)
        rows = [json.loads(body) for key, body in contents(db).items() if key not in exported]
        export(tree, layout, batch_id, rows)
        git(tree, "add", "--", RECORDS)
        if not matches_index(tree, db):
            raise ValueError("incomplete export")
        git(tree, "commit", "-qm", f"docs-save batch {batch_id}")


class JournalExperiment(unittest.TestCase):
    def test_parallel_exports(self):
        for layout in ("shared", "single", "batch"):
            for order in ("ab", "ba"):
                for overlap in (False, True):
                    with self.subTest(layout=layout, order=order, overlap=overlap):
                        self.compare_branches(layout, order, overlap)

    def compare_branches(self, layout, order, overlap):
        seed = [event("s", "R04.split", "review")]
        a = [event("a1", "R04.split", "human", "s"), event("a2", "R07.preview", True)]
        b = [event("b1", "R04.merge", "manual"), event("b2", "R04.retire", "soft")]
        if overlap:
            b[0] = event("b1", "R04.split", "auto", "s")
        expected = {row["op_id"]: encode(row) for row in seed + a + b}
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "parent"
            repo.mkdir()
            branch = f"codex/{date.today():%Y%m%d}-test-journal"
            git(repo, "init", "-q", "-b", branch)
            record(repo, layout, "seed", seed)
            for name, pending in [("a", a), ("b", b)]:
                child = Path(tmp) / name
                git(repo, "worktree", "add", "-q", "-b", f"{branch}-{name}", str(child), "HEAD")
                record(child, layout, name, pending)
            git(repo, "merge", "-q", "--ff-only", f"{branch}-{order[0]}")
            if layout == "shared":
                with self.assertRaises(subprocess.CalledProcessError):
                    git(repo, "merge", "--no-edit", f"{branch}-{order[1]}")
                self.assertEqual(
                    git(repo, "diff", "--name-only", "--diff-filter=U"),
                    f"{RECORDS}/all.jsonl",
                )
                return
            git(repo, "merge", "-q", "--no-edit", f"{branch}-{order[1]}")
            self.assertEqual(git(repo, "diff", "--cached", "--name-only", "HEAD"), "")
            self.assertEqual(git(repo, "ls-files", "--", "local.db"), "")
            files = git(repo, "ls-files", "--", RECORDS).splitlines()
            self.assertEqual(len(files), 5 if layout == "single" else 3)
            rows = list(index_rows(repo))
            with closing(sqlite3.connect(repo / "local.db")) as parent:
                import_rows(parent, rows)
                import_rows(parent, reversed(rows))
                self.assertEqual(contents(parent), expected)
                self.assertTrue(matches_index(repo, parent))
            rivals = {r["value"] for r in rows if r["target"] == "R04.split" and r["base"] == "s"}
            self.assertEqual(rivals, {"auto", "human"} if overlap else {"human"})

    def test_partial_staging_and_retries(self):
        with TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as db:
            tree = Path(tmp)
            git(tree, "init", "-q", "-b", f"codex/{date.today():%Y%m%d}-test-index")
            one, two = event("one", "R04.split", "human"), event("two", "R07.preview", True)
            import_rows(db, [one, two])
            export(tree, "batch", "A", [one])
            git(tree, "add", "--", RECORDS)
            export(tree, "batch", "B", [two])
            self.assertFalse(matches_index(tree, db))
            export(tree, "batch", "B", [two])
            git(tree, "add", "--", RECORDS)
            self.assertTrue(matches_index(tree, db))
            # One unselected operation in the index must also be detected.
            with closing(sqlite3.connect(":memory:")) as partial:
                import_rows(partial, [one])
                self.assertFalse(matches_index(tree, partial))
            bad = dict(two, value=False)
            with self.assertRaises(ValueError):
                export(tree, "batch", "B", [bad])
            with self.assertRaises(ValueError):
                import_rows(db, [bad])
            # Same ID and row count, different staged value.
            (tree / RECORDS / "B-0000.jsonl").write_bytes(next(batches([bad])))
            git(tree, "add", "--", RECORDS)
            self.assertFalse(matches_index(tree, db))

    def test_formats_and_limits(self):
        row = event("test", "R04.split", '人类确认, "保留"\n第二行')
        self.assertEqual(json.loads(encode(row)), row)
        csv_file = io.StringIO(newline="")
        writer = csv.DictWriter(csv_file, fieldnames=row.keys())
        writer.writeheader()
        writer.writerow(dict(row, refs=encode(row["refs"]), base=encode(row["base"])))
        csv_file.seek(0)
        parsed = next(csv.DictReader(csv_file))
        for key in ("refs", "base"):
            parsed[key] = json.loads(parsed[key])
        self.assertEqual(parsed, row)
        rows = [event(str(i), "R04.split", row["value"]) for i in range(10_000)]
        parts = list(batches(rows))
        self.assertEqual([p.count(b"\n") for p in parts], [1000] * 10)
        self.assertEqual([json.loads(line) for p in parts for line in p.splitlines()], rows)
        self.assertEqual(len(list(batches(rows[:2], max_bytes=150))), 2)
        with self.assertRaises(ValueError):
            list(batches([row], max_bytes=8))
        print(f"\n{len(rows)} rows, {sum(map(len, parts))} bytes, "
              f"{len(parts)} parts, largest {max(map(len, parts))} bytes")


if __name__ == "__main__":
    unittest.main(verbosity=2)
