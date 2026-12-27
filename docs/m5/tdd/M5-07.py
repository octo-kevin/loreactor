"""M5-07. A published green count must not hide a broken handoff."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"m1/tdd"))
from support import ROOT
from loreactor import query_handoff, release
from loreactor.errors import LoreactorError
from loreactor.restore import inspect_ref
from tools import m1_gate, m4_batch, m4_handoff


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.docs = Path(tmp.name)/"docs/m5"
        shutil.copytree(ROOT/"docs/m5", self.docs)

    def test_T01_green_alone_or_an_unrelated_error_cannot_verify_the_rule(self):
        key = "M5-01"
        original = json.loads((self.docs/"reports"/(key+".json")).read_bytes())
        path = self.docs/"evidence"/(key+".json")
        source = json.loads(path.read_bytes())
        spec = m1_gate.Spec(["M4-13"], ["intake_evidence"], True,
                           ["T01","T02","T03","T04"], ["A01","A02"], original["spec"])

        def evaluate(report):
            return m1_gate.evaluate(spec,key,original["inputs"],report,self.docs)[0]

        self.assertEqual(evaluate(original), "DONE")
        for name in ("survived","exception","empty","no-control","skipped","wrong-task","wrong-red",
                     "dropped-method","missing","damaged"):
            with self.subTest(name=name):
                report, proof = deepcopy(original), deepcopy(source)
                controls = proof["controls"]
                if name=="survived":
                    controls[1].update(exit=0,observed="passed")
                elif name=="exception":
                    controls[1].update(exit=1,observed="ERROR: import failed")
                elif name=="empty":
                    proof["controls"] = []
                elif name=="no-control":
                    controls.pop(0)
                elif name=="skipped":
                    proof["green"]["results"]["T02"][0][1] = "skipped"
                elif name=="wrong-task":
                    proof["task"] = "M5-06"
                elif name=="wrong-red":
                    proof["red"]["command"] = "true"
                elif name=="dropped-method":
                    proof["green"]["results"]["T04"].pop()
                elif name=="missing":
                    del report["verification"]
                raw = (json.dumps(proof,ensure_ascii=False,indent=2)+"\n").encode()
                path.write_bytes(raw if name!="damaged" else raw+b" ")
                if "verification" in report:
                    report["verification"]["sha256"] = m1_gate.digest(raw)
                with self.assertRaisesRegex(ValueError, "verification|[复核证据]"):
                    evaluate(report)

    def test_T02_legacy_records_need_exact_review_command_and_outputs(self):
        history = inspect_ref("74386bd",ROOT)
        original = {k:r["content"] for k,r in history["operations"].items() if k.startswith("M4-")}

        def gaps(records):
            entry = {key:original[key] for key in m4_batch.KEYS}
            return m4_handoff.lineage(dict(commit=history["commit"], records=records, entry=entry,
                                           gaps=[]))["gaps"]

        self.assertEqual(gaps(original), [])
        report = original["M4-10-report"]
        red = original[report["observation"]]["red"]
        tests = [("opinions", "M4-10", lambda r:r["M4-10-technical"]["opinions"].pop("A02")),
                 ("issue", "M4-I13", lambda r:r["M4-I13-closed"]["reviews"].update({"M4-08":" "})),
                 ("red", "M4-10", lambda r:r[red].update(command="python3 -B -S docs/m4/tdd/M4-11.py")),
                 ("green", "M4-10", lambda r:r[report["observation"]].update(command="true")),
                 ("outputs", "M4-10", lambda r:r["M4-10-report"]["body"]["handoff"].update(outputs={}))]
        for label, owner, change in tests:
            with self.subTest(change=label):
                records = deepcopy(original)
                change(records)
                self.assertIn(owner, str(gaps(records)))

    def test_T03_legacy_transfer_commands_and_material_must_be_usable(self):
        source = json.loads((ROOT/"docs/m2/query-handoff.json").read_bytes())
        query_handoff.verify(source, ROOT)
        for replacement in ("query context --purpose analyze", "query context R04 --unknown"):
            with self.subTest(replacement=replacement):
                data = deepcopy(source)
                data["commands"][data["commands"].index("query context R04 --purpose analyze")] = replacement
                with self.assertRaisesRegex(LoreactorError,"INVALID_HANDOFF"):
                    query_handoff.verify(data,ROOT)
        manifest = json.loads((ROOT/"docs/m3/release.json").read_bytes())
        base = self.docs.parents[1]
        for path in [*manifest["guides"].values(),*manifest["skills"].values(),manifest["practice"]]:
            (base/path).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/path,base/path)
        self.assertEqual(release.inventory(manifest, base), [])
        for section in ("guides","skills"):
            with self.subTest(section=section):
                path = base/next(iter(manifest[section].values()))
                raw = path.read_text()
                path.write_text(raw.splitlines()[0]+"\n" if section=="guides" else raw.split("---",2)[0]+
                                "---"+raw.split("---",2)[1]+"---\n")
                self.assertIn(section,release.inventory(manifest,base))
                path.write_text(raw)

    def test_T03_separate_current_assertions_from_historical_protocols(self):
        runner = ROOT/"tools/tdd.py"
        self.assertTrue(runner.is_file(), "missing current and historical runner")
        proc = subprocess.run([sys.executable,"-B","-S",str(runner),"--list"],
                              cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        runs = json.loads(proc.stdout)["runs"]
        pairs = {(row["task"],row["lane"]) for row in runs}
        self.assertEqual(len(runs),len(pairs))
        historical = {"M1-11","M1-12","M1-13","M3-10"}
        self.assertEqual({task for task,lane in pairs if lane=="historical"},historical)
        current = {task for task,lane in pairs if lane=="current"}
        expected = {p.stem for p in (ROOT/"docs").glob("m[1-5]/tdd/M?-??.py")}
        self.assertEqual(current,expected)
        self.assertTrue(historical<=current and "M4-02" in current and "M5-07" in current)


if __name__ == "__main__":
    unittest.main(verbosity=2)
