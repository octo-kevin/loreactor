"""R04 context experiments with synthetic operations, SQLite and isolated Git history."""

import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .verify_journal import export, git, import_rows, index_rows
    from .verify_model import SNAPSHOTS, read_sections, snapshot
else:
    from verify_journal import export, git, import_rows, index_rows
    from verify_model import SNAPSHOTS, read_sections, snapshot


# One row per operation on one logical location. Decisions in these fixtures have
# already been checked for authority and applicability in the selected worktree.
VIEWS = """
CREATE VIEW entries AS
SELECT id, body, json_extract(body, '$.kind') AS kind,
       json_extract(body, '$.target') AS target,
       json_extract(body, '$.base') AS base
FROM ops;

CREATE VIEW live AS
SELECT e.* FROM entries e
WHERE e.kind IN ('rule', 'edit', 'task')
  AND NOT EXISTS (
    SELECT 1 FROM entries d, json_each(d.body, '$.ends') ended
    WHERE d.kind = 'decision' AND d.target = e.target AND ended.value = e.id
  );

CREATE VIEW related AS
WITH RECURSIVE reach(id, requirement) AS (
  SELECT e.id, r.value FROM live e, json_each(e.body, '$.requirements') r
  UNION
  SELECT dep.id, reach.requirement FROM reach
  JOIN live e ON e.id = reach.id
  JOIN json_each(e.body, '$.depends_on') link
  JOIN live dep ON dep.id = link.value
  UNION
  SELECT peer.id, reach.requirement FROM reach
  JOIN live e ON e.id = reach.id
  JOIN live peer ON peer.target = e.target
  WHERE e.kind IN ('rule', 'edit') AND peer.kind IN ('rule', 'edit')
)
SELECT * FROM reach;

-- Overlapping edits, a late edit on an old base, or competing accepted versions.
-- Do not infer agreement or disagreement from the text.
CREATE VIEW candidates AS
SELECT a.target, a.id AS first_id, b.id AS second_id
FROM live a JOIN live b ON a.target = b.target AND a.id < b.id
WHERE a.kind IN ('rule','edit') AND b.kind IN ('rule','edit')
  AND NOT (a.kind = 'rule' AND b.kind = 'edit' AND b.base IS a.id)
  AND NOT (b.kind = 'rule' AND a.kind = 'edit' AND a.base IS b.id)
  AND NOT EXISTS (
    SELECT 1 FROM entries d
    WHERE d.kind = 'decision' AND d.target = a.target
      AND json_array_length(d.body, '$.compatible') = 2
      AND a.id IN (SELECT value FROM json_each(d.body, '$.compatible'))
      AND b.id IN (SELECT value FROM json_each(d.body, '$.compatible'))
  );
"""


def context(db, requirement):
    active = set(db.execute("""
        SELECT kind, id FROM live JOIN related USING (id) WHERE requirement = ?
    """, (requirement,)))
    overlaps = set(db.execute("""
        SELECT target, first_id, second_id FROM candidates JOIN related
          ON related.id = first_id WHERE requirement = ?
    """, (requirement,)))
    return active, overlaps


def lineage(db, root):
    return {row[0] for row in db.execute("""
        WITH RECURSIVE history(id) AS (
          SELECT ?
          UNION
          SELECT p.value FROM history h JOIN ops o ON h.id = o.id,
                 json_each(o.body, '$.parents') p
        )
        SELECT id FROM history
    """, (root,))}


SPLIT = "requirements#R04.split"
RETIRE = "requirements#R04.retire"


def op(key, kind, target, **data):
    return {"op_id": key, "kind": kind, "target": target, "requirements": ["R04"], **data}


class ContextExperiment(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        source = snapshot(SNAPSHOTS[-1])
        paragraphs = read_sections(source)[0]["R04"].splitlines()
        split = next(p for p in paragraphs if p.startswith("**默认保留一个需求点。"))
        retire = next(p for p in paragraphs if p.startswith("**需求演进。"))
        self.seed = [
            op("doc", "source", "requirements", blob=SNAPSHOTS[-1]),
            op("s0", "rule", SPLIT, parents=["doc"], text=split, change="old"),
            op("done", "archive", SPLIT, change="old"),
            op("r0", "rule", RETIRE, parents=["doc"], text=retire),
            op("task", "task", "review", requirements=["R03", "R04"], depends_on=["guard"]),
            op("guard", "rule", "requirements#R10.check", requirements=["R10"]),
            op("other", "task", "preview", requirements=["R07"]),
        ]
        import_rows(self.db, self.seed)
        self.db.executescript(VIEWS)

    def test_partial_resolution_and_late_change(self):
        edits = [
            op("a", "edit", SPLIT, base="s0", parents=["s0"], change="A"),
            op("b", "edit", SPLIT, base="s0", parents=["s0"], change="B"),
            op("c", "edit", RETIRE, base="r0", parents=["r0"], change="B"),
        ]
        import_rows(self.db, edits)
        active, overlaps = context(self.db, "R04")
        self.assertEqual(overlaps, {(SPLIT, "a", "b")})
        self.assertIn(("rule", "s0"), active)
        self.assertNotIn(("task", "other"), active)
        self.assertEqual(context(self.db, "R03")[0], {("task", "task"), ("rule", "guard")})

        resolution = [
            op("d", "decision", SPLIT, ends=["s0", "a", "b"], parents=["a", "b"]),
            op("s1", "rule", SPLIT, parents=["d"]),
        ]
        import_rows(self.db, resolution)
        after = context(self.db, "R04")
        self.assertEqual(after, ({
            ("rule", "s1"), ("rule", "r0"), ("edit", "c"), ("task", "task"), ("rule", "guard")
        }, set()))
        self.assertEqual(lineage(self.db, "s1"), {"doc", "s0", "a", "b", "d", "s1"})
        # Rebuild with a different batch order, including a duplicate export.
        with closing(sqlite3.connect(":memory:")) as replay:
            import_rows(replay, resolution + edits + self.seed + edits)
            replay.executescript(VIEWS)
            self.assertEqual(context(replay, "R04"), after)

        import_rows(self.db, [op("z", "edit", SPLIT, base="s0", parents=["s0"], change="B")])
        self.assertEqual(context(self.db, "R04")[1], {(SPLIT, "s1", "z")})

    def test_shared_target_and_withdrawal(self):
        # One proposal was made for a different requirement, after a file move.
        import_rows(self.db, [
            op("a", "edit", SPLIT, base="s0", path="old/requirements.md"),
            op("b", "edit", SPLIT, base="s0", path="docs/requirements.md", requirements=["R03"]),
        ])
        for requirement in ("R03", "R04"):
            self.assertEqual(context(self.db, requirement)[1], {(SPLIT, "a", "b")})
        self.assertEqual(context(self.db, "R07")[1], set())
        import_rows(self.db, [op("w", "decision", SPLIT, ends=["a"], parents=["a"])])
        active, overlaps = context(self.db, "R03")
        self.assertEqual(overlaps, set())
        self.assertIn(("edit", "b"), active)
        self.assertIn(("rule", "s0"), active)
        active, overlaps = context(self.db, "R04")
        self.assertEqual(overlaps, set())
        self.assertNotIn(("edit", "a"), active)
        self.assertIn(("edit", "b"), active)

    def test_compatible_pair_stays_active(self):
        import_rows(self.db, [
            op("a", "edit", SPLIT, base="s0"),
            op("b", "edit", SPLIT, base="s0"),
            op("d", "decision", SPLIT, compatible=["b", "a"], parents=["a", "b"]),
        ])
        active, overlaps = context(self.db, "R04")
        self.assertEqual(overlaps, set())
        self.assertTrue({("edit", "a"), ("edit", "b")} <= active)
        import_rows(self.db, [op("c", "edit", SPLIT, base="s0")])
        self.assertEqual(context(self.db, "R04")[1], {(SPLIT, "a", "c"), (SPLIT, "b", "c")})

    def test_branch_rename_and_squash(self):
        with TemporaryDirectory() as tmp:
            parent, child = Path(tmp, "parent"), Path(tmp, "child")
            parent.mkdir()
            branch = f"codex/{date.today():%Y%m%d}-test-source"
            git(parent, "init", "-q", "-b", branch)
            export(parent, "batch", "seed", self.seed)
            git(parent, "add", "--", ".loreactor")
            git(parent, "commit", "-qm", "docs-record the starting requirements")
            git(parent, "worktree", "add", "-q", "-b", branch + "-a", str(child), "HEAD")

            for name, target, base in [("a", SPLIT, "s0"), ("b", RETIRE, "r0")]:
                if name == "b":
                    git(child, "branch", "-m", branch + "-renamed")
                row = op(name, "edit", target, change="A", base=base, parents=[base],
                         branch=git(child, "branch", "--show-current"),
                         base_commit=git(child, "rev-parse", "HEAD"))
                export(child, "batch", name, [row])
                git(child, "add", "--", ".loreactor")
                git(child, "commit", "-qm", f"docs-record proposal {name}")
            git(parent, "merge", "--squash", branch + "-renamed")
            git(parent, "commit", "-qm", "docs-integrate both proposals")
            rows = {r["op_id"]: r for r in index_rows(parent)}
            self.assertEqual(rows["a"]["branch"], branch + "-a")
            self.assertEqual(rows["b"]["branch"], branch + "-renamed")
            self.assertNotIn(rows["b"]["base_commit"], git(parent, "rev-list", "HEAD").splitlines())
            carrier = git(parent, "log", "-1", "--format=%H", "--diff-filter=A",
                          "--", ".loreactor/records/b-0000.jsonl")
            self.assertEqual(carrier, git(parent, "rev-parse", "HEAD"))
            with closing(sqlite3.connect(":memory:")) as replay:
                import_rows(replay, rows.values())
                replay.executescript(VIEWS)
                self.assertEqual(lineage(replay, "b"), {"doc", "r0", "b"})
                self.assertEqual(context(replay, "R04")[1], set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
