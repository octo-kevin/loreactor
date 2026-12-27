"""Additional acceptance checks for the TDD runner and the negative controls."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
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


if __name__=="__main__":
    unittest.main(verbosity=2)
