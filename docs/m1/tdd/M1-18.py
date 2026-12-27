"""M1-18 offline behavior checks."""

import importlib
import unittest
from support import ROOT, RepoCase
from copy import deepcopy
from coverage_fixture import item, point, sample
from loreactor.analysis import analyze
from loreactor.codec import digest
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.semantic")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.semantic":
                raise
            self.fail("missing implementation: " + error.name)

    def setup_story(self, actor="reader"):
        ref, ids, note = sample(self, "# Policy\n\nReview plans and decide disputes\n\nExcept drafts")
        note["knowledge"] = [point("plan", "review plans")]
        note["items"] = [item(ids[1], "plan")]
        data = analyze(ref, note, self.repo)
        pack = self.api.isolate(ref, self.repo)
        obs = [dict(id=k, path="policy.md", start=n, end=n, meaning=k, scope="policy",
                    kind="constraint") for k, n in (("plan", 3), ("decision", 3), ("exception", 5))]
        blind = self.api.freeze(pack, actor, obs)
        answers = dict(seal=blind["seal"], actor=actor, analysis_id=data["analysis_id"],
                       results=[dict(observation=o["id"], fragment=ids[1 if i<2 else 2],
                                     verdict="match" if i==0 else "missing",
                                     points=["plan"] if i==0 else [], reason=o["meaning"],
                                     impact=["R03"]) for i,o in enumerate(obs)])
        return pack, blind, data, answers, ids, note

    def test_T01_raw_before_missing_inventory(self):
        self.put(".loreactor/answers.json", "SECRET")
        pack, blind, data, a, ids, note = self.setup_story()
        self.assertNotIn("SECRET", str(pack))
        self.assertEqual(set(pack["files"][0]), {"path","version","lines"})
        del data["items"][ids[2]]
        data.pop("analysis_id")
        data["analysis_id"] = a["analysis_id"] = digest(data)
        a["results"][2]["fragment"] = None
        result = self.api.compare(blind, data, a)
        self.assertIn(["policy.md",5], result["gaps"])
        self.assertEqual([e["phase"] for e in result["log"]], ["source","observed","compared"])
        with self.assertRaisesRegex(LoreactorError, "INVALID_BLIND"):
            self.api.freeze(dict(pack, answers=note), "reader", blind["observations"])

    def test_T02_one_association_is_not_enough(self):
        pack, blind, data, a, ids, note = self.setup_story()
        first = self.api.compare(blind, data, a)
        self.assertNotIn(ids[1], first["checked"])
        self.assertEqual(first["findings"][0]["impact"], ["R03"])
        note["knowledge"].append(point("decide","decide disputes"))
        note["items"][0]["points"].append("decide")
        new = analyze(note["commit"], note, self.repo)
        later = deepcopy(a)
        later["analysis_id"] = new["analysis_id"]
        later["results"][1].update(verdict="match",points=["decide"])
        final = self.api.compare(blind, new, later)
        self.assertIn(ids[1], final["checked"])
        self.assertNotEqual(first["review"], final["review"])
        self.assertEqual(first["findings"][0]["observation"],"decision")

    def test_T03_chapter_exception_stale_and_circular(self):
        pack, blind, data, a, ids, note = self.setup_story()
        note.update(chapters=[dict(heading=ids[0],members=ids,reason="example")])
        new = analyze(note["commit"], note, self.repo)
        with self.assertRaisesRegex(LoreactorError, "STALE_REVIEW"):
            self.api.compare(blind, new, a)
        a["analysis_id"] = new["analysis_id"]
        result = self.api.compare(blind, new, a)
        self.assertIn(ids[2], [r["fragment"] for r in result["findings"]])
        a["results"][0]["reason"] = ""
        with self.assertRaisesRegex(LoreactorError, "INVALID_EVIDENCE"):
            self.api.compare(blind, new, a)
        _, blind, data, a, *_ = self.setup_story_again(pack, data, blind)
        with self.assertRaisesRegex(LoreactorError, "SELF_REVIEW"):
            self.api.compare(blind, data, a)

    def setup_story_again(self, pack, data, original):
        obs = [{k:v for k,v in r.items() if k not in ("quote","version")}
               for r in original["observations"]]
        new = self.api.freeze(pack,"author",obs)
        return pack,new,data,dict(seal=new["seal"],actor="author",
                                  analysis_id=data["analysis_id"],results=[])

    def test_T04_distinguish_meaning_and_scope(self):
        pack, blind, data, a, ids, note = self.setup_story()
        for verdict in ("match","conflict","reference","uncertain"):
            a["results"][0].update(verdict=verdict,reason="independent "+verdict)
            report = self.api.compare(blind,data,a)
            self.assertEqual(report["results"][0]["verdict"],verdict)
            self.assertEqual(report["observations"][0]["scope"],"policy")
            self.assertNotIn("approved",report)
        blind["observations"][0]["meaning"]="edited"
        with self.assertRaisesRegex(LoreactorError, "STALE_REVIEW"):
            self.api.compare(blind,data,a)


if __name__ == "__main__":
    unittest.main(verbosity=2)
