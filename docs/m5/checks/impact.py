"""Additional M5-04 checks. Run with python3 -B -S from the repository root."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

fixture = runpy.run_path("docs/m5/tdd/M5-04.py")
from loreactor import ci
from loreactor.codec import digest
from loreactor.eligibility import eligibility
from loreactor.recheck import rechecks, assess
from loreactor.tree_check import committed
from loreactor.team_view import rebuild
from loreactor.workspace import event, save

revision = fixture["revision"]


class Extra(unittest.TestCase):
    def setUp(self):
        self.c = fixture["Contract"]()
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)

    def test_two_hops_and_late_use(self):
        c = self.c
        c.start()
        c.add(revision("billing", "R70", depends=["week"]),
              revision("forecast", "R71", depends=["billing"]),
              revision("caption", "R72", display=["billing"]))
        c.replace()
        c.define("forecast", owner="R71", days=7)
        page = eligibility(c.work.frame(), "R71", "web", impacts=[])
        c.actions(page, False, "week")
        self.assertIn(["week","billing","forecast"], [r["path"] for r in page["reasons"]])
        c.denied("forecast", 7, "early")
        c.views(True, "R72")
        c.close(c.register())
        c.views(True, "R71")
        save(c.work, dict(op="added-note", id="R23", scope="web", expect=c.version(),
                          target="tooltip", refs=["week"], body="Still 7?"))
        c.views(False, subject="added-note")
        c.views(True, "R71")
        c.close(c.register("late-scan"))
        c.views(True)
        c.add(revision("month", days=30, supersedes=["fortnight"]))
        c.views(False, subject="week")
        c.views(False, owner="R71", subject="week")
        c.views(True, area="mobile")
        c.close(assess(c.work,dict(op="updated", id="R23", before="week", after="month",
                scope="web", reason="30 days", expect=c.version()))["checks"])
        c.views(True)
        c.views(True,"R71")
        self.assertEqual(c.record("forecast","new-approval",7)["status"], "passed")
        c.ci(c.freeze(),"passed")

    def test_missing_one_of_two_registrations(self):
        c = self.c
        c.start(("range", "copy"))
        c.add(event("multi", "note", dict(id="R23",scope="web",body="window and heading",
              uses=[dict(id="R23",scope="web",criterion=k) for k in ("copy","range")]), refs=["week"]))
        c.replace()
        c.define()
        c.freeze()
        checks = c.register()
        self.assertEqual({r["criterion"] for r in checks},{"range","copy"})
        c.close(checks)
        c.views(True)
        baseline = c.work.frame()["operations"]
        c.work = c.fresh("incomplete")
        key = next(r["ref"] for r in checks if r["criterion"]=="copy")
        partial = []
        for name in ("assessment",key,"close-"+key):
            row = baseline[name]
            body = dict(row["content"])
            if name=="assessment":
                body["checks"]=[key]
            partial.append(event(name,row["kind"],body,refs=row["refs"],change=row.get("change_id")))
        c.add(*partial)
        self.assertFalse(rechecks(c.work,{})["pending"])
        c.views(False,subject="multi")
        c.denied("fortnight",14,"missing")
        c.ci(c.freeze(),"failed","multi")
        extra = c.register("remaining")
        self.assertEqual([r["criterion"] for r in extra],["range"])
        c.close(extra)
        c.views(True)
        c.ci(c.freeze(),"passed")

    def test_clearance_field_mismatch_and_review_recovery(self):
        c = self.c
        c.start()
        save(c.work,dict(op="basis", id="R23", scope="web", expect=c.version(),
                         target="tooltip", refs=["week"], body="7"))
        c.replace()
        checks=c.register()
        self.assertEqual(len(checks),1)
        c.close(checks)
        good=c.work.frame()
        ref=checks[0]["ref"]
        c.actions(eligibility(good,"R23","web"),True)
        for field, value in (("id","R99"),("version","older"),("reviewed_version","older"),
                             ("actor",""),("subject","other"),("proof",""),("scope","mobile"),
                             ("reviewed_scope","mobile"),("criterion","wrong"),("check","wrong")):
            with self.subTest(field=field):
                invalid=deepcopy(good)
                invalid["operations"]["close-"+ref]["content"][field]=value
                c.actions(eligibility(invalid,"R23","web"),False,ref)
                c.actions(eligibility(invalid,"R23","mobile"),True)
        through=c.freeze()
        current=ci.check_commit(c.repo, repository="fixture/calendar", commit=through, watch=["docs"])
        self.assertTrue(ci.valid(current))
        self.assertFalse(ci.valid(current,historical=True))
        self.assertEqual(current["tree_check"], committed(c.repo,through,watch=["docs"]))

    def test_unknown_scope_tokens_and_incomplete_plan_bindings(self):
        c = self.c
        c.start()
        c.replace()
        c.add(event("unknown-note", "note", dict(id="R23",scope="?",body="old"), refs=["week"]),
              event("unbound-plan", "plan", dict(tasks={"p":{"criteria":[dict(id="R23", revision="fortnight",
                    scope="web", criterion="range")]}}), refs=["week"]))
        verdict = eligibility(c.work.frame(),"R23","web")
        self.assertEqual({r["ref"] for r in verdict["reasons"] if r.get("problem")=="UNKNOWN_SCOPE"},
                         {"unknown-note","unbound-plan"})

    def test_parent_only_team_view_and_independent_use_of_shared_material(self):
        c = self.c
        c.start()
        c.add(revision("other", "R88"),
              event("two-users", "note", dict(id="R23", scope="web", body="two calendars",
                    uses=[dict(id="R23", revision="week", scope="web", criterion="range"),
                          dict(id="R88", revision="other", scope="web", criterion="range")]),
                    refs=["week","other"]))
        c.freeze()
        c.replace()
        c.freeze()
        c.parent_only()
        def page(owner):
            return rebuild(c.repo, identifiers=[owner], scope="web", publish=True)
        self.assertFalse(page("R23")["published"])
        self.assertTrue(page("R88")["published"])
        checks = c.register()
        self.assertEqual([(r["id"],r["subject"]) for r in checks],[("R23","two-users")])
        c.close(checks)
        c.freeze()
        self.assertTrue(page("R23")["published"])
        self.assertEqual(page("R23")["view"]["pages"][0]["status"], "current")

    def test_archive_cannot_grant_current_permission(self):
        def reports(x):
            if isinstance(x,list):
                for value in x:
                    yield from reports(value)
            if isinstance(x,dict):
                if x.get("schema")=="ci/1" and "tree_check" in x:
                    yield x
                else:
                    for value in x.values():
                        yield from reports(value)
        count=0
        for task in ("10","11","13"):
            original=json.loads(Path(f"docs/m4/evidence/M4-{task}.json").read_text())
            for report in reports(original):
                self.assertFalse(ci.valid(report))
                self.assertTrue(ci.valid(report,historical=True))
                swapped=deepcopy(report)
                swapped["tree_check"]["rule"]="tree-check/3"
                swapped["digest"]=digest({k:v for k,v in swapped.items() if k!="digest"})
                self.assertFalse(ci.valid(swapped,historical=True))
                self.assertFalse(ci.valid(swapped))
                count+=1
        self.assertEqual(count,13)


if __name__ == "__main__":
    unittest.main(verbosity=2)
