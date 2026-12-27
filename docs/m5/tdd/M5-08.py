"""The operator supplies original receipts. A favorable summary alone proves nothing."""
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
if find_spec("tools.bootstrap"):
    from tools.bootstrap import check_delivery, check_change, check_restore


def stamp(n):
    return format(n,"064x")


def trial(days):
    value = str(days)
    old = days==7
    prefix = "old" if old else "new"
    method = "test_T01_calendar_"+value
    failure = ("FAIL: "+method+" (__main__.Period."+method+")\nTraceback\n"
               "AssertionError: wrong date boundary\n\nRan 1 test in 0.2s\n\nFAILED (failures=1)\n")
    success = method+" (__main__.Period."+method+") ... ok\n\nRan 1 test in 0.1s\n\nOK\n"
    def observation(red):
        return dict(attempt=prefix+("-red" if red else "-green"),revision=stamp(days+int(not red)),
                    command="python3 period.py",test=stamp(days+25),exit=int(red),
                    log=failure if red else success,tests={"T01":"fail" if red else "pass"})
    return dict(source=prefix+"-source",requirement="R05",scope="review",days=days,
                revision=prefix,prior=[] if old else ["old"],plan=prefix+"-plan",
                task=prefix+"-task",task_version=stamp(days+9),approval=prefix+"-approval",
                spec=stamp(days+11),preparation=prefix+"-prepared",methods=[method],
                red=observation(True),green=observation(False),review=prefix+"-review",
                report=dict(ref=prefix+"-report",product=stamp(days+1),spec=stamp(days+11),
                            observation=prefix+"-green",status="DONE",final="pending_user"),
                outcomes=[dict(proof=prefix+".log",revision=prefix,product=stamp(days+1),
                               report=prefix+"-report",status="passed")])


def snapshot():
    return dict(commit=stamp(11),operations=stamp(12),binding=stamp(13),resumed=stamp(11),
                restored=38,count=38,published=True,reading=stamp(14),view=stamp(15),
                plans={"review":"DONE"},pages=[dict(id="R05",scope="review",selected=stamp(11),
                status="current",allowed={"publish":True},disputes=[])])


class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(find_spec("tools.bootstrap"),"missing bootstrap evidence check")

    def test_T01_green_cannot_stand_in_for_a_missing_source_or_review(self):
        original = trial(7)
        self.assertEqual(check_delivery(original),original["report"]["ref"])
        for field in ("source","approval","spec","preparation","methods","red","green","review","report","outcomes"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_delivery(dict(original,**{field:None}))
        for phase, key, value in [
            ("red","log","ERROR: missing module\nFAILED (errors=1)"),
            ("red","exit",0),("red","log",original["green"]["log"]),
            ("green","test",stamp(801)),("green","log","Ran 0 tests in 0s\nOK\n"),
            ("green","revision",original["red"]["revision"]),("green","command","true"),
            ("report","observation","earlier"),("report","spec",stamp(833)),
            ("report","final","accepted"),("report","product",stamp(888))]:
            row = deepcopy(original)
            row[phase][key] = value
            with self.subTest(phase=phase,key=key), self.assertRaises(ValueError):
                check_delivery(row)

    def test_T02_later_acceptance_needs_two_distinct_complete_rounds(self):
        a,b = trial(7),trial(14)
        saved = deepcopy(a)
        self.assertEqual(check_change(a,b,"pending"),["old-report","new-report"])
        for field in ("source","revision","approval","spec","review","plan","task_version","outcomes"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_change(a,dict(b,**{field:a[field]}),"pending")
        for field, value in (("prior",["unrelated"]),("days",7),("scope","another")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_change(a,dict(b,**{field:value}),"pending")
        reused = deepcopy(b)
        reused["outcomes"][0]["proof"] = "./"+a["outcomes"][0]["proof"]
        with self.assertRaises(ValueError):
            check_change(a,reused,"pending")
        with self.assertRaises(ValueError):
            check_change(a,b,"passed")
        self.assertEqual(a,saved)

    def test_T03_each_side_must_be_complete_consistent_and_unrestricted(self):
        first = snapshot()
        self.assertEqual(check_restore(first,deepcopy(first)),first["view"])
        for k in ("commit","resumed","operations","binding","view","reading","plans","pages","restored","count"):
            cold = dict(first,**{k:None})
            with self.subTest(key=k), self.assertRaises(ValueError):
                check_restore(first,cold)
        for field,bad in (("disputes",["same location"]),("selected",stamp(23)),
                          ("allowed",{"publish":False}),("status","blocked")):
            cold = deepcopy(first)
            cold["pages"][0][field] = bad
            with self.subTest(key=field),self.assertRaises(ValueError):
                check_restore(deepcopy(cold),cold)
        for key,bad in (("published",False),("restored",37),("pages",[]),("plans",{"review":"BLOCKED"})):
            row = dict(first,**{key:bad})
            with self.subTest(field=key), self.assertRaises(ValueError):
                check_restore(row,deepcopy(row))


if __name__=="__main__":
    unittest.main(verbosity=2)
