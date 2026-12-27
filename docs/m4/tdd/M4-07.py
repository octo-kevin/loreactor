"""M4-07 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
import json
from loreactor.batches import export, plan_batch
from loreactor.codec import canonical
from loreactor.resolution import notice, decide, review


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.staged")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.staged":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.root=self.git("rev-parse","HEAD")

    def put_events(self,*items,limit=100):
        self.work.append(items,expect=self.work.frame()["version"])
        return export(self.work.book,[i["op_id"] for i in items],max_lines=limit)

    def stage(self,plan):
        self.git("add","--",plan["manifest"],*[p["file"] for p in plan["parts"]])

    def inspect(self,*plans,**kw):
        return self.api.inspect_index(self.repo,base=self.root,batches=[p["batch"] for p in plans],**kw)

    @staticmethod
    def codes(result):
        return {p["code"] for group in ("tree_check","selection") for p in result[group]["problems"]}

    @staticmethod
    def entry(op,**content):
        return event(op,"note",dict(id="R01",scope="web",target="size",body="notes",**content))

    def rewrite(self,plan):
        changed=[r for r in self.work.book.all() if r["op_id"] in
                 {k for p in plan["parts"] for k in p["ops"]}]
        changed[0]["content"]["body"]="another value"
        altered,chunks=plan_batch(changed,plan["batch"],100,1024*1024)
        for part,raw in zip(altered["parts"],chunks):
            self.put(part["file"],raw)
        self.put(altered["manifest"],canonical(altered)+b"\n")
        self.stage(altered)

    def test_T01_partial_extra_and_replaced_content_are_listed_together(self):
        first=self.put_events(self.entry("A"),self.entry("B"),limit=1)
        other=self.put_events(self.entry("C"))
        altered=self.put_events(self.entry("D"))
        self.git("add","--",first["manifest"],first["parts"][0]["file"])
        self.stage(other)
        self.rewrite(altered)
        result=self.inspect(first,altered)
        self.assertFalse(result["passed"])
        self.assertTrue({"MISSING_PART","EXTRA_OPERATIONS","MISSING_OPERATIONS","CHANGED_OPERATIONS"}
                        <= self.codes(result),self.codes(result))
        for word in ("B","C","D",first["parts"][1]["file"],other["manifest"]):
            self.assertIn(word,json.dumps(result))
        self.assertEqual(result["selection"]["extra"],["C"])
        self.assertIn("B",result["selection"]["missing"])
        self.assertEqual(result["selection"]["changed"],["D"])
        error=self.cli("inspect-tree","--staged","--base",self.root,"--batch",first["batch"],
                       "--batch",altered["batch"],error="TREE_CHECK_FAILED")
        self.assertEqual(error["report"],result)

    def test_T02_partial_group_and_missing_reference_fail_until_fully_selected(self):
        group=["A","B"]
        first=self.entry("A",together=group)
        first.update(change_id="whole",refs=["B"])
        second=self.entry("B",together=group)
        second.update(change_id="whole")
        self.work.append([first,second],expect=self.work.frame()["version"])
        a=export(self.work.book,["A"])
        b=export(self.work.book,["B"])
        self.stage(a)
        self.assertTrue({"INCOMPLETE_GROUP","MISSING_REFERENCE"} <= self.codes(self.inspect(a)))
        self.assertIn("MISSING_OPERATIONS",self.codes(self.inspect(a,b)))
        self.stage(b)
        self.assertIn("EXTRA_OPERATIONS",self.codes(self.inspect(a)))
        self.assertTrue(self.inspect(a,b)["passed"])

    def test_T02_unstaged_restore_does_not_clear_an_indexed_check(self):
        rev=event("prior","revision",dict(id="R01",target="size",scope="project",status="confirmed",
                                          rules=["small"],supersedes=[]))
        base=self.put_events(rev)
        self.stage(base)
        commit=self.commit()
        now="2026-12-27T08:00:00+00:00"
        def write(verb,**body):
            return verb(self.work,dict(actor="fixture",expect=self.work.frame()["version"],at=now,**body))
        notices=[write(notice,id="R01",scope=s,target="size",version=commit,check="audit",
                       kind="unknown",proof="no response")["ref"] for s in ("web","mobile")]
        self.work.seal()
        unreviewed=self.commit()
        plans=[]
        for ref,scope in zip(notices,("web","mobile")):
            current=dict(ref=ref,version=commit,scope=scope)
            vote=write(decide,**current,role="human",choices={"action":"recheck"},
                       reply="offline exercise",evidence="sample")
            write(review,**current,decision=vote["decision"],proof="verified fixture")
            plan=export(self.work.book)
            plans.append(plan)
        def blocked():
            return {p["scope"] for p in self.inspect(*plans)["tree_check"]["problems"]
                    if p["code"]=="MERGE_REVIEW_REQUIRED"}
        self.assertEqual(blocked(),{"web","mobile"})
        self.stage(plans[0])
        self.assertEqual(blocked(),{"mobile"})
        self.stage(plans[1])
        result=self.inspect(*plans)
        self.assertTrue(result["passed"],result)
        self.assertEqual(unreviewed,self.git("rev-parse","HEAD"))

    def test_T03_read_only_with_two_unrelated_staged_paths_and_an_unselected_note(self):
        a=self.put_events(self.entry("use"))
        self.put_events(self.entry("hold"))
        self.stage(a)
        self.put("config.ini","debug=false")
        self.put("feature.py","pass\n")
        self.git("add","--","feature.py","config.ini")
        def before():
            return {path:path.read_bytes() for path in (self.repo/".git/index",self.work.book.path,
                    self.repo/".loreactor/local/pending.json")}
        old=before()
        result=self.inspect(a,watch=["docs"])
        self.assertTrue(result["passed"],result)
        self.assertEqual(before(),old)
        self.assertEqual(result["selection"]["selected"],["use"])
        self.assertEqual(self.git("diff","--cached","--name-only","--","config.ini","feature.py").splitlines(),
                         ["config.ini","feature.py"])
        self.git("commit","-qm","test-save inspected tree")
        peer=self.cli("inspect-tree","--ref","HEAD","--base",self.root,"--watch","docs")
        self.assertEqual(peer["tree_check"],result["tree_check"])
        self.assertNotIn("selection",peer)

    def test_T04_document_and_competing_heads_both_identified(self):
        def item(op,days,prior):
            return event(op,"revision",dict(id="R07",scope="web",target="period",status="confirmed",
                         rules=[days],supersedes=[prior] if prior else []),baseline=prior)
        a=self.put_events(item("root","30",None))
        self.stage(a)
        self.commit()
        pair=self.put_events(item("a","7","root"),item("b","14","root"))
        self.stage(pair)
        self.put("guide.md","new exception")
        self.git("add","--","guide.md")
        view=self.inspect(pair)
        self.assertTrue({"DISPUTE","UNREVIEWED_MATERIAL"} <= self.codes(view))
        dispute,=[p for p in view["tree_check"]["problems"] if p["code"]=="DISPUTE"]
        self.assertEqual((dispute["id"],dispute["scope"],dispute["target"],set(dispute["ops"])),
                         ("R07","web","period",{"a","b"}))
        self.assertEqual({s["op"] for s in dispute["locations"]},{"a","b"})
        self.assertIn("guide.md",json.dumps(view))

    def test_T04_original_and_historical_record_rewrites_and_private_state(self):
        old=self.put_events(self.entry("old"))
        self.stage(old)
        self.commit()
        self.rewrite(old)
        self.put("spec.md","silently revised\n")
        self.put(".loreactor/local/private","sensitive example")
        self.git("add","--","spec.md")
        self.git("add","-f","--",".loreactor/local/private")
        result=self.inspect()
        self.assertTrue({"SEALED_FILE_CHANGED","LOCAL_STATE_INCLUDED","UNREVIEWED_MATERIAL"}
                        <= self.codes(result),result)
        self.assertNotIn("sensitive example",json.dumps(result))

    def test_T02_production_decisions_and_outputs_must_cover_the_whole_set(self):
        from loreactor.proposal import propose
        from loreactor.revision import decide as confirm
        self.work.append([self.entry("original",status="pending")],expect=self.work.frame()["version"])
        items=[dict(key=area,id="R01",scope=area,target="period",after=dict(rules=["7"]),
                    keep=[],reason="same setting",impact=area,group="linked") for area in ("web","mobile")]
        page=propose(self.work,dict(op="p",expect=self.work.frame()["version"],change="both",items=items,
                    sources=["original"],summary="one decision",goal="joint",questions=[],ideas=[],constraints=[]))
        self.work.seal()
        self.commit()
        choices=[dict(key=r["key"],version=r["version"],action="confirm",exceptions=[]) for r in page["items"]]
        decision=confirm(self.work,dict(op="select",proposal="p",proposal_version=page["proposal_version"],
                         expect=self.work.frame()["version"],at="2026-12-27T07:00:00Z",kind="requirement",
                         actor="fixture",reply="both",choices=choices))
        votes,changes=decision["decisions"],decision["revisions"]
        first=export(self.work.book,[votes["web"],changes["web"]])
        self.stage(first)
        self.assertIn("INCOMPLETE_GROUP",self.codes(self.inspect(first)))
        second=export(self.work.book,[votes["mobile"]])
        self.stage(second)
        self.assertIn("MISSING_REVISION",self.codes(self.inspect(first,second)))
        end=export(self.work.book,[changes["mobile"]])
        self.stage(end)
        self.assertTrue(self.inspect(first,second,end)["passed"])

    def test_T04_attachment_must_be_a_bound_and_retrievable_resource(self):
        self.put("guide.md","different rules")
        self.git("add","--","guide.md")
        sham=event("not-bound","attachment",dict(path="guide.md",version_id=self.git("rev-parse",":guide.md"),
                   uses=["unknown-task"],bindings={"unknown-task":"other"}))
        batch=self.put_events(sham)
        self.stage(batch)
        self.assertIn("INVALID_ATTACHMENT",self.codes(self.inspect(batch)))

    def test_T04_implied_decision_reference_cannot_disappear(self):
        rule=event("gap","revision",dict(id="R01",target="period",scope="web",decision="absent",
                   supersedes=[],rules=["29 days"],status="confirmed"))
        batch=self.put_events(rule)
        self.stage(batch)
        self.assertIn("INVALID_DECISION",self.codes(self.inspect(batch)))

    def test_T04_registration_is_not_review_of_an_existing_input_change(self):
        from loreactor.materials import collect
        def capture(op,**details):
            collect(self.work,dict(op=op,expect=self.work.frame()["version"],origin="repo",
                    locator="spec.md",purpose="reference",requirements=["R01"],context="offline",
                    at="2026-12-27T07:00:00Z",**details))
            p=export(self.work.book)
            self.stage(p)
            return self.api.inspect_index(self.repo,batches=[p["batch"]])
        self.assertTrue(capture("v1")["passed"])
        self.commit()
        self.put("spec.md","change a rule\n")
        self.commit()
        self.assertIn("SOURCE_REVIEW_REQUIRED",self.codes(capture("v2",prior="v1")))

    def test_T01_new_repository_must_stage_the_exact_project_identity(self):
        empty=self.base/"new"
        self.git("init","-q","-b",self.branch_name("empty"),str(empty))
        self.cli("project","init",repo=empty)
        work=Workspace(empty)
        work.append([self.entry("one")],expect=work.frame()["version"])
        plan=export(work.book)
        self.git("add","--",".loreactor/records",repo=empty)
        def view():
            return self.api.inspect_index(empty,batches=[plan["batch"]])
        self.assertIn("PROJECT_MARKER_CHANGED",self.codes(view()))
        marker=empty/".loreactor/project.json"
        original=marker.read_bytes()
        marker.write_bytes(canonical(dict(json.loads(original),id="0"*32))+b"\n")
        self.git("add","--",".loreactor/project.json",repo=empty)
        marker.write_bytes(original)
        self.assertIn("PROJECT_MARKER_CHANGED",self.codes(view()))
        self.git("add","--",".loreactor/project.json",repo=empty)
        self.assertTrue(view()["passed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
