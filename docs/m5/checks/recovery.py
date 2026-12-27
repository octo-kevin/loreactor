"""Construct a clean Git tree with one disputed business fact. Never merge a real project branch."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"docs/m1/tdd"))
from support import RepoCase
from loreactor.ci import check_commit
from loreactor.codec import digest
from loreactor.restore import inspect_ref
from loreactor.workspace import Workspace, event
from tools.bootstrap import check_delivery, check_restore, red_signal

trial = runpy.run_path(str(ROOT/"docs/m5/tdd/M5-08.py"))
rounds = runpy.run_path(str(ROOT/"docs/m5/checks/rounds.py"))


class Recovery(RepoCase):
    def put_rules(self,*rules):
        work = Workspace(self.repo)
        rows = [event(op,"revision",dict(id="R51",target="period",scope=scope,
                      status="confirmed",rules=[str(days)],criteria=["window"],
                      supersedes=[prior] if prior else []),baseline=prior)
                for op,scope,days,prior in rules]
        work.append(rows,expect=work.frame()["version"])
        self.assertEqual(work.seal()["state"],"sealed")
        return self.commit("test-record the reviewed requirements")

    def test_competition_and_cold_copy_cannot_create_an_approval(self):
        self.put(".gitignore",".loreactor/local/\n")
        self.commit()
        old = self.put_rules(("base","web",30,None),("mobile","mobile",30,None))
        left = self.put_rules(("seven","web",7,"base"))
        right_branch = self.branch_name("other")
        self.git("switch","-qc",right_branch,old)
        right = self.put_rules(("fourteen","web",14,"base"),("mobile-next","mobile",21,"mobile"))
        ab = self.cli("compare-branches","--left",left,"--right",right)
        ba = self.cli("compare-branches","--left",right,"--right",left)
        self.assertTrue(ab["blocking"])
        self.assertEqual(ab["conflicts"],ba["conflicts"])
        self.assertEqual(ab["independent"],ba["independent"])
        self.assertEqual([gap["scope"] for gap in ab["conflicts"]],["web"])
        self.assertEqual([gap["scope"] for gap in ab["independent"]],["mobile"])
        # Immutable fixture commits with two parents. The temporary receiver contains both batches.
        tree = self.git("merge-tree","--write-tree",left,right)
        joint = self.git("commit-tree",tree,"-p",left,"-p",right,"-m","test-receive both observations")
        target = self.base/"cold"
        self.git("clone","-q","--no-local",str(self.repo),str(target))
        self.git("fetch","-q",str(self.repo),joint,repo=target)
        receiver = self.branch_name("receiver")
        self.git("switch","-qc",receiver,joint,repo=target)
        self.git("remote","remove","origin",repo=target)
        self.assertFalse((target/".loreactor/local").exists())
        config = target/".git/loreactor/checks.json"
        config.parent.mkdir()
        config.write_text(json.dumps(dict(schema="cross/1",parent="refs/heads/"+receiver,
                               repository="fixture/receiver",checks=[])))
        self.assertEqual(check_commit(target,repository="fixture/receiver",commit=joint)["status"],"failed")
        before = inspect_ref(joint,target)["operations"]
        restored = self.cli("restore","--ref",joint,repo=target)
        self.assertEqual(restored["imported"],len(before))
        received = self.cli("team-view","--ref",joint,"--publish",repo=target)
        self.assertTrue(received["published"])
        pages = {p["scope"]:p for p in received["view"]["pages"]}
        web = pages["web"]
        self.assertEqual((web["status"],web["selected"]),("held",old))
        self.assertEqual([fact["ref"] for fact in web["facts"]],["base"])
        self.assertCountEqual(web["disputes"][0]["heads"],["seven","fourteen"])
        self.assertFalse(web["allowed"]["publish"])
        self.assertTrue(pages["mobile"]["allowed"]["publish"])
        self.assertEqual(pages["mobile"]["facts"][0]["rules"],["21"])
        row = dict(trial["snapshot"](),commit=joint,resumed=joint,operations=digest(before),
                   restored=len(before),count=len(before),view=received["digest"],
                   reading=digest(received["reading"]),pages=list(pages.values()))
        with self.assertRaisesRegex(ValueError,"unrestricted page"):
            check_restore(row,deepcopy(row))
        self.assertEqual(before,inspect_ref(joint,target)["operations"])

    def test_old_receipt_cannot_cover_an_unobserved_failure(self):
        data = trial["trial"](7)
        self.assertTrue(check_delivery(data))
        for field,replacement in (("AssertionError","ImportError"),("test_T01_calendar_7","test_other"),
                                  ("failures=1","errors=1"),("Ran 1","Ran 0")):
            other = deepcopy(data)
            other["red"]["log"] = data["red"]["log"].replace(field,replacement)
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,"red assertion"):
                check_delivery(other)


    def test_red_cannot_claim_an_unobserved_success(self):
        row = trial["trial"](7)
        methods = row["methods"]+["test_T02_review"]
        log = row["red"]["log"].replace("Ran 1 test","Ran 2 tests")
        passed = "test_T02_review (__main__.Checks.test_T02_review) ... ok\n"
        self.assertEqual(red_signal(passed+log,methods),{"T01"})
        for prefix in ("",passed+passed,passed.replace(" ... ok"," ... skipped"),
                       passed.replace("test_T02_review","test_T02_other")):
            with self.subTest(prefix=prefix),self.assertRaises(ValueError):
                red_signal(prefix+log,methods)

    def test_measured_window_is_bound_to_the_correct_criterion(self):
        record = trial["trial"](7)
        subject = dict(id="R05",scope="review",revision="old",criterion="period")
        row, = record["outcomes"]
        row.update(subject,rule="rule",actual=7)
        rule = dict(subject,mode="objective",expected=7)
        def check(item,condition):
            return rounds["window"](item,{"rule":dict(kind="criterion",content=condition)})
        self.assertEqual(check(record,rule),7)
        for key,value in (("revision","new"),("scope","other"),("id","R99"),("actual",7.0)):
            bad = deepcopy(record)
            bad["outcomes"][0][key] = value
            with self.subTest(outcome=key),self.assertRaises(ValueError):
                check(bad,rule)
        for key,value in (("criterion","other"),("expected","7"),("mode","subjective")):
            with self.subTest(rule=key),self.assertRaises(ValueError):
                check(record,dict(rule,**{key:value}))

    def test_observation_phase_is_separate_from_the_test_file(self):
        prep = dict(op="prepare",plan="plan",task="task",task_version="version")
        use = dict(plan="plan",task="task",revision="request")
        command = "python3 -B -S docs/check.py"
        for phase,opposite in (("red","green"),("green","red")):
            obs = dict(phase=phase,task="task",preparation="prepare",revision="commit",command=command)
            att = dict(commit="commit",purpose="test",uses=[use],bindings={"plan#task":"version"},
                       path="docs/check.py")
            def verify(record,attachment):
                rounds["test_origin"](phase,record,attachment,prep,"request",command)
            with self.subTest(phase=phase):
                try:
                    for purpose in ("test",phase,"observation"):
                        verify(obs,dict(att,purpose=purpose))
                except ValueError as error:
                    self.assertEqual(str(error),"bootstrap: test provenance")
                    self.fail("a valid test attachment must follow its recorded execution phase")
                for key,value in (("purpose",opposite),("purpose","report"),("commit","earlier"),
                                  ("bindings",{"plan#task":"old"}),("path","docs/other.py"),
                                  ("uses",[dict(use,revision="old")]),("uses",[dict(use,task="other")])):
                    with self.subTest(key=key),self.assertRaisesRegex(ValueError,"test provenance"):
                        verify(obs,dict(att,**{key:value}))
                for key,value in (("phase",opposite),("task","other"),("preparation","other"),
                                  ("command","python3 -B -S docs/other.py")):
                    with self.subTest(key=key),self.assertRaisesRegex(ValueError,"test provenance"):
                        verify(dict(obs,**{key:value}),att)

    def test_partial_carry_over_is_not_a_fresh_round(self):
        observed = dict(revisions=["new"],conflicts=[],gaps=[],status="pending",
                        conditions=[dict(status="pending",current=[],evidence=[],criterion=name)
                                    for name in ("days","source")])
        def verify(page):
            rounds["unaccepted"](page,"new",{"source","days"})
        verify(observed)
        for key,value in (("current",["old"]),("evidence",["old"]),("status","passed")):
            changed = deepcopy(observed)
            changed["conditions"][0][key] = value
            with self.subTest(field=key),self.assertRaises(ValueError):
                verify(changed)
        with self.assertRaises(ValueError):
            verify(dict(observed,conditions=observed["conditions"][:1]))


if __name__=="__main__":
    unittest.main(verbosity=2)
