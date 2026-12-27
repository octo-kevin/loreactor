"""Real intake controls and independent counterexamples for M5-01."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

M1 = Path(__file__).resolve().parents[2] / "m1"
sys.path[:0] = [str(M1 / "tdd"), str(M1 / "acceptance")]
from support import ROOT, RepoCase
from coverage_fixture import item, point, sample
import coverage_trial as trial
import handoff
from loreactor import coverage_history, semantic
from loreactor.analysis import analyze
from loreactor.errors import LoreactorError


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = json.loads((M1 / "evidence/coverage-trial.json").read_bytes())
        trial.verify(cls.original, ROOT)

    def test_T01_groups_are_a_required_set(self):
        for case in ("empty", "duplicate", "wrong", "last"):
            bad = deepcopy(self.original)
            stages = bad["passes"]
            if case == "empty":
                stages.clear()
            elif case == "duplicate":
                stages[2] = stages[1]
            elif case == "wrong":
                stages[0]["source_id"], stages[1]["source_id"] = stages[1]["source_id"], stages[0]["source_id"]
            else:
                stages[-1]["released_at"] = stages[-1]["frozen_at"]
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "group|unsealed"):
                trial.verify(bad, ROOT)

    def test_T02_each_observation_resolves_to_the_right_source(self):
        for case in ("missing", "other", "extra", "lost", "uses"):
            bad = deepcopy(self.original)
            first, second = bad["crosswalk"][:2]
            if case == "missing":
                first["independent"] = ["missing.observation"]
            elif case == "other":
                first["independent"] = second["independent"]
            elif case == "extra":
                first["independent"].append(first["independent"][0])
            elif case == "lost":
                first["independent"].pop()
            else:
                first["original_uses"] = ["R99"]
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "observation|uses"):
                trial.verify(bad, ROOT)

    def test_T03_start_and_end_are_verified_separately(self):
        for key in ("fixed", "start"):
            for prop in ("restored_view", "restored_check"):
                bad = deepcopy(self.original)
                bad[key][prop] = "0" * 64
                with self.subTest(key=key, prop=prop), self.assertRaisesRegex(ValueError, "restor"):
                    trial.verify(bad, ROOT)

    def test_T03_handoff_retains_every_revision(self):
        expected = json.loads((M1 / "evidence/M1-13.json").read_bytes())["samples"]["fixed"]
        self.assertEqual([s["commit"][:8] for s in expected["r04_revisions"]],
                         ["cac23560", "b6d68906", "aaf05b2e"])
        result = handoff.run(ROOT, expected["source"])
        self.assertEqual(result["r04_revisions"], expected["r04_revisions"])
        adoption = expected["principles"]
        self.assertEqual(result["principles"], {k: adoption["adoption"] for k in adoption["ids"]})


class Coverage(RepoCase):
    def test_T04_third_consumer_moves_but_display_does_not(self):
        source = "# Rule\n\nFirst\n\nSecond\n\nThird\n\nIllustration"
        _, ids, note = sample(self, source)
        note["knowledge"] = [point("a", "first", ["R01"]), point("b", "second", ["R02"], depends=["a"]),
                             point("c", "third", ["R03"], depends=["b"]),
                             point("pic", "display", ["R04"], display=["a"])]
        note["items"] = [item(ids[0])] + [item(uid, key) for uid, key in zip(ids[1:], ("a", "b", "c", "pic"))]
        self.put("policy.md", source.replace("First", "New clause"))
        result = coverage_history.track(self.commit(), self.repo, notes=[note])
        impact = result["steps"][-1]["impact"]
        self.assertEqual(impact["points"], ["a", "b", "c"])
        self.assertEqual(impact["requirements"], ["R01", "R02", "R03"])

    def test_T04_each_observation_needs_an_independent_reader(self):
        ref, ids, note = sample(self, "# Limit\n\nInclude X and Y")
        note.update(items=[item(ids[0]), item(ids[1], "both")], knowledge=[point("both", "X and Y")])
        analysis = analyze(ref, note, self.repo)
        pack = semantic.isolate(ref, self.repo)
        observations = [dict(id=k, path="policy.md", start=3, end=3, meaning=k, scope="rule",
                             kind="constraint") for k in ("X", "Y")]
        for actor, count, code in [("reader", 2, None), ("reader", 1, "INCOMPLETE_REVIEW"),
                                   (note["actor"], 2, "SELF_REVIEW")]:
            frozen = semantic.freeze(pack, actor, observations)
            verdict = dict(actor=actor, seal=frozen["seal"], analysis_id=analysis["analysis_id"],
                           results=[dict(observation=o["id"], fragment=ids[1], points=["both"],
                                         verdict="match", reason=o["meaning"], impact=["R03"])
                                    for o in observations[:count]])
            if code:
                with self.assertRaisesRegex(LoreactorError, code):
                    semantic.compare(frozen, analysis, verdict)
            else:
                self.assertIn(ids[1], semantic.compare(frozen, analysis, verdict)["checked"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
