"""Additional boundary checks for an isolated same-path update."""

from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

contract = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tdd/M5-09.py"))
from loreactor.check import index_entries
from loreactor.errors import LoreactorError
from loreactor.restore import inspect_ref
from loreactor.update_review import admission
from loreactor.tree_bindings import _source
from loreactor.workspace import Workspace


class UpdateBounds(unittest.TestCase):
    def begin(self):
        self.trial = contract["Update"]()
        self.addCleanup(self.trial.doCleanups)
        return self.trial.begin()

    def test_only_the_reviewed_path_and_an_independent_batch(self):
        c = self.begin()
        self.trial.review()
        batch = c.seal()
        c.inspect(*batch)
        c.stage("tools/unwatched.py","pass\n")
        self.assertTrue(self.trial.blocked(*batch))
        c.git("restore","--staged","--","tools/unwatched.py")
        tip = c.commit_checked(batch)
        rows = inspect_ref(tip,c.repo)["operations"]
        parent = self.trial.parent
        def check(data,parents):
            return admission(c.repo,parents,index_entries(c.repo),data)
        self.assertEqual(check(rows,[parent])["parent"],parent)
        with self.assertRaisesRegex(LoreactorError,"UPDATE_REVIEW_REQUIRED"):
            check(rows,[parent,c.start])
        for key,value in (("refs",[]),("head",c.start)):
            changed = deepcopy(rows)
            changed["update"][key] = value
            with self.subTest(key=key),self.assertRaises(LoreactorError):
                check(changed,[parent])
        changed = dict(rows,extra=dict(rows["update"],kind="note",op_id="extra"))
        with self.assertRaisesRegex(LoreactorError,"UPDATE_NOT_ISOLATED"):
            check(changed,[parent])

    def test_team_cannot_publish_pending_replacement(self):
        c = self.begin()
        self.trial.review()
        tip = c.commit_checked(c.seal())
        dest = c.repo/".git/loreactor/checks.json"
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(json.dumps(dict(schema="cross/1",parent="refs/heads/"+c.branch,
                                   repository="offline/update",checks=[])))
        rejection = c.read("team-view","--ref",tip,"--publish",error="TEAM_RECORDS_INVALID")
        self.assertIn("UPDATE_REVIEW_REQUIRED",[p["code"] for p in rejection["problems"]])
        self.assertFalse(c.read("query","snapshot","--ref",tip)["healthy"])

    def test_original_unknown_scope_is_retained_but_reviewed_historical_uses_can_close(self):
        # Code is recorded after development. Both source uses share the same fixed intake base.
        trial = contract["Update"]()
        self.addCleanup(trial.doCleanups)
        c = contract["fixture"]["Contract"]()
        c.setUp()
        self.addCleanup(c.doCleanups)
        trial.c,trial.path = c,"tools/sample.py"
        work = Workspace(c.repo)
        versions = []
        for n in (1,2):
            oid = c.stage(trial.path,f"DAYS = {n}\n")
            c.commit_checked(())
            if n==2:
                c.cli("work","collect",data=dict(op="second",origin="repo",locator=trial.path,
                    purpose="reference",context="post development",at=contract["AT"],
                    requirements=["R51"],version=oid,prior=versions[0],expect=work.frame()["version"]))
            trial.analyze(c.start,"v"+str(n))
            capture, = [item for item in c.read("legacy","scan",c.start)["items"]
                        if item["new"]["path"]==trial.path]
            self.assertFalse(capture["blocking"])
            versions.append(capture["use"])
        self.assertEqual(versions[1],"second")
        assessment = c.cli("work","assess",data=dict(op="impact",id="R51",scope="review-window",
                    reason="Keep first observations only in history",before=versions[0],
                    after=versions[1],expect=work.frame()["version"]))
        self.assertEqual(len(assessment["checks"]),3)
        self.assertEqual([v["code"] for v in assessment["impact_gaps"]],["UNKNOWN_SCOPE"]*3)
        def source(rows):
            _source(c.repo,rows,"second",rows["second"])
        for i,check in enumerate(assessment["checks"]):
            with self.assertRaisesRegex(LoreactorError,"SOURCE_REVIEW_REQUIRED"):
                source(work.frame()["operations"])
            c.cli("work","resolve",data=dict(op=f"close-{i}",check=check["ref"],scope=check["scope"],
                  version=check["version"],decision="invalidate",actor="reviewer",
                  proof="The old sample no longer describes this version",expect=work.frame()["version"]))
        rows = work.frame()["operations"]
        try:
            source(rows)
        except LoreactorError as error:
            self.assertEqual(error.code,"SOURCE_REVIEW_REQUIRED")
            self.fail("SOURCE_REVIEW_REQUIRED persists after all three historical uses were invalidated")
        self.assertEqual(rows["impact"]["content"]["gaps"],assessment["impact_gaps"])
        for field,value in (("decision","reuse"),("scope","different"),("reviewed_version","old")):
            changed = deepcopy(rows)
            changed["close-2"]["content"][field]=value
            with self.subTest(field=field),self.assertRaisesRegex(LoreactorError,"SOURCE_REVIEW_REQUIRED"):
                source(changed)
        damaged = deepcopy(rows)
        damaged["impact"]["content"]["gaps"][0]["code"] = "MISSING_SOURCE"
        with self.assertRaisesRegex(LoreactorError,"SOURCE_REVIEW_REQUIRED"):
            source(damaged)
        missing = deepcopy(rows)
        missing["impact"]["content"]["gaps"].pop()
        missing["impact"]["content"]["checks"].pop()
        with self.assertRaisesRegex(LoreactorError,"SOURCE_REVIEW_REQUIRED"):
            source(missing)
        final = c.commit_checked(c.seal())
        self.assertTrue(c.read("query","snapshot","--ref",final)["healthy"])

    def test_no_admission_for_material_that_cannot_be_repinned_as_text(self):
        c = self.begin()
        for raw in (b"",b"\x00not text"):
            new = c.stage(self.trial.path,raw)
            data = dict(self.trial.request,after=new)
            c.cli("work","review-update",data=data,error="UNSUPPORTED_UPDATE")
        self.assertEqual(c.read("work","resume")["version"],self.trial.request["expect"])

    def test_old_review_must_exist_in_the_committed_parent(self):
        c = self.begin()
        c.git("restore","--staged","--worktree","--",self.trial.path)
        path = "tools/also.py"
        before = c.stage(path,"a = 1\n")
        c.inspect()
        c.git("commit","-qm","test-add unregistered code outside document scope")
        after = c.stage(path,"a = 2\n")
        request = dict(self.trial.request,path=path,before=before,after=after,
                       parent=c.git("rev-parse","HEAD"),expect=c.read("work","resume")["version"])
        c.cli("work","review-update",data=request,error="UNREVIEWED_PARENT_MATERIAL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
