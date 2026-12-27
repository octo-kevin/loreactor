"""M3-10 on the current impact gate. Retain the five original test identities."""
from pathlib import Path
import runpy
import unittest

source = runpy.run_path(str(Path(__file__).resolve().parents[2]/"m3/tdd/M3-10.py"))


class Contract(source["Contract"]):
    def assess(self, rule):
        blocked = self.deliver("before_checks", rule, proof="results/day", error="ACTION_RESTRICTED")
        self.assertEqual({item["code"] for item in blocked["reasons"]}, {"UNREVIEWED_DEPENDENCY"})
        self.assertNotIn("before_checks", self.work.frame()["operations"])
        rows = self.cli("work", "assess", data=dict(op="assess", expect=self.work.frame()["version"],
                        before="r", after="new", reason="确认区间不变", id="R07", scope="web"))["checks"]
        self.assertCountEqual([item["subject"] for item in rows], ["day", "day#evidence", "period"])
        return {item["subject"]:item for item in rows}

    def close(self, item, reuse=False):
        self.cli("work", "resolve", data=dict(op="review" if reuse else "end-"+item["subject"],
                 expect=self.work.frame()["version"], check=item["ref"], version=item["version"],
                 scope="web", actor="reviewer", proof="已核对同一时间区间" if reuse else "原记录仅保留旧版",
                 decision="reuse" if reuse else "invalidate"))

    def rule(self, key="period", *args, **kwargs):
        result = super().rule(key, *args, **kwargs)
        if key == "newrule":
            # The original retest case requires fresh observations for this revision.
            for item in self.assess(key).values():
                self.close(item)
        return result

    def test_T03_implicit_reuse_of_one_proof(self):
        self.rev(criteria=["范围"])
        self.rule()
        self.deliver()
        self.rev("new",criteria=["范围"],supersedes=["r"])
        self.rule("v2",revision="new")
        checks = self.assess("v2")
        self.close(checks["day#evidence"], True)
        reuse = dict(reuse="day#evidence",clearance="review",proof="results/day")
        partial = self.deliver("copy","v2",error="ACTION_RESTRICTED",**reuse)
        self.assertCountEqual([r["path"] for r in partial["reasons"]], [["r","period"],["r","day"]])
        self.assertNotIn("copy", self.work.frame()["operations"])
        for key in ("day","period"):
            self.close(checks[key])
        self.deliver("implicit","v2",proof="results/day",error="RECHECK_REQUIRED")
        self.assertNotIn("implicit", self.work.frame()["operations"])
        out = self.deliver("copy","v2",**reuse)
        self.assertEqual(out["status"],"passed")
        self.assertIn("review",self.work.frame()["operations"]["copy"]["refs"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
