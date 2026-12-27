"""M4-05 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.merge_candidates")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.merge_candidates":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.put("manual.md","30\n")
        self.commit()
        self.root=self.add([self.rule("base","30","project",prior=None)])
        self.side=self.branch_name("right")

    def rule(self,op,days,scope="web",prior="base",src=None,**extra):
        return event(op,"revision",dict(id="R07",target="days",status="confirmed",scope=scope,
            rules=[days],supersedes=[prior] if prior else [],**extra),
            sources=([src] if src else []),baseline=prior)

    def add(self,rows):
        w=Workspace(self.repo)
        w.append(rows,expect=w.frame()["version"])
        self.assertEqual(w.seal()["state"],"sealed")
        return self.commit()

    def switch(self):
        self.git("switch","-qc",self.side,self.root)

    def compare(self,left,right):
        before=self.git("status","--porcelain")
        data=self.api.compare(self.repo,left,right)
        rev=self.api.compare(self.repo,right,left)
        self.assertEqual(before,self.git("status","--porcelain"))
        for part in ("independent","conflicts","proposals","uncertain","evidence","materials"):
            self.assertEqual(data[part],rev[part],part)
        return data

    def test_T01_nonoverlap_and_same_value_preserve_provenance(self):
        left=self.add([self.rule("web","7"),self.rule("desk","9","desktop")])
        self.switch()
        right=self.add([self.rule("phone","14","mobile"),self.rule("desk2","9","desktop")])
        result=self.compare(left,right)
        self.assertFalse(result["conflicts"] or result["uncertain"])
        self.assertEqual({p["scope"]:sorted((x["op_id"],x["value"][0]) for x in p["claims"])
                          for p in result["independent"]},
                         {"web":[("web","7")],"mobile":[("phone","14")],
                          "desktop":[("desk","9"),("desk2","9")]})
        self.assertTrue(all(p["before"]==["30"] for p in result["independent"]))

    def test_T02_distinct_files_text_merge_clean_business_values_compete(self):
        def branch(path,op,days):
            self.put(path,"eligible "+days+"\n")
            commit=self.commit()
            src=dict(commit=commit,path=path,version=self.git("rev-parse","HEAD:"+path),start=1,end=1)
            return self.add([self.rule(op,days,src=src)])
        left=branch("requirements.md","opt1","7")
        self.switch()
        right=branch("guide.md","opt2","14")
        result=self.compare(left,right)
        row,=result["conflicts"]
        self.assertFalse(result["independent"])
        self.assertEqual((row["id"],row["scope"],row["field"],row["before"]),("R07","web","rules",["30"]))
        self.assertEqual({(x["value"][0],x["sources"][0]["path"]) for x in row["claims"]},
                         {("7","requirements.md"),("14","guide.md")})
        self.assertIn(row["key"],result["blocking"])
        self.assertTrue(all(x["origins"] for x in row["claims"]))
        self.assertTrue(self.git("merge-tree","--write-tree",left,right))
        self.assertEqual(self.cli("compare-branches","--left",left,"--right",right),result)

    def test_T03_old_evidence_and_proposals_stay_out_of_confirmed_claims(self):
        left=self.add([self.rule("web","7")])
        self.switch()
        p=event("idea","proposal",dict(id="R07",scope="web",target="days",
                 status="proposed",after=dict(rules=["14"])))
        old=event("old","evidence",dict(status="verified",revision="base",proof="30"),refs=["base"])
        right=self.add([p,old])
        result=self.compare(left,right)
        choice,=result["independent"]
        self.assertEqual([x["op_id"] for x in choice["claims"]],["web"])
        self.assertEqual(choice["claims"][0]["evidence"],[])
        self.assertIn("idea",result["proposals"])
        self.assertEqual(result["evidence"]["old"]["content"]["revision"],"base")
        self.assertFalse(result["conflicts"])

    def test_T04_split_partial_intersection_and_stop_on_unknown(self):
        left=self.add([self.rule("a","7",["web","desktop"])])
        self.switch()
        right=self.add([self.rule("b","14",["web","mobile"]),self.rule("c","8","unknown")])
        result=self.compare(left,right)
        self.assertEqual({i["scope"] for i in result["independent"]},{"desktop","mobile"})
        self.assertEqual([i["scope"] for i in result["conflicts"]],["web"])
        self.assertTrue(any(x["op_id"]=="c" and x["unknown"] for x in result["uncertain"]))
        self.assertGreaterEqual(len(result["blocking"]),2)
        self.assertTrue(result["uncertain"][0]["origins"])

    def test_T04_distinct_fields_and_global_exception(self):
        left=self.add([self.rule("all","7","project"),self.rule("except","6","web",prior="all")])
        self.switch()
        right=self.add([self.rule("other","30","web",criteria=["clear"])])
        result=self.compare(left,right)
        self.assertFalse(result["conflicts"])
        self.assertEqual({(p["field"],p["scope"]) for p in result["independent"]},
                         {("rules","project"),("rules","web"),("criteria","web")})
        whole=next(p for p in result["independent"] if p["scope"]=="project")
        self.assertEqual(whole["except_scopes"],["web"])

    def test_T02_same_local_name_in_two_requirements_is_not_a_shared_fact(self):
        base=self.rule("r8","30","project",prior=None)
        base["content"]["id"]="R08"
        self.root=self.add([base])
        other=self.rule("first","7",prior="r8")
        other["content"]["id"]="R08"
        left=self.add([other,self.rule("web","7")])
        self.switch()
        pending=event("different","proposal",dict(id="R08",target="days",scope="web",
                      status="proposed",after=dict(rules=["14"])))
        right=self.add([self.rule("alternative","14"),pending])
        result=self.compare(left,right)
        self.assertEqual([r["id"] for r in result["conflicts"]],["R07"])
        self.assertEqual([r["id"] for r in result["independent"]],["R08"])
        self.assertFalse(result["uncertain"])
        self.assertIn("different",result["proposals"])

    def test_T04_a_record_free_material_remains_an_independent_block(self):
        left=self.add([self.rule("web","7")])
        self.switch()
        self.put("new-notes.md","operator exception\n")
        result=self.compare(left,self.commit())
        self.assertEqual(result["materials"][0]["new"]["path"],"new-notes.md")
        self.assertIn(result["materials"][0]["key"],result["blocking"])
        self.assertEqual(len(result["independent"]),1)

    def test_T04_retirement_competes_with_an_edit_to_another_field(self):
        stop=self.rule("end","30")
        stop["content"]["status"]="retired"
        left=self.add([stop])
        self.switch()
        right=self.add([self.rule("edit","30",exceptions=["manual"])])
        row,=self.compare(left,right)["conflicts"]
        self.assertEqual({c["status"] for c in row["claims"]},{"retired","confirmed"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
