"""M4-09 offline behavior checks."""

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
from datetime import datetime,timezone
from loreactor.ci import check_commit
from loreactor.resolution import notice,decide,review


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.cross")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.cross":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.home=self.repo/".git/loreactor"
        self.home.mkdir()
        self.keys=dict(repository="fixture/shared",name="knowledge")
        items=[]
        for key,owner,scope in [("web","R07","web"),("mobile","R07","mobile"),("other","R08","web")]:
            items.append(event(key,"revision",dict(id=owner,target="days",scope=scope,rules=["7"],
                         status="confirmed",criteria=["visible"],supersedes=[])))
        self.work.append(items,expect=self.work.frame()["version"])
        self.work.seal()
        self.base_sha=self.commit()
        self.old=self.base/"earlier"
        self.git("worktree","add","-qb",self.branch_name("earlier"),str(self.old))
        self.result=check_commit(self.repo,commit=self.base_sha,**self.keys,watch=["docs"])
        self.assertEqual(self.result["status"],"passed")
        self.check=dict(name="knowledge",rule=self.result["rule"],max_age=300)
        self.configure(self.check)

    def configure(self,*checks,parent=None):
        cfg=dict(schema="cross/1",parent=parent or "refs/heads/"+self.branch,
                 repository=self.keys["repository"],checks=checks)
        (self.home/"checks.json").write_text(json.dumps(cfg))

    def observation(self,status,report=None,**change):
        result=dict(self.keys,project=self.result["project"],commit=self.base_sha,rule=self.result["rule"],
                    run="offline/1",observed_at=datetime.now(timezone.utc).isoformat(),status=status)
        if report is not None:
            result["report"]=report
        return dict(result,**change)

    def serve(self,*records):
        (self.home/"status.json").write_text(json.dumps(dict(schema="observations/1",runs=records)))

    def query(self,rid="R07",scope="web",repo=None):
        return self.api.inspect(repo or self.old,rid,scope)

    def allowed(self,answer,value):
        for verb in ("implement","accept","publish"):
            self.assertIs(answer["allowed"][verb],value,answer)
        for verb in ("read","supplement","review"):
            self.assertIs(answer["allowed"][verb],True,answer)

    def test_T01_waiting_failure_and_recheck_read_live_state(self):
        shared=self.git("rev-parse","HEAD")
        for status in ("pending","failed","cancelled","unavailable"):
            self.serve(self.observation(status))
            check=self.query()
            self.allowed(check,False)
            self.assertEqual(check["cross"]["commit"],self.base_sha)
            self.assertIn(status,json.dumps(check["reasons"]))
            self.allowed(self.cli("query","eligibility","R07","--scope","web",repo=self.old),False)
        self.serve(self.observation("passed",self.result))
        self.allowed(self.cli("cross-check","R07","--scope","web",repo=self.old),True)
        self.assertEqual(shared,self.git("rev-parse","HEAD"))
        self.assertEqual(shared,self.git("rev-parse","HEAD",repo=self.old))
        self.assertFalse((self.old/".loreactor/local").exists())

    def test_T02_a_later_success_another_project_wrong_rule_and_expiry_cannot_substitute(self):
        self.put("feature.py","pass")
        latest=self.commit()
        now=check_commit(self.repo,commit=latest,**self.keys,watch=["docs"])
        self.serve(self.observation("passed",now,commit=latest))
        self.allowed(self.query(repo=self.repo),True)
        self.allowed(self.query(),False)
        for diff in (dict(project="0"*64),dict(repository="elsewhere"),dict(rule="old"),
                     dict(name="other"),dict(observed_at="2001-01-01T00:00:00Z"),dict(commit=latest),
                     dict(observed_at="2101-01-01T00:00:00Z")):
            self.serve(self.observation("passed",self.result,**diff))
            self.allowed(self.query(),False)
        good=self.observation("passed",self.result)
        for runs in ([good,self.observation("pending")],[self.observation("passed")],
                     [self.observation("passed",now)],[dict(good,report=dict(self.result,scope="web"))]):
            self.serve(*runs)
            self.allowed(self.query(),False)
        self.serve(good,self.observation("passed",now,commit=latest))
        self.allowed(self.query(),True)
        self.put("local.py","pass\n")
        self.commit()
        self.assertEqual(self.query()["cross"]["commit"],self.base_sha)

    def test_T03_no_ci_reads_new_parent_markers_and_recovers_only_one_area(self):
        self.configure()
        self.allowed(self.query(),True)
        def call(fn,**fields):
            return fn(self.work,dict(actor="fixture",at=datetime.now(timezone.utc).isoformat(),
                                     expect=self.work.frame()["version"],**fields))
        pairs={}
        for area in ("web","mobile"):
            pairs[area]=call(notice,kind="unknown",scope=area,check="gate",id="R07",target="days",
                             version=self.base_sha,proof="unknown state")["ref"]
        self.work.seal()
        added=self.commit()
        self.allowed(self.query(),False)
        self.allowed(self.query(scope="mobile"),False)
        self.allowed(self.query("R08"),True)
        params=dict(ref=pairs["web"],scope="web",version=self.base_sha)
        vote=call(decide,**params,role="human",choices=dict(action="recheck"),reply="review web",
                  evidence="offline proof")
        call(review,**params,decision=vote["decision"],proof="checked")
        self.work.seal()
        self.allowed(self.query(),False)
        after=self.commit()
        page=self.query()
        self.assertEqual((page["cross"]["tip"],page["cross"]["commit"]),(after,self.base_sha))
        self.allowed(page,True)
        self.allowed(self.query(scope="mobile"),False)
        self.assertEqual(self.git("rev-parse","HEAD",repo=self.old),self.base_sha)
        self.assertNotEqual(added,after)

    def test_T04_required_offline_unknown_and_explicit_independence(self):
        self.allowed(self.query(),False)
        self.allowed(self.query("R08"),False)
        self.configure(dict(self.check,targets=[dict(id="R07",scope="web")]))
        self.allowed(self.query(),False)
        self.allowed(self.query("R08"),True)
        self.allowed(self.query(scope="mobile"),True)
        self.allowed(self.query(scope="*"),False)
        self.configure(dict(self.check,targets=[dict(id="R07",scope="?")]))
        self.allowed(self.query(),False)
        self.configure()
        self.allowed(self.query(),True)
        self.configure(parent="refs/heads/missing")
        self.allowed(self.query(),False)
        (self.home/"checks.json").write_text("garbage")
        self.allowed(self.query(),False)

    def test_T01_objective_acceptance_rechecks_even_without_a_report_or_explicit_policy(self):
        from loreactor.outcomes import criterion,outcome
        w=Workspace(self.old)
        now=datetime.now(timezone.utc).isoformat()
        criterion(w,dict(op="rule",expect=w.frame()["version"],mode="objective",actor="reviewer",
                  basis="agreed",at=now,id="R07",scope="web",revision="web",criterion="visible",expected=7))
        def finish():
            return outcome(w,dict(op="result",expect=w.frame()["version"],rule="rule",actor="fixture",
                         role="tool",at=now,product=self.base_sha,environment="offline",actual=7,
                         proof="screen",observed="7"))
        self.serve(self.observation("failed"))
        with self.assertRaises(LoreactorError) as raised:
            finish()
        self.assertEqual(raised.exception.code,"ACTION_RESTRICTED")
        self.assertNotIn("result",w.frame()["operations"])
        self.serve(self.observation("passed",self.result))
        self.assertEqual(finish()["status"],"passed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
