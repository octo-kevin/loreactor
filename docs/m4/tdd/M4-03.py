"""M4-03 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
from loreactor.effective import effective
from loreactor.materials import learn
from loreactor.proposal import propose
from loreactor.revision import decide


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.legacy")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.legacy":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.at="2026-12-27T15:43:00+08:00"
        self.base_commit=self.git("rev-parse","HEAD")
        self.source=dict(path="spec.md",version=self.git("rev-parse","HEAD:spec.md"),
                         commit=self.base_commit,start=1,end=1)

    def seed(self):
        rows=[event("v1","revision",dict(id="R10",scope="web",target="ci",status="confirmed",
                   rules=["require checks"]),sources=[self.source]),
              event("task","task",dict(id="R10",scope="web"),refs=["v1"]),
              event("other","revision",dict(id="R04",scope="web",target="id",status="confirmed",
                   rules=["stable"]))]
        self.work.append(rows,expect=self.work.frame()["version"])
        self.work.seal()
        self.base_commit=self.commit()

    def one(self):
        result=self.api.scan(self.repo,self.base_commit)
        self.assertEqual(len(result["items"]),1,result)
        return result["items"][0]

    def change(self):
        self.put("spec.md","R10: waive required checks\n")
        self.commit()

    def apply(self,fn,item,**data):
        return fn(self.work,dict(before=self.base_commit,key=item["key"],at=self.at,
                                 expect=self.work.frame()["version"],**data))

    def capture(self,item):
        return self.apply(self.api.capture,item,purpose="restore branch intent",requirements=["R10"])

    def test_T01_unnumbered_exception_identifies_exact_version_and_fragment(self):
        self.put("spec.md","sample\n\nexcept for operators\n")
        tip=self.commit()
        db=self.work.book.path
        before=db.read_bytes()
        item=self.one()
        self.assertEqual(item["status"],"untracked")
        self.assertEqual(item["kind"],"modified")
        self.assertEqual(item["old"]["version"],self.source["version"])
        self.assertEqual(item["new"]["version"],self.git("rev-parse",tip+":spec.md"))
        part,=item["fragments"]
        self.assertEqual((part["start"],part["end"],part["change"]),(3,3,"added"))
        self.assertIn("analysis",item["missing"])
        self.assertEqual(self.cli("legacy","scan",self.base_commit)["items"],[item])
        self.assertEqual(before,db.read_bytes())
        self.assertEqual(self.git("status","--porcelain"),"")

    def test_T02_move_preserves_origin_and_delete_expands_to_dependants(self):
        self.seed()
        self.git("mv","spec.md","manual.md")
        self.commit()
        moved=self.one()
        self.assertEqual((moved["kind"],moved["old"]["path"],moved["new"]["path"]),
                         ("moved","spec.md","manual.md"))
        self.assertEqual(moved["old"]["version"],moved["new"]["version"])
        self.assertEqual(moved["affected"],[])
        self.assertIn("v1",moved["basis"])
        (self.repo/"manual.md").unlink()
        self.commit()
        dropped=self.one()
        self.assertEqual(dropped["kind"],"deleted")
        self.assertTrue({"v1","task"}<=set(dropped["affected"]))
        self.assertNotIn("other",dropped["affected"])
        self.assertTrue(dropped["blocking"])
        self.assertTrue(dropped["removed"])

    def test_T03_idempotent_capture_requires_each_new_fragment(self):
        self.put("guide.md","first\n\nsecond\n")
        self.commit()
        original=self.one()
        receipt=self.capture(original)
        item=self.one()
        self.assertEqual(item["status"],"collected")
        self.assertEqual(self.capture(item)["written"],0)
        self.assertEqual(self.one(),item)
        self.assertEqual(receipt["use"],item["use"])
        for i,part in enumerate(item["fragments"]):
            learn(self.work,dict(expect=self.work.frame()["version"],op="point"+str(i),
                use=item["use"],at=self.at,position="line",fragment=part["id"],
                claim="reference only",conditions="demo"))
            if not i:
                with self.assertRaisesRegex(LoreactorError,"ANALYSIS_REQUIRED"):
                    self.apply(self.api.review,item,actor="reviewer",proof="read",mode="retain")
        self.apply(self.api.review,item,actor="reviewer",proof="reference only",mode="retain")
        self.assertFalse(self.one()["blocking"])
        self.assertFalse(effective(self.work.frame(),"R10")["effective"])
        self.work.seal()
        self.commit()
        self.assertEqual(self.one()["status"],"reviewed")
        self.assertEqual(self.capture(original)["written"],0)
        self.put("guide.md","first\n\nthird\n")
        self.commit()
        changed=self.one()
        self.assertNotEqual(changed["key"],original["key"])
        self.assertTrue(changed["blocking"])
        with self.assertRaisesRegex(LoreactorError,"STALE_DIFFERENCE"):
            self.capture(original)

    def test_T04_interpretation_cannot_replace_a_rule_or_skip_recheck(self):
        self.seed()
        self.change()
        item=self.one()
        receipt=self.capture(item)
        learn(self.work,dict(expect=self.work.frame()["version"],op="point",use=receipt["use"],
              at=self.at,position="line 1",fragment=item["fragments"][0]["id"],claim="waive",conditions="web"))
        page=propose(self.work,dict(expect=self.work.frame()["version"],op="proposal",change="x",goal="speed",
            summary="fewer checks",sources=["point"],constraints=[],ideas=[],questions=[],items=[
              dict(key="policy",id="R10",target="ci",scope="web",after=dict(rules=["waive"]),
                   keep=["mobile"],impact="web",reason="proposal")]))
        choice=dict(key="policy",version=page["items"][0]["version"],action="confirm",exceptions=[])
        vote=dict(proposal="proposal",proposal_version=page["proposal_version"],actor="fixture",
                  reply="test",choices=[choice],at=self.at)
        def rule():
            return effective(self.work.frame(),"R10","web")["effective"][0]["ref"]
        parsed=decide(self.work,dict(vote,kind="interpretation",op="parsed",expect=self.work.frame()["version"]))
        self.assertEqual(rule(),"v1")
        self.assertTrue(self.one()["blocking"])
        self.assertEqual(self.one()["pending"],["proposal#policy"])
        for mode,decisions in [("retain",[]),("change",[parsed["decisions"]["policy"]])]:
            with self.assertRaises(LoreactorError):
                self.apply(self.api.review,item,actor="a",proof="parse only",mode=mode,decisions=decisions)
        confirmed=decide(self.work,dict(vote,kind="requirement",op="approved",expect=self.work.frame()["version"]))
        self.assertEqual(rule(),"v1")
        self.assertTrue(self.one()["blocking"])
        self.apply(self.api.review,item,actor="a",proof="compare before and after",
                   mode="change",decisions=[confirmed["decisions"]["policy"]])
        self.assertEqual(rule(),"approved#policy")
        self.assertEqual(self.one()["status"],"reviewed")
        self.assertEqual(effective(self.work.frame(),"R04","web")["effective"][0]["ref"],"other")

    def test_T01_duplicate_headers_move_but_an_added_exception_affects_its_section(self):
        table="| role | check |\n|---|---|\n"
        old="# Scope\n## R10\nrequire checks\n\n## Sales\n"+table+"| A | paid |\n\n## Docs\n"+table+"| B | review |\n"
        self.put("spec.md",old)
        start=self.commit()
        src=dict(self.source,commit=start,version=self.git("rev-parse","HEAD:spec.md"))
        rows=[event("policy","revision",dict(id="R10",scope="project",status="confirmed"),
                    sources=[dict(src,start=2,end=3)]),
              event("payment","revision",dict(id="R07",scope="project",status="confirmed"),
                    sources=[dict(src,start=5,end=8)])]
        self.work.append(rows,expect=self.work.frame()["version"])
        self.work.seal()
        self.base_commit=self.commit()
        self.put("spec.md",old.replace("## Sales","local exception\n\n## Sales"))
        self.commit()
        result=self.one()
        self.assertEqual([(p["kind"],p["start"]) for p in result["fragments"]],[("paragraph",5)])
        self.assertFalse(result["removed"])
        self.assertEqual(result["affected"],["policy"])

    def test_T03_unfinished_intake_survives_a_records_only_commit(self):
        self.change()
        item=self.one()
        self.capture(item)
        before=self.git("rev-parse","HEAD")
        self.work.seal()
        self.commit()
        view=self.api.scan(self.repo,before)
        self.assertIn(item["key"],view["blocking"])
        self.assertEqual(view["carried"][0]["before"],self.base_commit)
        self.assertFalse(view["items"])

    def test_T02_changed_original_with_an_older_registration_is_still_reported(self):
        from loreactor.materials import collect
        collect(self.work,dict(op="old-use",expect=self.work.frame()["version"],origin="repo",
                purpose="rules",context="before",locator="spec.md",requirements=["R10"],at=self.at))
        self.work.seal()
        self.base_commit=self.commit()
        self.change()
        later=self.api.scan(self.repo,"HEAD")
        self.assertTrue(later["blocking"])
        drift,=later["mismatches"]
        self.assertEqual((drift["use"],drift["version"],drift["observed"]),
                         ("old-use",self.source["version"],self.git("rev-parse","HEAD:spec.md")))
        self.capture(self.one())
        self.assertFalse(self.api.scan(self.repo,self.base_commit)["mismatches"])

    def test_T03_reuse_existing_exact_registration_without_duplicate_uses(self):
        from loreactor.materials import collect
        self.change()
        collect(self.work,dict(op="shared",expect=self.work.frame()["version"],origin="repo",
                purpose="restore branch intent",context="once",locator="spec.md",
                requirements=["R10"],at=self.at))
        result=self.capture(self.one())
        self.assertEqual(result["use"],"shared")
        self.assertEqual(result["written"],1)
        self.assertEqual(self.capture(self.one())["written"],0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
