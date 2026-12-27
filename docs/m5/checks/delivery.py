"""Additional acceptance checks for the TDD runner and the negative controls."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from tools import probe_tdd, tdd, verification


class ControlChecks(unittest.TestCase):
    def setUp(self):
        self.name = "test_T01_timely"
        self.passed = b"test_T01_timely (sample.Rule.test_T01_timely) ... ok\n\nRan 1 test in 0.5s\n\nOK\n"
        self.failed = (b"FAIL: test_T01_timely (sample.Rule.test_T01_timely)\nTraceback\n"
                       b"AssertionError: 3 != 4\n\nRan 1 test in 0.5s\n\nFAILED (failures=1)\n")

    def test_named_methods_and_count_must_both_match(self):
        self.assertTrue(tdd.verdict(self.passed,{self.name:1}))
        for log in (b"Ran 0 tests in 0.0s\nOK\n", self.passed.replace(b" ... ok",b" ... skipped"),
                    self.passed.replace(b"1 test",b"2 tests"),self.passed.replace(b"timely",b"late"),
                    self.passed.replace(b"OK",b"FAILED"),self.passed+self.passed):
            self.assertFalse(tdd.verdict(log,{self.name:1}), log)
        self.assertFalse(tdd.verdict(self.passed,{"test_T02_missing":1,self.name:1}))

    def test_seed_uses_a_separate_ref_and_includes_history(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)/"isolated"
            revision = tdd.git(tdd.ROOT,"rev-parse","HEAD")
            tdd.seed(repo,revision)
            self.assertEqual(len(tdd.git(repo,"show-ref").splitlines()),1)
            self.assertFalse(tdd.git(repo,"remote"))
            self.assertEqual(tdd.git(repo,"rev-parse","3e1a87f"),tdd.M1)

    def test_progress_on_stdout_cannot_replace_or_obscure_the_test_result(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            script = home/"sample.py"
            script.write_text("import unittest\nclass Sample(unittest.TestCase):\n"
                              "    def test_T01_timely(self):\n        print('A01 original evidence')\n"
                              "if __name__=='__main__': unittest.main(verbosity=2)\n")
            self.assertTrue(hasattr(tdd,"capture"),"missing separate output streams")
            code, messages, result = tdd.capture([sys.executable,"-B","-S",str(script)],home,home)
            self.assertEqual(code,0)
            self.assertEqual(messages,b"A01 original evidence\n")
            self.assertTrue(tdd.verdict(result,{self.name:1}))
            script.write_text("print("+repr(self.passed.decode())+")\n")
            code, messages, result = tdd.capture([sys.executable,"-B","-S",str(script)],home,home)
            self.assertEqual(code,0)
            self.assertTrue(messages)
            self.assertFalse(tdd.verdict(result,{self.name:1}))

    def test_probe_needs_a_passing_baseline_then_the_intended_assertion(self):
        before = SimpleNamespace(stdout=self.passed,returncode=0)
        after = SimpleNamespace(stdout=self.failed,returncode=1)
        self.assertTrue(probe_tdd.detected(self.name,before,after))
        self.assertFalse(probe_tdd.detected(self.name,after,after))
        self.assertFalse(probe_tdd.detected(self.name,before,before))
        for log in (self.failed.replace(b"AssertionError:",b"ValueError:"),
                    self.failed.replace(b"timely",b"other"),
                    self.failed.replace(b"FAIL:",b"ERROR:"), self.failed+b"ERROR: another\n"):
            other = SimpleNamespace(stdout=log,returncode=1)
            self.assertFalse(probe_tdd.detected(self.name,before,other))

    def test_receipt_records_the_expected_business_failure(self):
        sample = dict(protocol="behavior/1",case="period",command="python3 sample.py",
                      baseline="passed",signal="assertion",result="detected",rule="range",
                      violation="off by one",expected=self.name,observed=self.name,evidence="period.py")
        verification.controls("sample", [sample])
        for field,value in (("expected","test_other"),("observed","ERROR"),("baseline","failed"),
                            ("result","survived"),("evidence"," "),("signal","exception")):
            other = deepcopy(sample)
            other[field] = value
            with self.assertRaises(ValueError):
                verification.controls("sample", [other])
        with self.assertRaises(ValueError):
            verification.controls("sample", [sample,sample])
        with self.assertRaises(ValueError):
            verification.controls("sample", [dict(sample,expected="ERROR",observed="ERROR",signal="refusal")])
        with self.assertRaises(ValueError):
            verification.controls("M5-07", [dict(sample,case="M5-02")])

    def test_handoff_replays_cannot_be_omitted_from_the_review(self):
        data = []
        for key,sample in probe_tdd.PROBES.items():
            method = sample.test.split(".")[-1]
            data.append(dict(protocol="behavior/1",case=key,rule=sample.rule,violation=sample.violation,
                             baseline="passed",result="detected",signal="assertion",
                             command="python3 -B -S -m tools.probe_tdd --task "+key,
                             expected=method,observed=method,evidence=sample.module,
                             original_log="a"*64,changed_log="b"*64))
        with self.assertRaisesRegex(ValueError,"missing probe"):
            verification.controls("M5-07",data)

    def test_consistently_renamed_observation_still_needs_a_real_method(self):
        # Supply a consistent parsed result after reading the file. The next
        # independent witness is the corresponding blob in the tested revision.
        task = "M5-05"
        data = verification.read((tdd.ROOT/"docs/m5/evidence"/(task+".json")).read_bytes())
        self.assertEqual(verification.check_task(task)["technical"], "DONE")
        fake = "test_T01_fictitious_gate"
        for run in ("red", "green"):
            row = data[run]
            row["results"]["T01"][0][0] = fake
            if row["failed_methods"]["T01"]:
                row["failed_methods"]["T01"] = [fake]
        with patch.object(verification, "verify", return_value=data):
            with self.assertRaisesRegex(ValueError,"methods"):
                verification.check_task(task)

    def test_reworded_task_outputs_or_reviewer_need_a_new_registered_delivery(self):
        # M5-02 has an obsolete and a renewed receipt. Only the latter is current.
        task = "M5-02"
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)/"isolated"
            tdd.seed(repo,tdd.git(tdd.ROOT,"rev-parse","HEAD"))
            self.assertEqual(verification.check_task(task,repo)["technical"], "DONE")
            path = repo/"docs/m5/reports/M5-02.json"
            raw = path.read_bytes()
            for field in ("outputs", "reviewer", "opinion"):
                with self.subTest(field=field):
                    data = json.loads(raw)
                    if field=="outputs":
                        output = data["handoff"]["outputs"]
                        output[next(iter(output))] = "different instructions"
                    elif field=="reviewer":
                        data["reviewer_type"] = "human"
                    else:
                        data["acceptance"]["A02"]["evidence"] = "changed after approval"
                    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
                    with self.assertRaisesRegex(ValueError,"receipt"):
                        verification.check_task(task,repo)


if __name__=="__main__":
    unittest.main(verbosity=2)
