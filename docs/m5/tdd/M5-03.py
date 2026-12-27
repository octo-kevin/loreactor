"""A green row cannot cover a later failure, another spec or a different product."""
from hashlib import sha256
import json
import unittest

from task_fixture import TaskCase, time_at
from loreactor.delivery import handoff
from loreactor.errors import LoreactorError
from loreactor.gate import gate, observe, prepare, submit
from loreactor.outcomes import criterion, outcome
from loreactor.recheck import assess, resolve
from loreactor.workspace import event


class Evidence(TaskCase):
    proof = "receipts/period.json"

    def stage(self):
        self.approved()
        self.source = self.declared()
        self.put("specs/a.md", self.source)
        self.product = self.commit()
        self.first = prepare(self.work, self.request())
        self.light("red", "red", "prep", self.product, 2)

    def light(self, name, phase, prep, revision, minute):
        success = phase == "green"
        return observe(self.work, dict(expect=self.version(), op=name, phase=phase, preparation=prep,
                          revision=revision, command="verify period", tests={"T01": "pass" if success else "fail"},
                          exit=0 if success else 1, observed="7" if success else "0", at=time_at(minute)))

    def deliver(self):
        self.stage()
        self.light("green", "green", "prep", self.product, 3)
        self.report = dict(task="a", spec=self.first["spec"], inputs={}, command="verify period",
            revision=self.product, tdd={"T01": dict(status="green", evidence=self.proof)},
            acceptance={"A01": dict(status="passed", evidence=self.proof)},
            reviewer_type="tool", reviewer="fixture", verdict="accepted",
            handoff=dict(result="7", outputs={"item": self.proof}, limits=["isolated"]))
        result = submit(self.work, dict(expect=self.version(), op="report", preparation="prep",
                              observation="green", report=self.report, at=time_at(4)))
        self.assertEqual(result["status"], "DONE")

    def external(self):
        raw = json.dumps(self.report, indent=3, sort_keys=True) + "\n"
        self.put("reports/a.json", raw)
        self.commit()
        external = {"a": dict(outputs=["item"], report=sha256(raw.encode()).hexdigest())}
        self.approved(("b",), name="q", external=external)
        self.put("specs/b.md", self.declared("b", "q", a="a.md"))
        self.commit()
        self.assertEqual(prepare(self.work, self.request("b", "ready", "q", 5))["status"], "READY")

    def test_T01_reserialized_external_report_still_tracks_the_local_result(self):
        self.deliver()
        self.external()
        self.light("retest", "red", "prep", self.product, 6)
        self.assertEqual(gate(self.work, dict(plan="p", task="a"))["status"], "STALE")
        before = self.version()
        with self.subTest(entry="handoff"):
            ref = sha256((self.repo / "reports/a.json").read_bytes()).hexdigest()
            with self.assertRaisesRegex(LoreactorError, "STALE_REPORT"):
                handoff(self.work, dict(path="specs/a.md", expected=ref))
        with self.assertRaisesRegex(LoreactorError, "TASK_BLOCKED") as caught:
            prepare(self.work, self.request("b", "again", "q", 7))
        self.assertIn("STALE_REPORT", str(caught.exception.as_dict()))
        self.assertEqual(before, self.version())

    def test_T02_prepared_task_rechecks_inputs_before_observation(self):
        self.deliver()
        self.external()
        self.light("retest", "red", "prep", self.product, 6)
        before = self.version()
        with self.assertRaisesRegex(LoreactorError, "STALE_REPORT"):
            self.light("cannot-use", "red", "ready", self.git("rev-parse", "HEAD"), 7)
        self.assertEqual(before, self.version())

    def test_T02_later_attempt_on_the_same_version_revokes_the_previous_green(self):
        self.deliver()
        retry = prepare(self.work, self.request(op="retry", minute=5))
        self.assertEqual(retry["task_version"], self.first["task_version"])
        self.light("retest", "red", "retry", self.product, 6)
        self.assertEqual(gate(self.work, dict(plan="p", task="a"))["status"], "STALE")
        with self.assertRaisesRegex(LoreactorError, "OBSERVATION_MISMATCH"):
            submit(self.work, dict(expect=self.version(), op="obsolete", preparation="prep",
                   observation="green", report=self.report, at=time_at(7)))
        self.light("again", "green", "retry", self.product, 8)
        result = submit(self.work, dict(expect=self.version(), op="renewed", preparation="retry",
                       observation="again", report=self.report, at=time_at(9)))
        self.assertEqual(result["status"], "DONE")
        self.assertEqual(gate(self.work, dict(plan="p", task="a"))["report"], "renewed")

    def test_T03_restoring_head_does_not_repair_the_tested_revision(self):
        self.stage()
        self.put("specs/a.md", self.source.replace("period matches", "other contract"))
        wrong = self.commit()
        self.put("specs/a.md", self.source)
        restored = self.commit()
        with self.assertRaisesRegex(LoreactorError, "STALE_SPEC"):
            self.light("wrong", "green", "prep", wrong, 3)
        self.assertEqual(self.light("right", "green", "prep", restored, 4)["status"], "GREEN")

    def rule(self, key, rev):
        criterion(self.work, dict(op=key, expect=self.version(), id="R01", scope="web", revision=rev,
                  criterion="period", actor="reviewer", basis="zero exit", at=time_at(5), mode="objective", expected=0))

    def result(self, op, rule, proof, **kwargs):
        return outcome(self.work, dict(op=op, expect=self.version(), rule=rule, product=self.product,
            environment="test", observed="period check", proof=proof, actor="runner", role="tool",
            at=time_at(9), actual=0, **kwargs))

    def change(self, reuse=False):
        self.work.append([event("r2", "revision", dict(id="R01", target="R01", scope="web", status="confirmed",
                         rules=["7 days" if reuse else "14 days"], criteria=["period"], supersedes=["r"]))],
                         expect=self.version())
        self.rule("new", "r2")
        checks = assess(self.work, dict(expect=self.version(), op="assess", before="r", after="r2",
                        id="R01", scope="web", reason="verify period"))["checks"]
        for i, check in enumerate(checks):
            keep = reuse and check["subject"] == "old#evidence"
            resolve(self.work, dict(expect=self.version(), op="permit" if keep else f"close{i}",
                    check=check["ref"], scope=check["scope"], version=check["version"], actor="owner",
                    proof="check period and revision", decision="reuse" if keep else "invalidate"))

    def test_T04_path_spelling_cannot_renew_an_old_result(self):
        self.product = self.git("rev-parse", "HEAD")
        self.rule("past", "r")
        self.result("old", "past", self.proof)
        self.change()
        for proof in ("./" + self.proof, "receipts//period.json", "receipts/./period.json", "other/../receipts/period.json"):
            with self.assertRaisesRegex(LoreactorError, "RECHECK_REQUIRED", msg=proof):
                self.result("duplicate", "new", proof)
        self.assertNotIn("duplicate", self.work.frame()["operations"])
        self.assertEqual(self.result("fresh", "new", "receipts/14.json")["status"], "passed")

    def test_T04_only_the_report_mentions_the_old_proof(self):
        self.deliver()
        self.change()
        with self.assertRaisesRegex(LoreactorError, "RECHECK_REQUIRED"):
            self.result("alias", "new", self.proof)
        self.assertEqual(self.result("fresh", "new", "receipts/14.json")["status"], "passed")

    def test_T04_targeted_reuse_for_the_current_revision(self):
        self.product = self.git("rev-parse", "HEAD")
        self.rule("past", "r")
        self.result("old", "past", self.proof)
        self.change(reuse=True)
        actual = self.result("renew", "new", self.proof, reuse="old#evidence", clearance="permit")
        self.assertEqual(actual["status"], "passed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
