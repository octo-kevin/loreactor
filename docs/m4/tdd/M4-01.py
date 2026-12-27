"""M4-01 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from copy import deepcopy


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("tools.m4_batch")
        except ModuleNotFoundError as error:
            if error.name != "tools.m4_batch":
                raise
            self.fail("missing implementation: " + error.name)

        self.repo = self.base / "execution"
        self.git("clone","-q","--no-local",str(ROOT),str(self.repo),repo=self.base)
        self.git("remote","remove","origin")
        self.git("checkout","-q","--detach","f92864a09807b3b169d718393a7b1a12c4f959177e0bef7b6b5fc33a8617c3fc")
        self.tool = self.base / "frozen"
        self.api.install(self.repo, self.tool)

    def test_T01_intent_or_old_permission_is_not_a_grant(self):
        original = self.api.records(self.repo,self.tool)
        for change in (None, {"op":"M1"}, {"status":"intent"}, {"exclude":["M4-01"]}):
            rows = deepcopy(original)
            if change is None:
                del rows["M4-delegation"]
            else:
                rows["M4-delegation"].update(change)
            summary = self.api.assess(rows,"M4-01")
            self.assertFalse(summary["eligible"])
            self.assertIn("human",summary["paths"])
            self.assertEqual(summary["final"],"pending_user")

    def test_T02_pinned_entry_precedes_work(self):
        rows = self.api.records(self.repo,self.tool)
        summary = self.api.assess(rows,"M4-01")
        self.assertEqual(summary["gaps"],[])
        self.assertEqual(len(summary["tasks"]),13)
        self.assertTrue(summary["eligible"])
        for key in ("M4-input","M4-plan","M4-plan-approval","M4-01-prepare"):
            cut = deepcopy(rows)
            del cut[key]
            self.assertIn(key,self.api.assess(cut,"M4-01")["gaps"])
        rows["M4-plan-approval"]["at"] = "2028-01-01T00:00:00Z"
        self.assertIn("order",self.api.assess(rows,"M4-01")["gaps"])

    def test_T03_local_experiment_cannot_select_itself_as_manager(self):
        self.put("loreactor/__main__.py",'raise RuntimeError("M4 was imported")\n')
        old = self.api.records(self.repo,self.tool)
        self.assertEqual(old["M4-input"]["tool"],self.api.FROZEN)
        for path in ("loreactor/gate.py","loreactor/extra.py"):
            target = self.tool / path
            raw = target.read_bytes() if target.exists() else None
            target.write_text("raise AssertionError('not trusted')\n")
            with self.assertRaisesRegex(ValueError,"MANAGER_DRIFT"):
                self.api.records(self.repo,self.tool)
            if raw is not None:
                target.write_bytes(raw)

    def test_T04_task_version_and_time_are_both_required(self):
        rows = self.api.records(self.repo,self.tool)
        end = rows["M4-delegation"]["end"]
        self.assertIn("expired",self.api.assess(rows,"M4-01",at=end)["gaps"])
        self.assertTrue(self.api.assess(rows,"M4-01")["eligible"])
        rows["M4-plan"]["tasks"]["M4-01"]["task_version"] = "other"
        self.assertIn("M4-01",self.api.assess(rows,"M4-01")["gaps"])
        self.assertFalse(self.api.assess(rows,"M4-01")["eligible"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
