"""M4-13 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
import json
from copy import deepcopy


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("tools.m4_handoff")
        except ModuleNotFoundError as error:
            if error.name != "tools.m4_handoff":
                raise
            self.fail("missing implementation: " + error.name)

    def test_T01_completion_claim_requires_frozen_plan_authority_and_real_history(self):
        tool=self.base/"manager"
        self.api.m4_batch.install(ROOT,tool)
        data=self.api.history(ROOT,tool,"5a9822005e877bc7f5bad9bc83834e426876f8bf5a5b087178dc41064e0a141f")
        audit=self.api.lineage(data,through=12)
        self.assertEqual(audit["gaps"],[])
        self.assertEqual(len(audit["tasks"]),12)
        self.assertEqual(len(audit["issues"]),26)
        self.assertEqual(audit["tasks"]["M4-12"]["observations"],5)
        self.assertTrue(audit["tasks"]["M4-10"]["delegated"])
        self.assertEqual(audit["tasks"]["M4-11"]["revision"],
                         json.loads((ROOT/"docs/m4/reports/M4-11.json").read_bytes())["revision"])
        for missing in ("M4-input","M4-plan-approval","M4-delegation","M4-03-prepare","M4-04-sdd-file",
                        "M4-05-technical","M4-06-report","M4-08-result-file","M4-I01-observed",
                        "M4-I22-closed","M4-12-red-1a5e5927644e"):
            with self.subTest(missing=missing):
                changed=deepcopy(data)
                del changed["records"][missing]
                problems=self.api.lineage(changed,through=12)["gaps"]
                self.assertIn(missing,json.dumps(problems))
        for op,key,value in (("M4-01-prepare","plan_version","old"),
                             ("M4-05-technical","actor","user"),
                             ("M4-10-technical","at","2032-01-01T00:00:00+00:00"),
                             ("M4-12-report","digest","other"),
                             ("M4-04-sdd-file","sha256","wrong")):
            with self.subTest(op=op):
                changed=deepcopy(data)
                changed["records"][op][key]=value
                self.assertTrue(self.api.lineage(changed,through=12)["gaps"])
        self.assertTrue(self.api.lineage(data)["gaps"])

    def test_T02_actual_incoming_documents_and_managed_branches(self):
        run=self.api.trial()
        self.assertEqual(self.api.differences(run),[])
        old=run["legacy"]
        self.assertEqual([i["status"] for i in old],["untracked","collected","reviewed"])
        self.assertEqual([i["blocking"] for i in old],[True,True,False])
        self.assertEqual(old[0]["path"],"docs/footnote.md")
        self.assertEqual(old[0]["key"],old[-1]["key"])
        self.assertTrue(old[-1]["points"] and old[-1]["reviews"])
        self.assertEqual([r["status"] for r in run["ci"]],["failed","passed"])
        bad,part,ok=run["managed"]
        self.assertEqual([r["blocking"] for r in (bad,part,ok)],[["mobile","web"],["mobile"],[]])
        self.assertEqual(bad["web"]["rules"],["30"])
        self.assertEqual(part["web"]["rules"],["7"])
        self.assertEqual(part["mobile"]["status"],"held")
        self.assertEqual(ok["mobile"]["rules"],["14"])
        self.assertTrue(all(r["other"]["status"]=="current" for r in run["managed"]))
        self.assertFalse(part["mobile"]["publish"])
        self.assertTrue(ok["mobile"]["publish"])
        for key in ("legacy","managed","ci"):
            incomplete=deepcopy(run)
            del incomplete[key][0]
            self.assertTrue(self.api.differences(incomplete))
        part["mobile"]["publish"]=True
        self.assertTrue(self.api.differences(run))

    def test_T03_copied_screenshots_and_wrong_commit_greens_do_not_prove_handoff(self):
        archive=json.loads((ROOT/"docs/m4/evidence/M4-11.json").read_bytes())
        result=self.api.platform(archive)
        self.assertFalse(result["gaps"])
        self.assertEqual([r["status"] for r in result["runs"]],["passed","failed","passed"])
        self.assertEqual([r["run"] for r in result["runs"]],[52089443736,52089616573,52089777202])
        for label in ("only mock","green on wrong SHA","wrong job","no readback","only local","orphan only"):
            with self.subTest(label=label):
                changed=deepcopy(archive)
                runs=changed["platform"]
                if label=="only mock":
                    changed["platform"]=[]
                if label=="green on wrong SHA":
                    runs[1]["observation"]=runs[2]["observation"]
                if label=="wrong job":
                    runs[1]["job"]["run_id"]=runs[0]["run"]["id"]
                if label=="no readback":
                    del runs[1]["reread"]
                if label=="only local":
                    del runs[2]["run"]
                if label=="orphan only":
                    runs[1]["observation"]["report"]["problems"].pop()
                self.assertTrue(self.api.platform(changed)["gaps"])
        trial=self.api.trial()
        one,two=trial["recovery"]
        self.assertEqual(one["commit"],two["commit"])
        self.assertEqual(one["digest"],two["digest"])
        self.assertEqual(two["commit"],trial["managed"][-1]["commit"])
        self.assertFalse(two["index_before"])
        self.assertFalse(self.api.differences(trial))
        two["commit"]=trial["managed"][0]["commit"]
        self.assertTrue(self.api.differences(trial))
        trial["recovery"]=[one]
        self.assertTrue(self.api.differences(trial))

    def test_T04_technical_result_cannot_close_the_product_or_merge(self):
        before=self.git("show-ref",repo=ROOT)
        source=self.git("rev-parse","HEAD",repo=ROOT)
        for n,issues,expected in ((12,[],"in_progress"),(13,["missing proof"],"blocked"),
                                  (13,[],"verified")):
            release=self.api.result(source,n,issues)
            self.assertEqual(release["technical"],expected)
            self.assertEqual(release["final"],"pending_user")
            self.assertEqual(release["merge"],"not_performed")
            self.assertEqual(release["independent"],"separate")
            self.assertEqual(release["commit"],source)
            self.assertNotIn("product_accepted",release)
        self.assertEqual(before,self.git("show-ref",repo=ROOT))


if __name__ == "__main__":
    unittest.main(verbosity=2)
