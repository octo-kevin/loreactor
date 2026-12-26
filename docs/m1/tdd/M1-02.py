"""M1-02. Observe net first-parent changes, including incomplete histories."""

import unittest

from support import RepoCase


class Timeline(RepoCase):
    def test_T01_preserve_each_version_and_path(self):
        self.put("文\t档", "v1")
        first = self.commit()
        self.put("文\t档", "v2")
        second = self.commit()
        self.git("mv", "文\t档", "new")
        third = self.commit()
        (self.repo / "new").unlink()
        last = self.commit("docs-remove note\n\nTest body")
        result = self.cli("timeline", "--ref", self.branch)
        self.assertEqual(result, self.cli("timeline", "--ref", last))
        self.assertEqual((result["start"], result["commit"], result["gaps"]), (first, last, []))
        steps = result["steps"]
        self.assertEqual([s["commit"] for s in steps], [first, second, third, last])
        self.assertEqual(steps[-1]["message"], "docs-remove note\n\nTest body")
        self.assertEqual(steps[0]["parents"], [])
        changes = [s["changes"][0] for s in steps]
        self.assertEqual([c["kind"] for c in changes], ["add", "modify", "move", "delete"])
        self.assertEqual(changes[1]["before"], changes[0]["after"])
        self.assertEqual(changes[2]["before"], changes[1]["after"])
        self.assertEqual(changes[3]["before"], changes[2]["after"])
        self.assertEqual(changes[2]["after"]["path"], "new")
        self.assertEqual(changes[3]["before"]["oid"], self.git("rev-parse", third + ":new"))
        self.assertIsNone(changes[3]["after"])
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_T02_merge_has_only_the_net_change(self):
        self.put("note", "one")
        first = self.commit()
        self.git("switch", "-qc", self.branch_name("side"))
        self.put("note", "side")
        intermediate = self.commit()
        self.put("note", "two")
        side = self.commit()
        self.git("switch", "-q", self.branch)
        self.git("merge", "--no-ff", "-qm", "test-merge side", side)
        head = self.git("rev-parse", "HEAD")
        steps = self.cli("timeline", "--ref", head)["steps"]
        self.assertEqual([s["commit"] for s in steps], [first, head])
        self.assertEqual(steps[-1]["parents"], [first, side])
        self.assertEqual(len(steps[-1]["changes"]), 1)
        diff = steps[-1]["changes"][0]
        self.assertEqual(diff["before"]["oid"], self.git("rev-parse", first + ":note"))
        self.assertEqual(diff["after"]["oid"], self.git("rev-parse", side + ":note"))
        self.assertNotEqual(diff["after"]["oid"], self.git("rev-parse", intermediate + ":note"))

    def test_T03_shallow_does_not_invent_a_root_or_rename(self):
        self.put("a", "same")
        self.put("b", "same")
        first = self.commit()
        self.git("mv", "a", "c")
        self.git("mv", "b", "d")
        middle = self.commit()
        self.put("d", "later")
        last = self.commit()
        changes = self.cli("timeline", "--ref", last)["steps"][1]["changes"]
        self.assertCountEqual([c["kind"] for c in changes], ["add", "delete"] * 2)
        self.assertTrue(all(c["ambiguous"] for c in changes))
        shallow = self.base / "shallow"
        self.git("clone", "-q", "--depth=2", self.repo.as_uri(), str(shallow))
        cut = self.cli("timeline", "--ref", "HEAD", repo=shallow)
        self.assertEqual((cut["start"], cut["commit"]), (middle, last))
        self.assertEqual(cut["gaps"], [{"code": "MISSING_PARENT", "commit": middle, "parent": first}])
        self.assertEqual([c["kind"] for c in cut["steps"][0]["changes"]], ["initial"] * 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
