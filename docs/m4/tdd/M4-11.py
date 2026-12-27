"""M4-11 offline behavior checks."""

import importlib
import unittest
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from copy import deepcopy
from datetime import datetime, timezone
from loreactor.workspace import Workspace, event
from loreactor.codec import loads
from loreactor.errors import LoreactorError
from loreactor.ci import check_commit
from loreactor.ci_guide import suggest
from loreactor.status_source import observations


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("docs.m4.ci.github_example")
        except ModuleNotFoundError as error:
            if error.name != "docs.m4.ci.github_example":
                raise
            self.fail("missing implementation: " + error.name)


        self.put("bootstrap","x")
        self.base_rev=self.commit()
        self.work=Workspace(self.repo)
        self.work.append([event("root","revision",dict(id="S1",scope="web",target="limit",
                            status="confirmed",rules=["30"],supersedes=[]))],expect=self.work.frame()["version"])
        self.work.seal()
        self.rev=self.commit()
        self.project=loads((ROOT/"docs/m4/ci/push.json").read_bytes())
        self.project.update(branch="codex/demo",parent="refs/heads/codex/demo")
        self.project["workflow"]["branches"].append("codex/demo")
        self.tool="a"*64
        self.now=datetime.now(timezone.utc).isoformat()
        self.push=dict(repository={"full_name":self.project["repository"]},ref="refs/heads/codex/demo",
                       deleted=False,after=self.rev,before=self.base_rev)

    def integration(self):
        return dict(self.project,branch="preview/only+v2",parent="refs/heads/preview/only+v2",
                    workflow=dict(deepcopy(self.project["workflow"]),branches=[]),
                    event=dict(kind="pull_request",branch="pull_request.base.ref",
                               commit="pull_request.merge_commit_sha",meaning="received"))

    def test_T01_choose_accepted_side_on_merge_and_push_without_following_head(self):
        other=self.integration()
        self.put("after","moved")
        self.commit()
        merge=dict(repository=self.push["repository"],action="closed",pull_request=dict(merged=True,
                   base=dict(ref=other["branch"]),head=dict(sha=self.base_rev),merge_commit_sha=self.rev))
        choose=self.api.select
        self.assertEqual(choose(other,"pull_request",merge),self.rev)
        self.assertEqual(choose(self.project,"push",self.push),self.rev)
        self.assertIsNone(choose(self.project,"pull_request",merge))
        for k,v in [("merged",False),("base",dict(ref="elsewhere"))]:
            self.assertIsNone(choose(other,"pull_request",dict(merge,pull_request=dict(merge["pull_request"],**{k:v}))))
        for patch in (dict(after=None),dict(after="0"*40),dict(deleted=True),
                      dict(repository={"full_name":"other/project"}),dict(after="HEAD")):
            with self.assertRaises(LoreactorError):
                choose(self.project,"push",dict(self.push,**patch))
        with self.assertRaises(LoreactorError):
            choose(other,"pull_request",dict(merge,pull_request=dict(merge["pull_request"],merge_commit_sha=None)))

    def test_T02_separate_conditional_samples_preserve_existing_jobs(self):
        for data in (self.project,self.integration()):
            before=deepcopy(data)
            y=self.api.generate(data,self.tool)
            self.assertEqual(data,before)
            key=data["event"]["kind"]
            self.assertEqual(list(y["on"]),[key])
            # GitHub branch filters use glob syntax. The plus belongs to the literal name.
            self.assertEqual(y["on"][key]["branches"],[data["branch"].replace("+","\\+")])
            self.assertEqual(len(y["jobs"]),1)
            job,=y["jobs"].values()
            self.assertEqual(job["name"],data["name"])
            self.assertIn("github.event."+data["event"]["commit"],str(y))
            if key=="pull_request":
                self.assertEqual(y["on"][key]["types"],["closed"])
                self.assertIn("merged",job["if"])
            data["workflow"]["jobs"][data["name"]]=suggest(data)["patch"][0]["job"]
            self.assertIsNone(self.api.generate(data,self.tool))
            data["workflow"]["jobs"][data["name"]]={"other":True}
            with self.assertRaises(LoreactorError):
                self.api.generate(data,self.tool)

    def observed(self):
        a=self.project
        report=check_commit(self.repo,commit=self.rev,repository=a["repository"],name=a["name"],watch=a["watch"])
        self.assertEqual(report["status"],"passed")
        binding={k:report[k] for k in ("repository","name","commit","project","rule")}
        cfg=self.api.generate(a,self.tool)
        run=dict(id=700,run_attempt=1,run_number=20,head_branch=a["branch"],head_sha=self.rev,
                 repository=self.push["repository"],event="push",path=self.api.PATH,
                 status="completed",conclusion="success",name=cfg["name"])
        job=dict(id=800,run_id=700,run_attempt=1,head_sha=self.rev,name=a["name"],
                 status="completed",conclusion="success")
        def read(runs=[run],j=job,doc=report):
            data=self.api.observe(a,binding,runs,j,doc,self.now)
            return observations(data,binding,300)
        return run,job,report,read

    def test_T03_match_run_attempt_and_job_and_preserve_platform_failures(self):
        run,job,report,read=self.observed()
        self.assertTrue(read()["verified"])
        self.assertIn("700",read()["run"])
        for conclusion,status in [("failure","failed"),("cancelled","cancelled"),("neutral","unavailable"),
                                  ("skipped","unavailable"),("timed_out","unavailable")]:
            result=read([dict(run,conclusion=conclusion)],dict(job,conclusion=conclusion),None)
            self.assertEqual(result["status"],status)
            self.assertFalse(result["verified"])
        later=dict(run,run_attempt=2,status="in_progress",conclusion=None)
        self.assertEqual(read([later,run],None,None)["status"],"pending")
        for bad in (None,[],[run,run],[dict(run,path="other")],[dict(run,head_sha=self.base_rev)],
                    [dict(run,repository={"full_name":"other/project"})],[dict(run,head_branch="elsewhere")]):
            self.assertEqual(read(bad)["status"],"unavailable")
        for patch in (dict(run_id=701),dict(run_attempt=8),dict(head_sha=self.base_rev),
                      dict(conclusion="failure"),dict(name="other")):
            self.assertEqual(read([run],dict(job,**patch))["status"],"unavailable")

    def test_T04_no_writeback_and_no_green_reuse_for_a_new_commit(self):
        y=self.api.generate(self.project,self.tool)
        self.assertEqual(y["permissions"],{"contents":"read"})
        self.assertNotIn("write",str(y["permissions"]))
        self.assertNotIn("git commit",str(y))
        self.assertNotIn("git add",str(y))
        self.assertNotIn("permissions",y["jobs"]["inspect"])
        self.assertNotIn("git push",str(y))
        job,=y["jobs"].values()
        self.assertEqual(job["steps"][0]["with"]["fetch-depth"],0)
        self.assertIs(job["steps"][0]["with"]["persist-credentials"],False)
        self.assertIn(self.tool,str(job))
        self.assertIn("loreactor.ci",str(job))
        run,worker,good,read=self.observed()
        self.put("docs/issue.md","new")
        later=self.commit()
        fail=check_commit(self.repo,commit=later,repository=good["repository"],name=good["name"],watch=["docs"])
        self.assertEqual(fail["status"],"failed")
        self.assertEqual(read([run],worker,fail)["status"],"unavailable")
        self.assertEqual(read([run],worker,None)["status"],"unavailable")
        self.assertEqual(read([run],worker,dict(good,digest="edited"))["status"],"unavailable")
        self.assertEqual(read([run],worker,good)["status"],"passed")

    def test_T03_read_push_requires_one_run_and_job_and_verified_report(self):
        run,job,report,_=self.observed()
        binding={k:report[k] for k in ("repository","name","commit","project","rule")}
        def reading(*,count=1,jobs=(job,),job_count=None,logs=None,fail=False):
            paths=[]
            def get(path):
                paths.append(path)
                if "/runs?" in path:
                    self.assertIn("head_sha="+self.rev,path)
                    return dict(total_count=count,workflow_runs=[run])
                if "/jobs?" in path:
                    self.assertIn("/runs/700/attempts/1/jobs?",path)
                    return dict(total_count=len(jobs) if job_count is None else job_count,jobs=list(jobs))
                if fail:
                    raise OSError
                self.assertTrue(path.endswith("/jobs/800/logs"))
                return logs if logs is not None else "2026-12-27T08:00:00Z LOREACTOR_REPORT "+json.dumps(report)
            data=self.api.read_push(self.project,binding,get,self.now)
            return observations(data,binding,300)["status"]
        self.assertEqual(reading(),"passed")
        for sample in (dict(count=3),dict(count=True),dict(count=1.0),dict(job_count=True),
                       dict(job_count=1.0),dict(jobs=(job,job)),dict(logs=""),dict(fail=True),
                       dict(logs="LOREACTOR_REPORT {}\nLOREACTOR_REPORT "+json.dumps(report))):
            self.assertEqual(reading(**sample),"unavailable")

    def test_T01_reject_a_different_pull_request_base_repository(self):
        subject=self.integration()
        event=dict(repository=self.push["repository"],action="closed",pull_request=dict(merged=True,
                   base=dict(ref=subject["branch"],repo=dict(full_name="another/repo")),
                   head=dict(sha=self.base_rev),merge_commit_sha=self.rev))
        with self.assertRaises(LoreactorError):
            self.api.select(subject,"pull_request",event)

    def test_T03_an_invalid_or_unrelated_source_cannot_bind_a_valid_receiver_report(self):
        run,worker,good,_=self.observed()
        data=self.integration()
        binding={k:good[k] for k in ("repository","name","commit","project","rule")}
        party={"full_name":"fork/sample"}
        receipt=dict(repository=self.push["repository"],action="closed",pull_request=dict(merged=True,
                     base=dict(ref=data["branch"],repo=self.push["repository"]),
                     head=dict(sha=self.base_rev,ref="feature",repo=party),merge_commit_sha=self.rev))
        src=dict(run,name=self.api.generate(data,self.tool)["name"],event="pull_request",event_payload=receipt,
                 head_repository=party,head_branch="feature",head_sha=self.base_rev)
        def verify(item):
            job=dict(worker,head_sha=item["head_sha"],head_branch=item["head_branch"])
            doc=self.api.observe(data,binding,[item],job,good,self.now)
            return observations(doc,binding,300)["status"]
        self.assertEqual(verify(src),"passed")
        for invalid in (None,"HEAD","0"*40,False,{},[]):
            item=deepcopy(src)
            item["head_sha"]=invalid
            item["event_payload"]["pull_request"]["head"]["sha"]=invalid
            with self.subTest(value=invalid):
                self.assertEqual(verify(item),"unavailable")
        for patch in (dict(head_repository={"full_name":"other/project"}),dict(head_branch="unrelated")):
            with self.subTest(value=patch):
                self.assertEqual(verify(dict(src,**patch)),"unavailable")

    def test_T04_keep_workflow_and_runtime_bindings_distinct(self):
        run,job,report,read=self.observed()
        binding={k:report[k] for k in ("repository","name","commit","project","rule")}
        for edit in (dict(workflow_name="different"),dict(head_branch="other")):
            with self.subTest(job=edit):
                self.assertEqual(read([run],dict(job,**edit))["status"],"unavailable")
        other=deepcopy(self.project)
        other["runtime"]["tool"]="b"*64
        self.assertNotEqual(self.api.generate(other,self.tool)["name"],run["name"])
        for data,identity,r in ((other,binding,run),
                (self.project,dict(binding,workflow_id=10),dict(run,workflow_id=20)),
                (self.project,binding,dict(run,head_repository={"full_name":"different/repo"}))):
            obs=self.api.observe(data,identity,[r],job,report,self.now)
            self.assertEqual(observations(obs,binding,300)["status"],"unavailable")

    def test_T01_checkout_supports_both_git_object_formats(self):
        flow=self.api.generate(self.project,self.tool)
        checkout=flow["jobs"]["inspect"]["steps"][0]
        # The earlier checkout chose SHA-1 even for the actual SHA-256 test repository.
        self.assertEqual(checkout["uses"],"actions/checkout@df4cb1c069e1874edd31b4311f1884172cec0e10")
        for oid in ("a"*40,"b"*64):
            self.assertEqual(self.api.select(self.project,"push",dict(self.push,after=oid)),oid)

    def test_T03_filtered_connector_proof_needs_an_exact_query_and_stable_job(self):
        run,worker,report,_=self.observed()
        self.assertTrue(hasattr(self.api,"read_filtered"))
        workflow=self.api.yaml(self.api.generate(self.project,self.tool))
        run.update(workflow_id=63)
        for k in ("run_attempt","head_sha","head_branch","repository","event","path"):
            del run[k]
        for k in ("run_attempt","head_sha"):
            del worker[k]
        worker.update(steps=[dict(name="Inspect received commit",status="completed",conclusion="success")])
        binding=dict({k:report[k] for k in ("repository","name","commit","project","rule")},workflow_id=63)
        def sample(change=None):
            seen=[]
            def get(kind,repo,*params):
                self.assertEqual(repo,self.project["repository"])
                seen.append(kind)
                if kind=="workflow":
                    self.assertEqual(params,(self.api.PATH,self.rev))
                    return workflow+" " if change=="workflow" else workflow
                if kind=="runs":
                    self.assertEqual(params,(self.rev,"push"))
                    return [dict(run,workflow_id=9)] if change=="id" else [run]
                if kind=="jobs":
                    self.assertEqual(params,(run["id"],))
                    return [dict(worker,id=810)] if seen.count(kind)>1 and change=="rerun" else [worker]
                self.assertEqual((kind,params),("logs",(worker["id"],)))
                return "LOREACTOR_REPORT "+json.dumps(dict(report,commit=self.base_rev) if change=="log" else report)
            data=self.api.read_filtered(self.project,binding,self.tool,get,self.now)
            state=observations(data,binding,300)
            if not change:
                self.assertIn(str(worker["id"]),state["run"])
                self.assertEqual(seen.count("jobs"),2)
                self.assertEqual(seen.count("runs"),2)
            return state["status"]
        self.assertEqual(sample(),"passed")
        for change in ("workflow","id","rerun","log"):
            self.assertEqual(sample(change),"unavailable")

    def test_T03_reused_pages_must_not_mask_changed_api_data(self):
        run,job,report,_=self.observed()
        binding=dict({k:report[k] for k in self.api.IDENTITY},workflow_id=92)
        run.update(workflow_id=92,head_repository=self.push["repository"])
        job.update(workflow_id=92,steps=[dict(name="Inspect received commit",status="completed",conclusion="success")])
        workflow=self.api.yaml(self.api.generate(self.project,self.tool))
        def read(kind,patch,later=True):
            items={"jobs":[deepcopy(job)],"runs":[deepcopy(run)]}
            seen=[]
            def get(name,*args):
                if name=="workflow":
                    return workflow
                if name=="logs":
                    return "LOREACTOR_REPORT "+json.dumps(report)
                if name==kind and (not later or name in seen):
                    items[name][0].update(patch)
                seen.append(name)
                return items[name]
            result=self.api.read_filtered(self.project,binding,self.tool,get,self.now)
            return observations(result,binding,300)["status"]
        self.assertEqual(read("runs",{}),"passed")
        for kind,patches in (("runs",[dict(id=999),dict(id=700.0),dict(workflow_id=92.0),
                                       dict(status="queued"),dict(conclusion="failure")]),
                             ("jobs",[dict(id=999),dict(id=800.0),dict(run_id=700.0),
                                       dict(status="in_progress"),dict(conclusion="failure")])):
            for patch in patches:
                with self.subTest(kind=kind,patch=patch):
                    self.assertEqual(read(kind,patch),"unavailable")
        for kind,patch in (("runs",dict(head_repository={"full_name":"alien/project"})),
                           ("jobs",dict(workflow_id=666)),("jobs",dict(workflow_id=92.0))):
            with self.subTest(kind=kind,patch=patch):
                self.assertEqual(read(kind,patch,False),"unavailable")


if __name__ == "__main__":
    unittest.main(verbosity=2)
