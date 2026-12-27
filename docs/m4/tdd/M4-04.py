"""M4-04. Compare immutable Git snapshots and explicit business predecessors."""
import importlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.batches import plan_batch
from loreactor.codec import canonical


def operation(uid, kind, content, *, refs=(), sources=(), baseline=None):
    return dict(op_id=uid, kind=kind, content=content, refs=list(refs), sources=list(sources),
                change_id="report-period", baseline=baseline, branch="old-name", head=None)


def revision(uid, value, prior="v0", scope="web", **extra):
    body = dict(id="R07", target="report.days", scope=scope, rules=[value], status="confirmed",
                supersedes=[prior] if prior else [])
    return operation(uid, "revision", body, baseline=prior, **extra)


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.three_way")
        except ModuleNotFoundError as exc:
            if exc.name != "loreactor.three_way":
                raise
            self.fail("missing implementation: " + exc.name)
        self.zero = revision("v0", "30", None, "project")
        self.initial_path = self.batch(1, self.zero)
        self.start = self.commit()

    def batch(self, number, *rows):
        plan, chunks = plan_batch(rows, f"{number:032x}", 100, 1024*1024)
        self.put(plan["manifest"], canonical(plan) + b"\n")
        self.put(plan["parts"][0]["file"], chunks[0])
        return plan["parts"][0]["file"]

    def fork(self):
        self.git("switch", "-qc", self.branch_name("other"), self.start)

    def compare(self, *args, **kwargs):
        return self.api.three_way(self.repo, *args, **kwargs)

    def test_T01_dedupe_preserves_locations_and_parent_order(self):
        copy_path = self.batch(2, self.zero)
        left_path = self.batch(3, revision("L", "7"))
        left = self.commit()
        self.fork()
        self.batch(2, self.zero)
        right_path = self.batch(4, revision("R", "14", scope="mobile"))
        right = self.commit()
        self.batch(3, revision("L", "7"))
        self.git("add", "--", ".loreactor/records")
        merge = self.git("commit-tree", self.git("write-tree"), "-p", right, "-p", left,
                         "-m", "test-synthesize two parents")
        self.put(left_path, b"uncommitted local damage")
        before = self.git("status", "--porcelain")
        result = self.compare(merge)
        self.assertEqual((result["base"], result["left"], result["right"]), (self.start, right, left))
        self.assertEqual(result["common"], ["v0"])
        self.assertEqual(result["new"], {"left": ["R"], "right": ["L"]})
        self.assertEqual(set(result["operations"]), {"L", "R", "v0"})
        for uid, paths in (("v0", {self.initial_path, copy_path}), ("L", {left_path}), ("R", {right_path})):
            self.assertEqual({loc["path"] for loc in result["origins"][uid]}, paths)
        reverse = self.compare(left, right, base=self.start)
        for key in ("common", "operations", "origins", "conflicts", "gaps"):
            self.assertEqual(result[key], reverse[key])
        self.assertEqual(result["changes"]["left"], reverse["changes"]["right"])
        self.assertEqual(result["changes"]["right"], reverse["changes"]["left"])
        self.assertFalse(result["conflicts"] or result["gaps"])
        self.assertEqual(before, self.git("status", "--porcelain"))
        self.assertFalse((self.repo / ".loreactor/local").exists())

    def test_T02_conflicting_id_keeps_both_values_and_versions(self):
        one = self.batch(2, revision("same", "7"))
        left = self.commit()
        self.fork()
        two = self.batch(3, revision("same", "14"))
        right = self.commit()
        expected = {("7", one, left, self.git("rev-parse", left+":"+one)),
                    ("14", two, right, self.git("rev-parse", right+":"+two))}
        for first, second in ((left, right), (right, left)):
            data = self.compare(first, second)
            self.assertNotIn("same", data["operations"])
            self.assertEqual(data["changes"], {"left": [], "right": []})
            conflict, = data["conflicts"]
            self.assertEqual((conflict["code"], conflict["op_id"]), ("OP_ID_CONFLICT", "same"))
            self.assertEqual({(var["row"]["content"]["rules"][0], origin["path"],
                               origin["commit"], origin["version"])
                              for var in conflict["variants"] for origin in var["origins"]}, expected)
        self.batch(2, revision("same", "7"))
        combined = self.compare(self.start, self.commit())
        self.assertEqual(len(combined["conflicts"][0]["variants"]), 2)
        self.assertEqual(combined["operations"], {"v0": self.zero})

    def test_T03_rename_and_squash_use_the_saved_predecessor(self):
        new = dict(revision("L", "7"), head="f" * len(self.start))
        self.batch(2, new)
        tip = self.commit()
        renamed = self.branch_name("renamed")
        self.git("branch", "-m", renamed)
        self.assertEqual(self.compare(self.start, renamed), self.compare(self.start, tip))
        # Recreate a compressed history without the previous Git root.
        squash = self.git("commit-tree", tip+"^{tree}", "-m", "test-retain only the final tree")
        data = self.compare(self.start, squash)
        self.assertIsNone(data["base"])
        change, = data["changes"]["right"]
        self.assertEqual((change["base"], change["before"]["rules"]), ("v0", ["30"]))
        self.assertFalse(data["gaps"])
        self.fork()
        self.batch(3, dict(revision("broken", "14", prior="absent", scope="mobile"), head=tip))
        broken = self.compare(tip, self.commit())
        self.assertTrue(any((g.get("op_id"), g.get("target"), g.get("scope")) ==
                            ("broken", "report.days", "mobile") for g in broken["gaps"]))
        self.assertEqual([x["op_id"] for x in broken["changes"]["left"]], ["L"])
        self.assertFalse(broken["changes"]["right"])

    def test_T04_follow_revisions_instead_of_line_order_or_head(self):
        source = dict(path="manual.md", version="manual-v2", start=7, end=8)
        fragment = operation("frag", "source", {"requirements": ["R07"]}, sources=[source])
        analysis = operation("why", "interpretation", {"summary": "shorter"}, refs=["frag"])
        decision = operation("yes", "decision", {"status": "confirmed"}, refs=["why"])
        first = dict(revision("z-first", "14"), head=self.start)
        last = dict(revision("a-last", "7", prior="z-first", refs=["yes"]), head=self.start)
        last["content"]["decision"] = "yes"
        proof = operation("proof", "evidence", {"revision": "a-last", "scope": "web",
                                               "status": "verified"}, refs=["a-last"])
        self.batch(2, last, proof, first, decision, analysis, fragment)
        left = self.commit()
        self.fork()
        self.put("unrelated", "no business changes\n")
        right = self.commit()
        data = self.compare(left, right)
        self.assertFalse(data["conflicts"] or data["gaps"] or data["changes"]["right"])
        change, = data["changes"]["left"]
        self.assertEqual((change["id"], change["target"], change["scope"]), ("R07", "report.days", "web"))
        self.assertEqual((change["op_id"], change["base"]), ("a-last", "v0"))
        self.assertEqual((change["before"]["rules"], change["after"]["rules"]), (["30"], ["7"]))
        self.assertEqual(change["lineage"], ["v0", "z-first", "a-last"])
        self.assertTrue({"yes", "why", "frag", "proof"} <= set(change["related"]))
        self.assertIn(source, change["sources"])
        self.assertEqual(data["operations"]["proof"], proof)

    def test_T03_shared_revisions_still_need_valid_predecessors(self):
        other = revision("other", "60", prior=None, scope="project")
        other["content"]["target"] = "retention.days"
        missing = revision("missing", "21", prior="absent")
        wrong = revision("wrong", "22", prior="other", scope="mobile")
        self.batch(2, other, missing, wrong)
        common = self.commit()
        self.batch(3, revision("web-tip", "7", prior="missing"),
                   revision("mobile-tip", "8", prior="wrong", scope="mobile"),
                   revision("valid", "9", scope="desktop"))
        tip = self.commit()
        forward = self.compare(tip, common)
        reverse = self.compare(common, tip)
        self.assertEqual(forward["gaps"], reverse["gaps"])
        self.assertTrue({"missing", "wrong"} <= set(forward["common"]))
        for data, side in ((forward, "left"), (reverse, "right")):
            self.assertEqual([row["op_id"] for row in data["changes"][side]], ["valid"])
            for scope, ids in (("web", {"missing", "web-tip"}), ("mobile", {"wrong", "mobile-tip"})):
                self.assertTrue(any(g.get("scope") == scope and g.get("op_id") in ids
                                    for g in data["gaps"]), data["gaps"])

    def test_T03_baseline_only_shared_record_cannot_hide_a_stale_predecessor(self):
        shared = revision("prior", "21")
        del shared["content"]["supersedes"]
        self.batch(2, shared)
        self.batch(3, revision("stale", "7"), revision("independent", "9", scope="mobile"))
        left = self.commit()
        self.fork()
        self.batch(2, shared)
        right = self.commit()
        data = self.compare(left, right)
        self.assertEqual(data["base"], self.start)
        self.assertIn("prior", data["common"])
        self.assertNotIn("prior", data["base_ids"])
        self.assertEqual([r["op_id"] for r in data["changes"]["left"]], ["independent"])
        self.assertFalse(data["changes"]["right"])
        self.assertTrue(any(g.get("op_id") == "stale" and g.get("scope") == "web"
                            for g in data["gaps"]), data["gaps"])

    def test_T04_decision_and_revision_must_agree_on_explicit_base(self):
        decision = operation("vote", "decision", dict(status="confirmed", id="R07",
                             target="report.days", scope="web", base="another-version"))
        bad = revision("bad", "7", refs=["vote"])
        bad["content"]["decision"] = "vote"
        self.batch(2, decision, bad, revision("valid", "9", scope="mobile"))
        data = self.compare(self.commit(), self.start)
        self.assertEqual([r["op_id"] for r in data["changes"]["left"]], ["valid"])
        self.assertTrue(any(g.get("op_id") == "bad" and g.get("scope") == "web"
                            for g in data["gaps"]), data["gaps"])
        self.assertEqual(data["operations"]["vote"], decision)


if __name__ == "__main__":
    unittest.main(verbosity=2)
