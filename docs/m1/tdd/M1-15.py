"""M1-15 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from loreactor.errors import LoreactorError
from loreactor.fragments import inventory
from support import ROOT, RepoCase


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.lineage")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.lineage":
                raise
            self.fail("missing implementation: " + error.name)

    def version(self, text, path="a.md", previous=None):
        self.put(path, text)
        return self.api.advance(previous, inventory(self.commit(), self.repo))

    def test_T01_move_insert_and_replay(self):
        a = self.version("A\n\nUnique\n")
        (self.repo / "a.md").rename(self.repo / "b.md")
        b = self.version("Before\n\nA\n\nUnique\n", "b.md", a)
        old = a["fragments"][1]
        new = b["fragments"][-1]
        self.assertEqual(new["identity"], old["identity"])
        self.assertEqual(new["revision"], old["revision"])
        self.assertEqual((new["path"], new["start"], new["change"]), ("b.md", 5, "moved"))
        self.assertEqual((old["path"], old["start"]), ("a.md", 3))
        self.assertEqual(list(self.api.history("HEAD", self.repo))[-1], b)

    def test_T02_never_arbitrarily_pair_identical_text(self):
        initial = self.version("same\n\nsame")
        updated = self.version("first\n\nsame\n\nsame", previous=initial)
        prior = {p["identity"] for p in initial["fragments"]}
        self.assertEqual(len(prior), 2)
        for part in updated["fragments"][1:]:
            self.assertEqual(set(part["candidates"]), prior)
            self.assertTrue(part["review"])
            self.assertNotIn(part["identity"], prior)

    def test_T03_character_conservation_and_multi_parent_history(self):
        state = self.version("甲乙丙丁\n\n戊己")
        first, second = [p["id"] for p in state["fragments"]]
        def adjust(frame, ids, intervals, why="clarify scope"):
            return self.api.adjust(frame, ids, intervals, why, self.repo)
        split = adjust(state, [first], [[0, 2], [2, 4]])
        parts = split["fragments"]
        self.assertEqual([p["span"] for p in parts[:2]], [[0, 2], [2, 4]])
        merged = adjust(split, [p["id"] for p in parts], [[0, 8]])
        self.assertEqual(len(merged["fragments"][0]["parents"]), 3)
        self.assertEqual(merged["adjustments"][0]["original"][0]["id"], first)
        self.assertEqual(second, parts[-1]["id"])
        for invalid in ([[0, 1], [2, 4]], [[0, 3], [2, 4]], [[0, 5]], [[0, 0], [0, 4]]):
            with self.assertRaises(LoreactorError):
                adjust(state, [first], invalid)
        with self.assertRaises(LoreactorError):
            adjust(state, [first], [[0, 4]], "")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_T04_versions_change_only_where_needed(self):
        self.put("untouched.md", "stable")
        old = self.version("# Old\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nDelete")
        new = self.version("# New\n| A | C |\n| --- | --- |\n| 1 | 2 |", previous=old)
        row = next(p for p in new["fragments"] if p["kind"] == "row")
        self.assertEqual(row["change"], "context")
        self.assertTrue(row["review"])
        self.assertIn(old["fragments"][3]["identity"], {p["identity"] for p in new["removed"]})
        self.assertFalse(new["fragments"][-1]["review"])
        snap = inventory("HEAD", self.repo)
        snap["files"].reverse()
        self.assertEqual(new, self.api.advance(old, snap))
        snap["rule"] = "fragments/next"
        revised = self.api.advance(new, snap)
        self.assertTrue(all(p["review"] for p in revised["fragments"]))
        self.assertTrue(all(p["change"] == "rule" for p in revised["fragments"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
