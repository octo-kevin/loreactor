"""M4-10 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from copy import deepcopy
from loreactor import ci
from loreactor.codec import loads, digest


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.ci_guide")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.ci_guide":
                raise
            self.fail("missing implementation: " + error.name)


        self.samples=[loads((ROOT/"docs/m4/ci"/(s+".json")).read_bytes())
                      for s in ("push","integration")]

    def test_T01_project_selects_event_receiving_commit_and_runtime(self):
        for data in self.samples:
            original=deepcopy(data)
            result=self.cli("ci-guide",data=data)
            self.assertEqual(result,self.api.suggest(data))
            self.assertEqual(data,original)
            self.assertEqual(result["status"],"proposed")
            job=result["patch"][0]["job"]
            self.assertEqual(job["when"],dict(data["event"],target=data["branch"]))
            self.assertEqual(job["runtime"],data["runtime"])
            self.assertEqual(job["command"][job["command"].index("--commit")+1],"{received}")
            self.assertEqual(result["site"],data["workflow"]["site"])
            self.assertEqual([p.name for p in self.repo.iterdir()],[".git"])

    def test_T02_only_add_to_an_existing_entry_once_even_under_another_job_key(self):
        for data in self.samples:
            before=deepcopy(data["workflow"])
            plan=self.api.suggest(data)
            self.assertEqual(data["workflow"],before)
            self.assertEqual(len(plan["patch"]),1)
            item=plan["patch"][0]
            self.assertEqual(item["add"],data["name"])
            self.assertEqual(plan["remove"],[{"remove":data["name"],"expect":digest(item["job"])}])
            for key in (data["name"],"different"):
                cp=deepcopy(data)
                cp["workflow"]["jobs"][key]=item["job"]
                again=self.api.suggest(cp)
                self.assertEqual((again["status"],again["patch"],again["remove"]),("unchanged",[],[]))
            for key in (data["name"],"different"):
                cp=deepcopy(data)
                cp["workflow"]["jobs"][key]=dict(item["job"],runtime={})
                blocked=self.api.suggest(cp)
                self.assertEqual((blocked["status"],blocked["patch"]),("conflict",[]))
            data["workflow"]["jobs"][data["name"]]={"unrelated":True}
            self.assertEqual(self.api.suggest(data)["status"],"conflict")

    def test_T03_refuse_incomplete_or_unsafe_input_without_a_job(self):
        for key,value in [("reader.source",""),("reader.max_age",True),("permissions.status","none"),
                          ("event.commit",None),("event.meaning","source"),("event.commit","HEAD"),
                          ("event.commit","$(run)"),("history.full",False),("history.originals",False),
                          ("permissions.contents","write"),("runtime.python","3.9"),("runtime.tool","latest"),
                          ("workflow.branches",["other"]),("workflow.jobs",[]),("watch",["../docs"]),
                          ("branch","a*"),("parent","refs/heads/other"),("repository","https://u:k@domain")]:
            data=deepcopy(self.samples[0])
            path=key.split(".")
            target=data if len(path)==1 else data[path[0]]
            target[path[-1]]=value
            with self.subTest(key=key,value=value):
                plan=self.api.suggest(data)
                self.assertIn(key,plan["missing"])
                self.assertEqual((plan["status"],plan["patch"]),("incomplete",[]))
                self.assertNotIn("job",plan)
                self.assertNotIn("https://u:k",str(plan))
        none=self.api.suggest({})
        self.assertTrue({"event.commit","reader.source","permissions.status"}<=set(none["missing"]))

    def test_T04_same_read_only_report_and_status_contract_for_both_projects(self):
        for data in self.samples:
            result=self.api.suggest(data)
            job=result["patch"][0]["job"]
            policy=ci.policy(watch=data["watch"])
            self.assertEqual(job["permissions"],{"contents":"read"})
            self.assertEqual(job["command"],ci._replay(data["repository"],data["name"],"{received}",policy))
            self.assertEqual(job["report"],data["reader"]["report"])
            self.assertEqual(job["history"],{"full":True,"originals":True})
            self.assertEqual(result["reader"]["identity"],["repository","project","commit","name","rule"])
            self.assertEqual(result["reader"]["source"],data["reader"]["source"])
            self.assertEqual(result["checks"],dict(schema="cross/1",repository=data["repository"],
                parent=data["parent"],checks=[dict(name=data["name"],rule=digest(policy),
                                                   max_age=data["reader"]["max_age"])]))
            self.assertEqual(result["reader"]["permissions"],{"status":"read"})
            self.assertEqual(result["reader"]["schema"],"observations/1")
            self.assertEqual(job["schema"],"ci/1")
            self.assertNotIn("github",str(job).lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
