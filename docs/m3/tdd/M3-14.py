"""M3-14 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
import hashlib
import json
from loreactor.gate import gate, prepare
from loreactor.workspace import Workspace
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.workflow")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.workflow":
                raise
            self.fail("missing implementation: " + error.name)

        self.repo = self.base / "checkout"
        self.git("clone", "-q", "--no-local", str(ROOT), str(self.repo), repo=self.base)
        self.git("remote", "remove", "origin")
        self.git("checkout", "-q", "--detach", "26e22ec186f8f8fdef53ec6d03c11f747596f23a6f7b1e2f1a7714ad7a44fcab")
        self.assertFalse((self.repo / ".loreactor/local").exists())
        self.work = Workspace(self.repo)
        self.args = {"plan":"M3-plan", "task":"M3-13"}

    def test_T01_recover_the_executed_preview_task(self):
        result = self.api.audit(self.work,self.args)
        self.assertEqual(result["status"],"DONE",result["gaps"])
        self.assertEqual(result["final"],"pending_user")
        self.assertEqual(result["approval"],"M3-plan-approval")
        self.assertIn("R07",result["task"]["goal"])
        self.assertEqual(len(result["upstream"]),5)
        self.assertEqual([r["phase"] for r in result["observations"]],["red","green"])
        self.assertEqual(set(result["acceptance"]),{"A01","A02"})
        self.assertTrue(result["delegated"])
        self.assertEqual({i["issue"] for i in result["issues"]},{"M3-I04","M3-I08"})
        self.assertTrue(any(r["id"]=="R07" for r in result["requirements"]))
        self.assertTrue(result["outcomes"])
        self.assertFalse(result["gaps"])

    def test_T02_same_path_different_material_stops_dependents(self):
        for folder in ("evidence","reports","reviews"):
            with self.subTest(folder=folder):
                name = "docs/m3/"+folder+"/M3-13.json"
                raw = (self.repo/name).read_bytes()
                self.put(name,raw+b"\n")
                self.commit()
                state = gate(self.work,self.args)
                self.assertEqual(state["status"],"STALE",folder)
                self.assertIn(name,str(state["reasons"]))
                audit = self.api.audit(self.work,self.args)
                self.assertNotEqual(audit["status"],"DONE")
                bound = next(x for x in audit["attachments"] if x["path"]==name)
                self.assertFalse(bound["matches"])
                self.assertEqual(bound["sha256"],hashlib.sha256(raw).hexdigest())
                self.assertEqual(self.git("rev-parse",bound["commit"]+":"+name),bound["version_id"])
                self.put(name,raw)
                self.commit()
                self.assertEqual(gate(self.work,self.args)["status"],"DONE")

    def test_T03_no_authority_from_an_old_or_proposed_mandate(self):
        f = self.work.frame()
        review = f["operations"]["M3-13-technical"]["content"]
        req = {k:v for k,v in review.items() if k not in ("op","opinions","inputs","revision","verdict","expect")}
        end = f["operations"][req["mandate"]]["content"]["end"]
        for attempt in (dict(req,at=end),dict(req,mandate="M1-expired"),dict(req,mandate="future-intent")):
            result = self.api.review_path(self.work,attempt)
            self.assertFalse(result["delegated"])
            self.assertEqual(result["options"],["human","pending_mandate"])
        self.assertFalse(self.api.review_path(self.work,dict(req,action="implement"))["delegated"])
        self.assertEqual(self.work.frame()["version"],f["version"])

    def test_T04_delivery_manifest_and_unapproved_dry_run(self):
        manifest = json.loads((ROOT/"docs/m3/release.json").read_bytes())
        self.assertEqual(self.api.inventory(manifest,ROOT),[])
        for key in ("commands","limits","issues","skills","recovery","practice"):
            incomplete = dict(manifest)
            del incomplete[key]
            self.assertIn(key,self.api.inventory(incomplete,ROOT))
        invalid = dict(manifest,commands=["missing"])
        self.assertIn("commands",self.api.inventory(invalid,ROOT))
        sample = json.loads((ROOT/manifest["practice"]).read_bytes())
        self.assertNotIn("quote",sample)
        self.assertFalse(self.api.review_path(self.work,sample["intent"])["delegated"])
        self.assertEqual(self.api.audit(self.work,self.args)["status"],"DONE")
        with self.assertRaises(LoreactorError):
            prepare(self.work, dict(sample["prepare"],expect=self.work.frame()["version"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
