"""Independent edge cases for M5-06. Run with python3 -B -S docs/m5/checks/intake.py."""
from pathlib import Path
import runpy
import unittest

fixture = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tdd/M5-06.py"))
GUIDE, TEXT, AT = (fixture[key] for key in ("GUIDE", "TEXT", "AT"))


class IntakeChecks(unittest.TestCase):
    def setUp(self):
        self.case = fixture["Contract"]()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def test_removed_document_leaves_the_batch_unbound(self):
        case = self.case
        oid = case.stage(GUIDE, TEXT)
        case.collect("staged", oid)
        batch = case.seal()
        case.git("restore", "--staged", "--", GUIDE)
        result = case.read("inspect-tree", "--staged", *case.policy, *batch,
                           error="TREE_CHECK_FAILED")["report"]
        self.assertTrue(result["selection"]["passed"])
        self.assertIn(("STALE_MATERIAL", GUIDE), [(p["code"], p.get("path"))
                                                for p in result["tree_check"]["problems"]])
        case.stage(GUIDE, TEXT)
        case.inspect(*batch)

    def test_cannot_review_or_learn_from_a_pending_reference(self):
        case = self.case
        oid = case.stage(GUIDE, TEXT)
        receipt = case.collect("staged", oid)
        claim = dict(op="premature", use="staged", at=AT, claim="七日", position="第一行",
                     conditions="离线", expect=receipt["version"])
        case.cli("work", "learn", data=claim, error="UNPINNED_SOURCE")
        tip = case.commit_checked(case.seal())
        scan = case.read("legacy", "scan", case.start)
        context = dict(before=case.start, key=scan["items"][0]["key"], at=AT)
        capture = case.cli("legacy", "capture", data=dict(context, expect=scan["version"],
                           purpose="参考", requirements=["R01"]))
        self.assertNotEqual(capture["use"], "staged")
        source = case.read("query", "trace", capture["use"])["nodes"][capture["use"]]
        self.assertEqual(source["originals"][0]["source"]["commit"], tip)
        case.cli("legacy", "review", data=dict(context, expect=capture["version"], actor="tester",
                 mode="retain", proof="没有分析", decisions=[]), error="ANALYSIS_REQUIRED")
        self.assertTrue(case.read("legacy", "scan", case.start)["blocking"])

    def test_snapshot_tracks_only_unreviewed_additions_until_the_exact_review(self):
        case = self.case
        oid = case.stage(GUIDE, TEXT)
        case.collect("staged", oid)
        tip = case.commit_checked(case.seal())
        self.assertFalse(case.cli("project", "open")["safe"])
        before = case.read("query", "snapshot", "--ref", tip)
        self.assertIn(("SOURCE_CHANGED", GUIDE, oid),
                      [(p["code"], p.get("path"), p.get("observed")) for p in before["gaps"]])
        scan = case.read("legacy", "scan", case.start)
        context = dict(before=case.start, key=scan["items"][0]["key"], at=AT)
        pinned = case.collect("pinned", oid)
        receipt = case.cli("legacy", "capture", data=dict(context, expect=pinned["version"],
                           purpose="参考", requirements=["R01"]))
        learned = case.cli("work", "learn", data=dict(op="point", use=receipt["use"], at=AT,
                           claim="七日", position="第一行", conditions="离线", expect=receipt["version"],
                           fragment=pinned["fragments"][0]["id"]))
        self.assertFalse(case.read("query", "snapshot")["healthy"])
        case.cli("legacy", "review", data=dict(context, expect=learned["version"], actor="tester",
                 proof="示例仅作离线参考", mode="retain", decisions=[]))
        reviewed = case.commit_checked(case.seal())
        self.assertTrue(case.read("query", "snapshot", "--ref", reviewed)["healthy"])
        self.assertTrue(case.cli("project", "open")["safe"])
        self.assertEqual(case.read("query", "snapshot", "--ref", tip), before)

    def test_missing_index_after_publication_needs_no_blank_replacement(self):
        case = self.case
        receipt = case.note("record")
        case.seal()
        case.commit()
        case.db.rename(case.db.with_suffix(".backup"))
        self.assertTrue(case.read("project", "before-switch")["safe"])
        self.assertEqual(case.read("work", "resume")["state"], "clean")
        self.assertFalse(case.db.exists())
        self.assertEqual(case.cli("project", "open")["visible"], receipt["local"])

    def test_sealed_but_never_committed_work_stays_held_after_switch(self):
        case = self.case
        receipt = case.note("still-local")
        case.seal()
        case.git("switch", "-qc", case.branch_name("other"))
        self.assertFalse(case.read("project", "before-switch")["safe"])
        state = case.cli("project", "open")
        self.assertEqual(sorted(state["held"]), receipt["local"])
        self.assertFalse(state["safe"] or state["visible"])
        case.git("switch", "-q", case.branch)
        self.assertEqual(case.read("work", "resume")["state"], "sealed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
