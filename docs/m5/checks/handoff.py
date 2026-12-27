"""Six independent bad inputs from the original M2 through M4 handoff audit."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from loreactor import query_handoff, release
from loreactor.errors import LoreactorError
from loreactor.restore import inspect_ref
from tools import m4_batch, m4_handoff


class Handoff(unittest.TestCase):
    def packet(self):
        data = json.loads((ROOT/"docs/m2/query-handoff.json").read_bytes())
        query_handoff.verify(data,ROOT)
        return data

    def test_blocked_examples_cannot_grant_the_same_access(self):
        packet = self.packet()
        packet["examples"]["blocked"] = packet["examples"]["allowed"].copy()
        with self.assertRaisesRegex(LoreactorError,"INVALID_HANDOFF"):
            query_handoff.verify(packet,ROOT)

    def test_eligibility_command_must_be_present(self):
        packet = self.packet()
        packet["commands"].remove("query eligibility R04 --checks -")
        with self.assertRaisesRegex(LoreactorError,"INVALID_HANDOFF"):
            query_handoff.verify(packet,ROOT)

    def manifest(self):
        data = json.loads((ROOT/"docs/m3/release.json").read_bytes())
        self.assertEqual(release.inventory(data,ROOT),[])
        return data

    def test_an_issue_stays_with_its_owner(self):
        manifest = self.manifest()
        self.assertEqual(manifest["issues"]["M3-I08"]["owner"],"M2")
        manifest["issues"]["M3-I08"]["owner"] = "M3"
        self.assertEqual(release.inventory(manifest,ROOT),["issues"])

    def test_a_command_name_alone_is_not_enough(self):
        manifest = self.manifest()
        manifest["commands"]["scan"] = manifest["commands"]["fragments"]
        self.assertEqual(release.inventory(manifest,ROOT),["commands"])

    def archive(self):
        rows = inspect_ref("74386bde1481d44c9e0d9355db43f898cc864d11e4e4b27b290afc94b64a24ce",ROOT)
        records = {op:r["content"] for op,r in rows["operations"].items() if op.startswith("M4-")}
        data = dict(commit=rows["commit"],entry={k:records[k] for k in m4_batch.KEYS},
                    records=records,gaps=[])
        self.assertEqual(m4_handoff.lineage(data)["gaps"],[])
        return data

    def test_technical_review_is_for_the_tested_revision(self):
        data = self.archive()
        rows = data["records"]
        wrong = rows["M4-05-technical"]["revision"]
        self.assertNotEqual(wrong,rows["M4-10-technical"]["revision"])
        rows["M4-10-technical"]["revision"] = wrong
        self.assertIn("M4-10",str(m4_handoff.lineage(data)["gaps"]))

    def test_each_affected_task_requires_an_opinion(self):
        data = self.archive()
        rows = data["records"]
        for step in ("observed","closed"):
            target = rows["M4-I13-"+step]["affected"]
            self.assertEqual(target,["M4-08"])
            target.append("M4-09")
        self.assertEqual(set(rows["M4-I13-closed"]["reviews"]),{"M4-08"})
        self.assertIn("M4-I13",str(m4_handoff.lineage(data)["gaps"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
