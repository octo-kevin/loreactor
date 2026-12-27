"""M1-19 offline behavior checks."""

import importlib
import unittest
from support import ROOT, RepoCase
from copy import deepcopy
from coverage_case import policy
from loreactor.review import conflict_data


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.findings")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.findings":
                raise
            self.fail("missing implementation: " + error.name)

    def test_T01_counts_cannot_hide_duplicate_positions(self):
        args, _, _ = policy(self)
        snap, history, analysis, review = args
        a,b = list(history["items"])
        for data in (history,analysis):
            data["items"][b] = deepcopy(data["items"][a])
        result = self.api.locate(*args)
        self.assertTrue({"duplicate_position","missing_position"} <=
                        {d["kind"] for d in result["blocking"]})
        self.assertEqual({d["history"]["source"]["start"] for d in result["blocking"]
                          if d.get("history") and d["kind"]=="duplicate_position"}, {1})

    def test_T02_both_sides_hold_same_internal_conflict(self):
        args, _, _ = policy(self, second="warn")
        result = self.api.locate(*args)
        self.assertEqual(len(result["blocking"]),1)
        issue = result["blocking"][0]
        self.assertEqual(issue["kind"],"conflict")
        self.assertEqual(issue["affects"],["R10"])
        self.assertEqual({issue[s]["source"]["start"] for s in ("history","baseline")},{1,3})
        self.assertEqual(issue["scope"],"checkout")
        self.assertTrue(issue["reason"] and issue["remedy"])
        self.assertEqual(len(conflict_data(issue)["sources"]),2)

    def test_T03_conditions_and_reference_roles(self):
        args, _, _ = policy(self, second="withhold", conditions="offline")
        self.assertTrue(self.api.locate(*args)["blocking"])
        proof = dict(points=["global","local"],analysis_id=args[2]["analysis_id"],
                     reason="reviewed both conditions", actor="auditor")
        for relation in ("equivalent","disjoint"):
            result = self.api.locate(*args, relations=[dict(proof,relation=relation)])
            self.assertFalse(result["blocking"])
            self.assertEqual(result["explanations"][0]["reason"],proof["reason"])
        for role in ("reference","proposal","script","temporary"):
            other, _, _ = policy(self, second="warn", role=role, path=role+".md")
            self.assertFalse(self.api.locate(*other)["blocking"])
        unknown, _, _ = policy(self, scope="?", path="unknown.md")
        self.assertIn("unknown_scope",[d["kind"] for d in self.api.locate(*unknown)["blocking"]])

    def test_T04_stale_review_and_unreadable_material(self):
        args, _, _ = policy(self)
        self.assertFalse(self.api.locate(*args)["blocking"])
        without = self.api.locate(*args[:3],None)
        self.assertIn("missing_review",{d["kind"] for d in without["blocking"]})
        args[3]["analysis_id"]="old"
        self.assertIn("stale_review",{d["kind"] for d in self.api.locate(*args)["blocking"]})
        for level in ("reference","critical","unknown"):
            args, _, _ = policy(self,path=level+".md",attachment=level)
            result = self.api.locate(*args)
            errors = [d for d in result["differences"] if d["target"]==level+".bin"]
            self.assertTrue(errors)
            self.assertEqual(any(d["blocking"] for d in errors),level!="reference")


if __name__ == "__main__":
    unittest.main(verbosity=2)
