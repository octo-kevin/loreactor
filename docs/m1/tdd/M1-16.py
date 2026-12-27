"""M1-16 offline behavior checks."""

import importlib
import unittest
from support import ROOT, RepoCase
from copy import deepcopy
from coverage_fixture import item, point, sample
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.analysis")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.analysis":
                raise
            self.fail("missing implementation: " + error.name)

    def test_T01_partial_and_multiple_meanings(self):
        ref, ids, data = sample(self)
        keys = ["git", "authority", "agent", "checks"]
        data["knowledge"] = [point(k, k + " responsibility") for k in keys]
        data["items"] = [item(ids[1], *keys, questions=["which branch?"])]
        result = self.api.analyze(ref, data, self.repo)
        self.assertEqual(len(result["items"]), 3)
        row = result["items"][ids[1]]
        self.assertEqual(set(row["points"]), set(keys))
        self.assertTrue(row["recorded"])
        self.assertFalse(row["complete"])
        self.assertFalse(row["approved"])
        self.assertFalse(result["items"][ids[0]]["recorded"])

    def test_T02_shared_sources_and_message_verification(self):
        ref, ids, data = sample(self)
        data["knowledge"] = [point("auth", "Need review", ["R03", "R05"])]
        data["items"] = [item(ids[1], "auth"), item(ids[2], "auth", disposition="link",
                         message={"id": "turn-3", "topic": "authority", "quote": "Clarification"})]
        result = self.cli("analyze", "--ref", ref, data=data)
        self.assertEqual(len(result["knowledge"]), 1)
        self.assertEqual(result["knowledge"]["auth"]["requirements"], ["R03", "R05"])
        self.assertEqual(set(result["sources"]["auth"]), set(ids[1:]))
        self.assertEqual(result["items"][ids[2]]["message"]["id"], "turn-3")
        for key, value in (("points", ["dangling"]), ("fragment", "unknown"),
                           ("message", {"id": "turn-3", "topic": "audit", "quote": "invented"})):
            bad = deepcopy(data)
            bad["items"][1][key] = value
            with self.assertRaises(LoreactorError):
                self.api.analyze(ref, bad, self.repo)
        with self.assertRaises(LoreactorError):
            self.api.analyze(ref, dict(data, commit="old"), self.repo)

    def test_T03_waiver_cannot_hide_members(self):
        ref, ids, data = sample(self)
        data["items"] = [item(ids[2], disposition="dispute")]
        chapter = dict(heading=ids[0], members=ids, reason="examples", review=None)
        data["chapters"] = [chapter]
        result = self.api.analyze(ref, data, self.repo)
        self.assertFalse(result["items"][ids[1]]["complete"])
        self.assertEqual(result["items"][ids[2]]["disposition"], "dispute")
        for changes in ({"members": ids[:2]}, {"reason": ""}, {"review": {"actor": "author"}}):
            with self.assertRaises(LoreactorError):
                self.api.analyze(ref, dict(data, chapters=[dict(chapter, **changes)]), self.repo)
        chapter["review"] = dict(actor="second", commit=ref, heading=ids[0],
                                 reason="independent review", members=ids[:2])
        result = self.api.analyze(ref, data, self.repo)
        self.assertTrue(result["items"][ids[1]]["complete"])
        self.assertFalse(result["items"][ids[2]]["complete"])

    def test_T04_role_and_importance_survive_round_trip(self):
        self.put("unreadable.bin", b"\x00")
        ref, ids, data = sample(self)
        roles = ["reference", "proposal", "temporary", "script"]
        for role in roles:
            p = point(role, "not a decision")
            p.update(role=role, conditions="one exercise")
            data["knowledge"].append(p)
        data["items"] = [item(ids[1], *roles, disposition="reference", importance="reference"),
                         item(ids[2], disposition="pending", importance="unknown")]
        r = self.api.analyze(ref, data, self.repo)
        self.assertEqual(sorted(v["role"] for v in r["knowledge"].values()), sorted(roles))
        self.assertFalse(any(row["approved"] for row in r["items"].values()))
        self.assertTrue(any(row["kind"] == "opaque" and not row["complete"] for row in r["items"].values()))
        data["items"][0]["approved"] = True
        with self.assertRaises(LoreactorError):
            self.api.analyze(ref, data, self.repo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
