"""M5-04. Observe the same replacement through reads, writes and frozen Git trees."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import RepoCase
from loreactor.ci import check_commit
from loreactor.context import context
from loreactor.cross import inspect
from loreactor.eligibility import eligibility
from loreactor.errors import LoreactorError
from loreactor.gate import prepare, observe, submit
from loreactor.impact import impact
from loreactor.outcomes import criterion, outcome, outcomes
from loreactor.planning import plan, review_plan
from loreactor.recheck import assess, rechecks, resolve
from loreactor.specification import spec
from loreactor.workspace import Workspace, event, resume, save

AT = "2026-12-27T17:00:00+08:00"
PROJECT = "fixture/calendar"


def revision(op, owner="R23", area="web", days=7, criteria=("range",), **extra):
    return event(op, "revision", dict(id=owner, target=owner, scope=area, status="confirmed",
                 criteria=list(criteria), rules=[f"{days} days"], **extra))


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        self.put(".gitignore", ".loreactor/local/\n")
        self.commit()
        self.work = Workspace(self.repo)

    def start(self, criteria=("range",)):
        self.add(revision("week", criteria=criteria), revision("phone", area="mobile"))

    def add(self, *rows):
        self.work.append(list(rows), expect=self.version())

    def version(self):
        return self.work.frame()["version"]

    def freeze(self):
        result = self.work.seal()
        self.assertEqual(result["state"], "sealed", result)
        self.git("add", "--", ".loreactor/records", repo=self.work.repo)
        self.git("commit", "-qm", "test-freeze local impact", repo=self.work.repo)
        return self.git("rev-parse", "HEAD", repo=self.work.repo)

    def fresh(self, name):
        root = self.base / name
        self.git("worktree", "add", "-q", "--detach", str(root), repo=self.work.repo)
        self.assertFalse((root / ".loreactor/local").exists())
        return Workspace(root, defer=True)

    def parent_only(self):
        config = dict(schema="cross/1", parent="refs/heads/"+self.branch, repository=PROJECT, checks=[])
        self.put(".git/loreactor/checks.json", json.dumps(config))

    def replace(self):
        self.add(revision("fortnight", days=14, supersedes=["week"]))

    def define(self, ref="fortnight", area="web", days=14, owner="R23"):
        criterion(self.work, dict(op="rule-"+ref, expect=self.version(), id=owner, revision=ref,
                  scope=area, criterion="range", mode="objective", expected=days,
                  actor="editor", at=AT, basis="calendar window"))

    def record(self, ref, op, days, **extra):
        return outcome(self.work, dict(op=op, expect=self.version(), rule="rule-"+ref,
                       product="build-"+ref, environment="UTC", observed=str(days), proof=op+".txt",
                       actor="fixture", role="tool", at=AT, actual=days, **extra))

    def denied(self, ref, days, op):
        before = self.work.frame()["operations"]
        reason = None
        try:
            self.record(ref, op, days)
        except LoreactorError as error:
            self.assertTrue(error.details.get("reasons"), error.as_dict())
            reason = error.code
        added = self.work.frame()["operations"].keys() - before.keys()
        self.assertEqual((reason, added), ("ACTION_RESTRICTED", set()),
                         "a refusal requires an explanation and no new outcome or evidence")

    def actions(self, answer, allowed, subject=None):
        for verb in ("implement", "accept", "publish"):
            self.assertIs(answer["allowed"][verb], allowed, (verb, answer["reasons"]))
        for verb in ("read", "review", "supplement"):
            self.assertTrue(answer["allowed"][verb])
        if not allowed:
            self.assertTrue(any("accept" in r["actions"] and r["remedy"]
                                for r in answer["reasons"]), answer["reasons"])
        if subject:
            self.assertIn(subject, str(answer["reasons"]))

    def views(self, allowed, owner="R23", area="web", subject=None):
        frame = self.work.frame()
        for name, page in [
            ("context", context(frame, owner, scope=area)),
            ("resume", resume(self.work, dict(id=owner, scope=area))),
            ("eligibility", eligibility(frame, owner, area)),
        ]:
            with self.subTest(view=name, owner=owner, area=area, expected=allowed):
                self.assertEqual(page["version"], frame["version"])
                self.actions(page, allowed, subject)

    def ci(self, sha, expected, subject=None):
        # Isolate committed action checks from intake checks of the fixture's initial files.
        report = check_commit(self.repo, repository=PROJECT, commit=sha, watch=["docs"])
        self.assertEqual(report["status"], expected, report["problems"])
        if subject:
            self.assertIn(subject, str(report["problems"]))

    def register(self, op="assessment"):
        return assess(self.work, dict(op=op, expect=self.version(), id="R23", scope="web",
                      before="week", after="fortnight", reason="14 replaces 7"))["checks"]

    def close(self, checks):
        self.assertTrue(checks)
        for row in checks:
            resolve(self.work, dict(op="close-"+row["ref"], expect=self.version(),
                    check=row["ref"], scope=row["scope"], version=row["version"],
                    decision="invalidate", actor="editor", proof="discard old assumption"))

    def draft(self, op, ref, owner="R23", **extra):
        task = dict(id="window", stage="calendar", goal="show range", human=False,
                    allow=["calendar.py"], keep=["mobile"], inputs={}, outputs=["view"],
                    criteria=[dict(id=owner, revision=ref, scope="web", criterion="range")])
        stage = dict(id="calendar", goal="calendar", excludes=["mobile"], outputs=["view"],
                     entry=["window"], exit=["window"])
        return plan(self.work, dict(op=op, expect=self.version(), batch="calendar",
                    tasks=[task], milestones=[stage], **extra))

    def approve(self, page):
        return review_plan(self.work, dict(op=page["op"]+"-approved", expect=self.version(),
                           plan=page["op"], plan_version=page["plan_version"], actor="editor",
                           reply="web only", approve=["window"], rework=[], at=AT))

    def test_T01_one_old_note_cannot_authorize_a_new_pass(self):
        self.start()
        save(self.work, dict(op="dated-note", expect=self.version(), id="R23", scope="web",
             target="calendar-copy", refs=["week"], body="Use 7 days"))
        self.replace()
        self.define()
        self.define("phone", "mobile", 7)
        self.views(True, area="mobile")
        self.assertEqual(self.record("phone", "mobile-pass", 7)["status"], "passed")
        self.freeze()
        self.views(False, subject="dated-note")
        with self.subTest(stage="unregistered write"):
            self.denied("fortnight", 14, "premature")
        # Resume from the sealed version even if the defect wrote a spurious pass.
        self.work = self.fresh("review")
        checks = self.register()
        self.assertIn("dated-note", {row["subject"] for row in checks})
        self.views(False)
        self.denied("fortnight", 14, "still-pending")
        self.close(checks)
        self.views(True)
        self.assertEqual(self.record("fortnight", "verified", 14)["status"], "passed")

    def test_T01_new_plan_consuming_old_dependency_requires_assessment_even_on_ci(self):
        self.start()
        self.add(revision("consumer", "R22", depends=["week"]),
                 revision("display", "R21", display=["week"]),
                 revision("archive", "R20", historical=["week"]))
        self.replace()
        self.define("consumer", days=7, owner="R22")
        sha = self.freeze()
        self.assertIn("consumer", {i["ref"] for i in impact(self.work.frame(), "week", "fortnight")["review"]})
        for owner in ("R20", "R21"):
            self.views(True, owner)
        self.views(False, "R22", subject="week")
        with self.subTest(stage="frozen dependency"):
            self.ci(sha, "failed", "consumer")
        with self.subTest(stage="consumer write"):
            self.denied("consumer", 7, "unreviewed-use")
        self.work = self.fresh("planning")
        draft = self.draft("new-work", "consumer", "R22")
        with self.assertRaises(LoreactorError) as blocked:
            self.approve(draft)
        self.assertEqual(blocked.exception.code, "RECHECK_REQUIRED")
        self.close(self.register())
        self.views(True, "R22")
        self.assertTrue(self.approve(draft)["tasks"]["window"]["ready"])
        self.ci(self.freeze(), "passed")

    def test_T02_known_plan_scope_survives_cold_read_but_an_unbound_use_does_not(self):
        self.start()
        self.assertTrue(self.approve(self.draft("plan-web", "week"))["tasks"]["window"]["ready"])
        self.replace()
        checks = self.register()
        self.assertIn("plan-web#window", {row["subject"] for row in checks})
        self.close(checks)
        self.assertFalse(rechecks(self.work, {})["pending"])
        self.ci(self.freeze(), "passed")
        self.work = self.fresh("cold")
        self.assertFalse(rechecks(self.work, {})["pending"])
        self.views(True)
        self.add(event("unbound", "note", dict(id="R23", body="7 days"), refs=["week"]))
        self.close(self.register("added-use"))
        self.assertFalse(rechecks(self.work, {})["pending"])
        self.views(False, subject="unbound")
        self.ci(self.freeze(), "failed", "unbound")

    def test_T03_parent_only_wrong_criterion_cannot_discharge_local_or_cross_tree_check(self):
        self.start(("range", "copy"))
        self.add(event("shared", "task", dict(id="R23", scope="web", target="calendar",
                 status="planned", depends=["week"], uses=[
                     dict(id="R23", scope="web", revision="week", criterion=k)
                     for k in ("copy", "range")])))
        self.define("week", days=7)
        self.define("phone", "mobile", 7)
        self.freeze()
        earlier = self.fresh("earlier")
        self.actions(eligibility(earlier.frame(), "R23", "web"), True)
        self.replace()
        self.define()
        all_checks = self.register()
        checks = {row["criterion"]:row for row in all_checks if row["subject"] == "shared"}
        self.assertEqual(set(checks), {"copy", "range"})
        self.close([row for row in all_checks if row != checks["copy"]])
        self.views(False)
        self.denied("fortnight", 14, "partial")
        self.freeze()
        # Obtain the same valid record on the same parent snapshot, then vary only its criterion.
        correct = self.fresh("correct")
        self.work = correct
        self.close([checks["copy"]])
        key = "close-"+checks["copy"]["ref"]
        valid = self.work.frame()["operations"][key]
        self.views(True)
        self.assertEqual(self.record("fortnight", "correct-pass", 14)["status"], "passed")
        self.work = Workspace(self.repo)
        self.add(event(key, "clearance", dict(valid["content"], criterion="range"),
                       refs=valid["refs"], change=valid["change_id"]))
        bad = self.freeze()
        self.ci(bad, "failed", "INVALID_CLEARANCE")
        self.views(False, subject=checks["copy"]["ref"])
        self.parent_only()
        self.work = earlier
        answer = inspect(earlier.repo, "R23", "web")
        self.assertEqual(answer["cross"]["tip"], bad)
        with self.subTest(stage="parent has no required CI"):
            self.actions(answer, False, checks["copy"]["ref"])
        self.actions(inspect(earlier.repo, "R23", "mobile"), True)
        self.assertEqual(self.record("phone", "unrelated", 7)["status"], "passed")
        self.denied("week", 7, "invalid-release")

    def test_T04_completed_week_keeps_result_and_new_fortnight_needs_its_own_plan_and_proof(self):
        self.start()
        self.define("week", days=7)
        old = self.approve(self.draft("initial", "week"))
        doc = spec(self.work, dict(plan="initial", task="window", links={}, outputs={"view":"7 days"},
                   red_green=[dict(id="T01", red="empty", green="seven dates")],
                   acceptance=[dict(id="A01", condition="seven dates")]))
        self.put("window.md", doc["markdown"])
        product = self.commit()
        ready = prepare(self.work, dict(op="ready", expect=self.version(), plan="initial",
                        task="window", path="window.md", at=AT))
        for phase, code, status in [("red", 1, "fail"), ("green", 0, "pass")]:
            observe(self.work, dict(op=phase, expect=self.version(), preparation="ready", phase=phase,
                    revision=product, command="count dates", exit=code, tests={"T01":status},
                    observed=status, at=AT))
        report = dict(task="window", spec=ready["spec"], inputs={}, command="count dates",
                      revision=product, tdd={"T01":dict(status="green", evidence="7 dates")},
                      acceptance={"A01":dict(status="passed", evidence="calendar fixture")},
                      reviewer_type="tool", reviewer="fixture", verdict="accepted",
                      handoff=dict(result="seven", outputs={"view":"7 days"}, limits=["web"]))
        done = submit(self.work, dict(op="report", expect=self.version(), preparation="ready",
                      observation="green", report=report, at=AT))
        self.assertEqual(done["status"], "DONE")
        first = outcome(self.work, dict(op="original-pass", expect=self.version(), rule="rule-week",
                        product=product, environment="UTC", observed="7", proof="seven.txt",
                        actor="fixture", role="tool", at=AT, actual=7, report="report"))
        self.assertEqual(first["status"], "passed")
        self.assertEqual(outcomes(self.work, dict(id="R23", scope="web"))["status"], "passed")
        self.freeze()
        original = self.work.frame()["operations"]
        self.replace()
        self.define()
        self.close(self.register())
        self.assertFalse(rechecks(self.work, {})["pending"])
        self.assertEqual(outcomes(self.work, dict(id="R23", scope="web"))["status"], "pending")
        new = self.draft("next-plan", "fortnight", prior="initial")
        task = new["tasks"]["window"]
        self.assertNotEqual(task["task_version"], old["tasks"]["window"]["task_version"])
        self.assertFalse(task["ready"])
        self.assertEqual([r.get("ref") for r in task["gaps"]], [],
                         "resolved old plan still blocks its successor")
        self.assertTrue(self.approve(new)["tasks"]["window"]["ready"])
        self.assertEqual(outcomes(self.work, dict(id="R23", scope="web"))["status"], "pending")
        self.assertEqual(self.record("fortnight", "second-pass", 14)["status"], "passed")
        self.ci(self.freeze(), "passed")
        self.work = self.fresh("restored")
        restored = self.work.frame()["operations"]
        for op in ("report", "report#check", "original-pass", "original-pass#evidence"):
            self.assertEqual(restored[op], original[op])
        self.assertEqual(restored["second-pass"]["content"]["revision"], "fortnight")
        self.assertEqual(outcomes(self.work, dict(id="R23", scope="web"))["status"], "passed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
