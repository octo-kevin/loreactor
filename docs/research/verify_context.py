"""Context experiments with pinned documents, synthetic operations and isolated Git."""

import sqlite3
import unittest
from contextlib import closing
from datetime import date
from difflib import SequenceMatcher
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
WHERE e.kind IN ('rule', 'edit', 'task', 'review')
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


def stale_dependencies(db, requirement):
    """Find direct consumers of retired rules from either end of a live dependency."""
    return set(db.execute("""
        WITH relevant AS (SELECT id FROM related WHERE requirement = ?)
        SELECT consumer.id, prior.id, current.id
        FROM live consumer
        JOIN json_each(consumer.body, '$.depends_on') link
        JOIN entries prior ON prior.id = link.value AND prior.kind = 'rule'
        LEFT JOIN live current ON current.target = prior.target AND current.kind = 'rule'
        WHERE NOT EXISTS (SELECT 1 FROM live WHERE id = prior.id)
          AND (consumer.id IN relevant OR current.id IN relevant
               OR ? IN (SELECT value FROM json_each(prior.body, '$.requirements')))
    """, (requirement, requirement)))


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


def legacy_reviews(before, after):
    """These snapshots have requirement headings and scenario links but no rule IDs."""
    old, _, old_links = read_sections(snapshot(before))
    new, _, new_links = read_sections(snapshot(after))
    for req in sorted(old.keys() | new.keys() | old_links.keys() | new_links.keys()):
        locations = []
        if old.get(req) != new.get(req):
            locations.append("section")
        if old_links.get(req) != new_links.get(req):
            locations.append("scenarios")
        if locations:
            yield op(f"{before}-{after}-{req}", "review", f"requirements#{req}",
                     requirements=[req], locations=locations, before=before, after=after)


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

    def test_legacy_changes_are_review_hints_only(self):
        hints = list(legacy_reviews(*SNAPSHOTS[-2:]))
        self.assertEqual({r["requirements"][0]: r["locations"] for r in hints}, {
            "R02": ["scenarios"], "R03": ["scenarios"],
            "R04": ["section", "scenarios"], "R05": ["scenarios"],
        })
        active, overlaps = context(self.db, "R04")
        import_rows(self.db, hints + hints)
        hint = next(row for row in hints if row["requirements"] == ["R04"])
        expected = active | {("review", hint["op_id"])}
        self.assertEqual(context(self.db, "R04"), (expected, overlaps))
        import_rows(self.db, [op("checked", "decision", hint["target"], ends=[hint["op_id"]])])
        import_rows(self.db, hints)
        self.assertEqual(context(self.db, "R04"), (active, overlaps))
        for req in ("R02", "R03", "R05"):
            self.assertTrue(any(kind == "review" for kind, _ in context(self.db, req)[0]))
        self.assertEqual(list(legacy_reviews(SNAPSHOTS[-1], SNAPSHOTS[-1])), [])

    def test_unassigned_text_waits_for_mapping(self):
        before = ["规划", "任务独立就拆分需求", "验收"]
        after = ["规划", "确认后再拆分需求", "验收"]
        changes = [span for span in SequenceMatcher(None, before, after).get_opcodes()
                   if span[0] != "equal"]
        self.assertEqual(changes, [("replace", 1, 2, 1, 2)])
        active, overlaps = context(self.db, "R04")
        pending = op("old", "review", "notes.md", requirements=[],
                     before="v1", after="v2", spans=changes)
        import_rows(self.db, [pending])
        unassigned = """
            SELECT id FROM live WHERE kind = 'review' AND json_array_length(body, '$.requirements') = 0
        """
        self.assertEqual(self.db.execute(unassigned).fetchall(), [("old",)])
        self.assertEqual(context(self.db, "R04"), (active, overlaps))
        # Explicit mapping adds a proposal only. The diff cannot supply this mapping.
        import_rows(self.db, [
            op("map", "decision", "notes.md", ends=["old"], parents=["old"]),
            op("candidate", "edit", SPLIT, base="s0", parents=["map"]),
        ])
        self.assertEqual(self.db.execute(unassigned).fetchall(), [])
        self.assertEqual(context(self.db, "R04"), (active | {("edit", "candidate")}, overlaps))
        self.assertEqual(lineage(self.db, "candidate"), {"candidate", "map", "old"})

    def test_scoped_decision_across_documents(self):
        # Explicit finite scopes only. Select applicable rows before applying decisions.
        both = ["web", "mobile"]
        target = "reports.default_days"
        rows = [
            op("p", "rule", target, scopes=both),
            op("a", "edit", target, base="p", scopes=both, path="spec.md"),
            op("b", "edit", target, base="p", scopes=both, path="guide.md", requirements=["R03"]),
            op("d", "decision", target, scopes=["web"], compatible=["a", "b"]),
            op("c", "edit", target, base="p", scopes=["mobile"], path="mobile.md"),
        ]
        for scope, pairs in [("web", set()), ("mobile", {("a", "b"), ("a", "c"), ("b", "c")})]:
            with self.subTest(scope=scope), closing(sqlite3.connect(":memory:")) as db:
                import_rows(db, (r for r in rows if scope in r["scopes"]))
                db.executescript(VIEWS)
                active, overlaps = context(db, "R04")
                self.assertEqual(overlaps, {(target, a, b) for a, b in pairs})
                self.assertEqual(("edit", "c") in active, scope == "mobile")
                self.assertIn(("edit", "b"), active)

    def test_dependency_review_preserves_the_original_revision(self):
        import_rows(self.db, [
            op("t", "task", "plan", requirements=["R03"], depends_on=["s0"], parents=["s0"]),
            op("h", "task", "archive", requirements=["R07"], parents=["s0"]),
            op("d", "decision", SPLIT, ends=["s0"], parents=["s0"]),
        ])
        self.assertEqual(stale_dependencies(self.db, "R04"), {("t", "s0", None)})
        import_rows(self.db, [op("s1", "rule", SPLIT, parents=["d"])])
        for req in ("R03", "R04"):
            self.assertEqual(stale_dependencies(self.db, req), {("t", "s0", "s1")})
        self.assertEqual(stale_dependencies(self.db, "R07"), set())
        import_rows(self.db, [
            op("finish", "decision", "plan", ends=["t"], requirements=["R03"]),
            op("t2", "task", "plan", requirements=["R03"], depends_on=["s1"], parents=["t"]),
        ])
        self.assertEqual(stale_dependencies(self.db, "R04"), set())
        self.assertEqual(lineage(self.db, "t2"), {"t2", "t", "s0", "doc"})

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
