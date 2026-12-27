"""M4-08 offline behavior checks."""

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
import subprocess
from unittest.mock import patch
from loreactor.tree_check import committed


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.ci")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.ci":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.work.append([self.rev("base","30")],expect=self.work.frame()["version"])
        self.work.seal()
        self.start=self.commit()
        self.opts=dict(repository="fixture/offline",name="knowledge",base=self.start,watch=["docs"])
        self.old=self.clean()

    def clean(self):
        self.put("index.py","pass\n")
        return self.commit()

    @staticmethod
    def rev(op,days,parent=None):
        return event(op,"revision",dict(id="R07",scope="web",target="period",status="confirmed",
                     rules=[days],supersedes=[parent] if parent else []),baseline=parent)

    def check(self,ref,**updates):
        return self.api.check_commit(self.repo,commit=ref,**dict(self.opts,**updates))

    def command(self,ref,expected=0,repo=None):
        args=["--commit",ref,"--repository",self.opts["repository"],"--name","knowledge",
              "--base",self.start,"--watch","docs"]
        r=subprocess.run([sys.executable,"-P","-B","-S","-m","loreactor.ci",*args],
                         cwd=repo or self.repo,env=self.env,capture_output=True,text=True)
        self.assertEqual(r.returncode,expected,r.stderr+r.stdout[:300])
        return json.loads(r.stdout)

    def test_T01_pinned_commit_survives_branch_movement_and_binds_policy(self):
        self.put("docs/moved.md","new scope")
        tip=self.commit()
        old=self.command(self.old)
        self.assertEqual(old,self.check(self.old))
        self.assertEqual((old["status"],old["repository"],old["commit"],old["scope"]),
                         ("passed","fixture/offline",self.old,"*"))
        self.assertEqual(old["tree_check"]["tree"],self.git("rev-parse",self.old+"^{tree}"))
        self.assertEqual(old["tree_check"],committed(self.repo,self.old,base=self.start,watch=["docs"]))
        self.assertIn(self.old,old["reproduce"])
        self.assertNotEqual(self.check(self.old,watch=["guide"])["rule"],old["rule"])
        self.assertNotEqual(self.check(self.old,base=None)["rule"],old["rule"])
        self.assertNotEqual(self.check(tip)["status"],"passed")
        self.assertEqual(self.command("HEAD",2)["status"],"unavailable")
        self.assertEqual(self.command(self.old[:12],2)["status"],"unavailable")

    def test_T02_report_dispute_and_document_and_both_origins(self):
        self.work.append([self.rev("a","7","base"),self.rev("b","14","base")],
                         expect=self.work.frame()["version"])
        self.work.seal()
        self.put("docs/exception.md","did not enter the analysis")
        bad=self.commit()
        result=self.command(bad,1)
        self.assertEqual(result["status"],"failed")
        problems=result["problems"]
        d,=[p for p in problems if p["code"]=="DISPUTE"]
        self.assertEqual((d["id"],d["target"],d["scope"]),("R07","period","web"))
        self.assertEqual(set(d["ops"]),{"a","b"})
        self.assertEqual({p["op"] for p in d["locations"]},{"a","b"})
        self.assertTrue(any(p.get("path")=="docs/exception.md" for p in problems))
        self.assertEqual(result["tree_check"],committed(self.repo,bad,base=self.start,watch=["docs"]))

    def test_T03_missing_history_corrupt_result_and_execution_error_fail_closed(self):
        passed=self.command(self.old)
        self.put(".loreactor/local/check.json",json.dumps(passed))
        self.assertEqual(self.command("0"*len(self.old),2)["status"],"unavailable")
        shallow=self.base/"shallow"
        self.git("clone","-q","--depth=1",self.repo.as_uri(),str(shallow))
        self.assertEqual(self.command(self.old,2,shallow)["problems"][0]["code"],"SHALLOW_HISTORY")
        with patch.object(self.api,"committed",side_effect=OSError("private detail")):
            result=self.check(self.old)
        self.assertEqual(result["status"],"unavailable")
        self.assertNotIn("private detail",json.dumps(result))
        with patch.object(self.api,"committed",return_value=dict(passed=True)):
            self.assertEqual(self.check(self.old)["status"],"unavailable")
        self.assertTrue(self.api.valid(passed))
        self.assertFalse(self.api.valid(dict(passed,commit=self.start)))
        self.assertFalse(self.api.valid(dict(passed,tree_check=None)))
        self.assertFalse(self.api.valid(dict(passed,rule="old")))

    def test_T03_incomplete_evidence_and_unmanaged_repository(self):
        root=self.git("rev-list","--max-parents=0","HEAD")
        self.assertNotEqual(self.check(root,base=None)["status"],"passed")
        self.work.append([event("proof","note",dict(status="draft",body="unfinished"))],
                         expect=self.work.frame()["version"])
        self.work.seal()
        self.git("add","--",".loreactor/records")
        new=self.git("diff","--cached","--name-only").splitlines()
        for name in new:
            if name.endswith(".jsonl"):
                (self.repo/name).unlink()
        r=self.command(self.commit(),1)
        self.assertTrue(any(p["code"]=="MISSING_PART" for p in r["problems"]))

    def test_T04_only_recorded_correction_clears_failure(self):
        self.put("docs/new.md","unregistered")
        bad=self.commit()
        before=self.command(bad,1)
        self.put(".loreactor/local/check.json",json.dumps(self.command(self.old)))
        from loreactor.materials import collect
        collect(self.work,dict(op="new-input",expect=self.work.frame()["version"],origin="repo",
                locator="docs/new.md",purpose="reference",requirements=["R07"],context="offline",
                at="2026-12-27T07:00:00Z"))
        self.work.seal()
        self.git("add","--",".loreactor/records")
        self.assertEqual(self.command(bad,1),before)
        fixed=self.commit()
        final=self.command(fixed)
        self.assertEqual((final["status"],final["commit"]),("passed",fixed))
        self.assertEqual(final["rule"],before["rule"])
        self.assertTrue(self.api.valid(before))
        self.assertTrue(self.api.valid(final))
        self.assertEqual(self.command(bad,1),before)

    def test_T03_project_marker_loss_cannot_be_hidden_by_a_later_commit(self):
        from loreactor.identity import PROJECT, FORMAT, SCHEMA
        self.put(PROJECT,json.dumps(dict(schema=FORMAT,id="a"*32,records=SCHEMA)))
        with_marker=self.commit()
        self.assertEqual(self.command(with_marker)["status"],"passed")
        (self.repo/PROJECT).unlink()
        removed=self.commit()
        self.assertEqual(self.command(removed,1)["status"],"failed")
        self.put("index.py","print(1)\n")
        later=self.commit()
        self.assertIn("PROJECT_MARKER_CHANGED",[p["code"] for p in self.command(later,1)["problems"]])
        self.git("restore","--source",with_marker,"--",PROJECT)
        self.command(self.commit())

    def test_T04_immediate_recovery_requires_the_exact_original(self):
        path=next((self.repo/".loreactor/records").rglob("*.jsonl"))
        relative=str(path.relative_to(self.repo))
        path.unlink()
        lost=self.commit()
        self.command(lost,1)
        self.git("restore","--source",self.start,"--",relative)
        fixed=self.commit()
        self.assertEqual(self.command(fixed)["status"],"passed")
        self.assertEqual(self.command(lost,1)["status"],"failed")

    def test_T03_invalid_report_with_new_digest_and_interrupted_checker(self):
        from loreactor.codec import digest
        good=self.check(self.old)
        for override in (dict(parents=[]),dict(base=None),dict(tree="bad"),dict(parents=[self.old])):
            changed=dict(good,tree_check=dict(good["tree_check"],**override))
            changed.pop("digest")
            self.assertFalse(self.api.valid(dict(changed,digest=digest(changed))),override)
        with patch.object(self.api,"committed",return_value=dict(good["tree_check"],passed=False,
                          problems=[dict(code="GIT_READ_FAILED")])):
            self.assertEqual(self.check(self.old)["status"],"unavailable")

    def test_T03_pending_assessment_requires_the_matching_clearance(self):
        from loreactor.recheck import assess,resolve
        derived=event("doc","analysis",dict(id="R07",scope="web",target="retention"),refs=["base"])
        self.work.append([derived,self.rev("new","14","base")],expect=self.work.frame()["version"])
        result=assess(self.work,dict(op="assess",id="R07",scope="web",expect=self.work.frame()["version"],
                      before="base",after="new",reason="changed period"))
        check,=result["checks"]
        self.work.seal()
        pending=self.commit()
        problems=self.command(pending,1)["problems"]
        self.assertTrue(any(p["code"]=="REVIEW_REQUIRED" and p["id"]=="R07" and p["scope"]=="web"
                            and check["ref"] in p["ops"] for p in problems))
        resolve(self.work,dict(op="done",expect=self.work.frame()["version"],check=check["ref"],
                     scope=check["scope"],version=check["version"],decision="reuse",
                     actor="fixture",proof="compatible in scope"))
        self.work.seal()
        self.command(self.commit())
        self.command(pending,1)

    def test_T03_registered_source_must_exist_even_when_unchanged(self):
        import shutil
        from loreactor.materials import collect
        collect(self.work,dict(op="known",origin="repo",expect=self.work.frame()["version"],
                at="2026-12-27T07:00:00Z",purpose="reference",locator="spec.md",context="offline"))
        self.work.seal()
        tip=self.commit()
        self.command(tip)
        oid=self.git("rev-parse",tip+":spec.md")
        loose=self.repo/".git/objects"/oid[:2]/oid[2:]
        self.assertTrue(loose.is_file())
        copy=self.base/"copy"
        shutil.copytree(self.repo/".git",copy/".git",ignore=lambda folder,names:
                        [loose.name] if Path(folder)==loose.parent else [])
        self.assertEqual(self.command(tip,2,copy)["status"],"unavailable")


if __name__ == "__main__":
    unittest.main(verbosity=2)
