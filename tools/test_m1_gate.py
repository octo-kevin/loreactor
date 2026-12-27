"""Offline tests of the planning gate. All reports are temporary fixtures."""

import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from .m1_gate import Plan, ROOT, digest
else:
    from m1_gate import Plan, ROOT, digest


class GateTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(ROOT / "specs", self.root / "specs")
        (self.root / "reports").mkdir()
        self.plan = Plan(self.root)

    def put(self, report):
        path = self.root / "reports" / (report["task"] + ".json")
        path.write_text(json.dumps(report), encoding="utf-8")

    def passed(self, name):
        report = self.plan.prepare(name)["report"]
        report.update(revision="fixture-v1", command="fixture command", verdict="accepted",
                      reviewer="fixture reviewer", reviewer_type="human")
        for row in report["tdd"].values():
            row.update(status="green", evidence="fixture assertion passed")
        for row in report["acceptance"].values():
            row.update(status="passed", evidence="fixture observation")
        handoff = report["handoff"]
        handoff["result"] = "delivered " + name
        for key in handoff["outputs"]:
            handoff["outputs"][key] = name + "/" + key
        return report

    def test_only_root_is_ready_without_reports(self):
        ready = [t for t in self.plan.order if self.plan.status(t)[0] == "READY"]
        self.assertEqual(ready, ["M1-01"])
        self.assertEqual(set(self.plan.order), {f"M1-{i:02}" for i in range(1, 22)})
        with self.assertRaises(ValueError):
            self.plan.prepare("M1-07")

    def test_diagram_and_terminal_task_cover_the_same_graph(self):
        guide = (ROOT / "README.md").read_text(encoding="utf-8")
        edges = re.findall(r'^    S(\d+)(?:\[.*?\])? --> S(\d+)', guide, re.M)
        self.assertEqual({(f"M1-{a}", f"M1-{b}") for a, b in edges},
                         {(p, t) for t, s in self.plan.specs.items() for p in s.needs})
        self.assertEqual(set(self.plan.specs) - {f"M1-{a}" for a, _ in edges}, {"M1-21"})
        first = {f"M1-{i:02}" for i in range(1, 14)}
        self.assertEqual(first - {f"M1-{a}" for a, b in edges if f"M1-{b}" in first}, {"M1-13"})

    def test_red_and_unrun_evidence_stay_blocked(self):
        first = self.plan.prepare("M1-01")["report"]
        self.put(first)
        self.assertEqual(self.plan.status("M1-01")[0], "PENDING")
        first.update(revision="fixture", command="fixture command")
        first["tdd"]["T01"].update(status="red", evidence="expected assertion failed")
        self.put(first)
        self.assertEqual(self.plan.status("M1-01")[0], "RED")
        with self.assertRaisesRegex(ValueError, "M1-01=RED"):
            self.plan.prepare("M1-02")

    def test_all_declared_handoffs_are_named_in_the_child_sdd(self):
        for name, spec in self.plan.specs.items():
            body = (self.root / "specs" / (name + ".md")).read_text(encoding="utf-8")
            upstream = body.split("## 上文")[1].split("## 任务边界")[0]
            for parent in spec.needs:
                for output in self.plan.specs[parent].outputs:
                    self.assertIn(f"`{output}`", upstream, name)

    def test_every_parent_must_pass_and_its_real_handoff_is_the_input(self):
        self.put(self.passed("M1-01"))
        self.put(self.passed("M1-02"))
        self.put(self.passed("M1-03"))
        self.assertEqual(self.plan.status("M1-07")[0], "BLOCKED")
        self.put(self.passed("M1-06"))
        with patch("subprocess.Popen", side_effect=AssertionError("must not run tests")):
            data = self.plan.prepare("M1-07")
        self.assertEqual(set(data["upstream"]), {"M1-02", "M1-03", "M1-06"})
        self.assertEqual(data["upstream"]["M1-06"]["outputs"]["extract"], "M1-06/extract")
        self.assertEqual(data["upstream"]["M1-02"]["result"], "delivered M1-02")
        self.assertEqual(data["upstream"]["M1-03"]["revision"], "fixture-v1")

    def test_coverage_waits_for_handoff_and_both_analysis_paths(self):
        for task in self.plan.order:
            if task == "M1-13":
                break
            self.put(self.passed(task))
        with self.assertRaisesRegex(ValueError, "M1-13=READY"):
            self.plan.prepare("M1-14")
        self.put(self.passed("M1-13"))
        first = self.plan.prepare("M1-14")
        self.assertEqual(set(first["upstream"]), {"M1-01", "M1-13"})
        self.assertEqual(first["upstream"]["M1-13"]["outputs"]["recovery"], "M1-13/recovery")

        red = self.passed("M1-14")
        red["tdd"]["T01"].update(status="red", evidence="fragment missing")
        self.put(red)
        for task in ("M1-15", "M1-16"):
            with self.assertRaisesRegex(ValueError, "M1-14=RED"):
                self.plan.prepare(task)
        self.put(self.passed("M1-14"))
        self.put(self.passed("M1-16"))
        self.assertEqual(self.plan.status("M1-17")[0], "BLOCKED")
        self.assertEqual(self.plan.status("M1-18")[0], "READY")
        self.put(self.passed("M1-18"))
        with self.assertRaisesRegex(ValueError, "M1-17=BLOCKED"):
            self.plan.prepare("M1-19")
        self.put(self.passed("M1-15"))
        self.put(self.passed("M1-17"))
        self.assertEqual(set(self.plan.prepare("M1-19")["upstream"]), {"M1-09", "M1-17", "M1-18"})

    def test_coverage_review_and_final_handoff_need_their_own_acceptance(self):
        for task in self.plan.order:
            report = self.passed(task)
            if task in ("M1-18", "M1-21"):
                for reviewer in ("tool", "delegated_agent"):
                    self.put({**report, "reviewer_type": reviewer})
                    self.assertEqual(self.plan.status(task)[0], "INVALID")
            self.put(report)
        self.assertEqual(self.plan.status("M1-21")[0], "DONE")
        self.put({**self.passed("M1-15"), "revision": "updated lineage"})
        self.assertEqual(self.plan.status("M1-17")[0], "INVALID")
        self.assertEqual(self.plan.status("M1-18")[0], "DONE")
        self.assertEqual(self.plan.status("M1-21")[0], "BLOCKED")

    def test_success_cannot_be_inferred_from_a_summary(self):
        for field, value in (("verdict", "pending"), ("tdd", {}), ("acceptance", {}),
                             ("reviewer", ""), ("revision", ""), ("command", ""),
                             ("task", "M1-02"), ("spec", "wrong"), ("handoff", {})):
            with self.subTest(field=field):
                report = self.passed("M1-01")
                report[field] = value
                path = self.root / "reports/M1-01.json"
                path.write_text(json.dumps(report), encoding="utf-8")
                self.assertEqual(self.plan.status("M1-02")[0], "BLOCKED")
        for bucket, key, field, value in (
            ("tdd", "T01", "status", "red"), ("tdd", "T02", "status", "skipped"),
            ("tdd", "T01", "evidence", ""), ("acceptance", "A01", "status", "failed"),
            ("acceptance", "A01", "evidence", " ")):
            report = self.passed("M1-01")
            report[bucket][key][field] = value
            self.put(report)
            with self.assertRaises(ValueError):
                self.plan.prepare("M1-02")
        report = self.passed("M1-01")
        del report["tdd"]["T04"]
        self.put(report)
        self.assertNotEqual(self.plan.status("M1-01")[0], "DONE")
        report = self.passed("M1-01")
        report["handoff"]["outputs"]["reader"] = ""
        self.put(report)
        self.assertNotEqual(self.plan.status("M1-01")[0], "DONE")

    def test_green_requires_independent_acceptance_and_human_when_specified(self):
        report = self.passed("M1-01")
        report["verdict"] = "pending"
        self.put(report)
        self.assertEqual(self.plan.status("M1-01")[0], "GREEN")
        self.assertEqual(self.plan.status("M1-06")[0], "BLOCKED")
        self.put(self.passed("M1-01"))
        report = self.passed("M1-06")
        report["reviewer_type"] = "tool"
        self.put(report)
        self.assertNotEqual(self.plan.status("M1-06")[0], "DONE")

    def test_delegation_binds_the_specific_review_without_claiming_human_acceptance(self):
        self.put(self.passed("M1-01"))
        report = self.passed("M1-06")
        report["reviewer_type"] = "delegated_agent"
        self.put(report)
        self.assertNotEqual(self.plan.status("M1-06")[0], "DONE")
        reviews = self.root / "reviews"
        reviews.mkdir()
        mandate = dict(tasks={"M1-06": report["spec"]}, author="user", instruction="One run",
                       starts="2026-12-26T15:46:00+00:00", ends="2026-12-26T21:00:00+00:00")
        review = {key: report[key] for key in ("task", "reviewer", "revision", "inputs", "spec")}
        review.update(reviewed_at="2026-12-26T16:00:00+00:00", final="pending_user",
                      findings={"A01": "compared against original"}, verdict="accepted")

        def save():
            for name, data, field in (("mandate", mandate, "mandate"), ("M1-06", review, "review")):
                raw = json.dumps(data).encode()
                (reviews / (name + ".json")).write_bytes(raw)
                report[field] = digest(raw)
            self.put(report)

        save()
        self.assertEqual(self.plan.status("M1-06")[0], "DONE")

        # A later grant must not invalidate the earlier grant or its accepted reports.
        registry = self.root / "mandates"
        registry.mkdir()
        original = report["mandate"]
        raw = json.dumps({**mandate, "instruction": "Next review"}).encode()
        new = digest(raw)
        other = registry / (new + ".json")
        other.write_bytes(raw)
        report["mandate"] = new
        self.put(report)
        self.assertEqual(self.plan.status("M1-06")[0], "DONE")
        other.write_bytes(raw + b" ")
        self.assertEqual(self.plan.status("M1-06")[0], "INVALID")
        report["mandate"] = original
        self.put(report)
        self.assertEqual(self.plan.status("M1-06")[0], "DONE")
        for field, value in (("revision", "another"), ("findings", {}), ("final", "approved"),
                             ("reviewed_at", "2026-12-27T01:00:00+00:00"), ("reviewed_at", "bad")):
            old = review[field]
            review[field] = value
            save()
            self.assertEqual(self.plan.status("M1-06")[0], "INVALID")
            review[field] = old
        mandate["tasks"] = {}
        save()
        self.assertEqual(self.plan.status("M1-06")[0], "INVALID")
        (reviews / "mandate.json").unlink()
        self.assertEqual(self.plan.status("M1-06")[0], "INVALID")

    def test_replacing_an_accepted_input_invalidates_descendants(self):
        for name in self.plan.order:
            self.put(self.passed(name))
        self.assertEqual(self.plan.status("M1-13")[0], "DONE")
        changed = self.passed("M1-02")
        changed["revision"] = "fixture-v2"
        self.put(changed)
        self.assertEqual(self.plan.status("M1-07")[0], "INVALID")
        self.assertEqual(self.plan.status("M1-13")[0], "BLOCKED")
        self.assertEqual(self.plan.status("M1-21")[0], "BLOCKED")
        self.assertEqual(self.plan.status("M1-08")[0], "DONE")

    def test_unreadable_reports_and_stale_spec_do_not_unlock(self):
        path = self.root / "reports/M1-01.json"
        for invalid in ("{", "null", '{"task":"M1-01","task":"M1-01"}'):
            path.write_text(invalid, encoding="utf-8")
            self.assertEqual(self.plan.status("M1-02")[0], "BLOCKED")
        self.put(self.passed("M1-01"))
        with (self.root / "specs/M1-01.md").open("a", encoding="utf-8") as spec:
            spec.write("\nChanged contract\n")
        self.assertEqual(Plan(self.root).status("M1-01")[0], "INVALID")

    def test_graph_rejects_unknown_duplicate_self_and_cyclic_dependencies(self):
        path = self.root / "specs/M1-01.md"
        original = path.read_text(encoding="utf-8")
        for needs in (["M1-99"], ["M1-01"], ["M1-02"], ["M1-02", "M1-02"]):
            modified = original.replace('"needs":[]', '"needs":' + json.dumps(needs))
            links = " ".join(f"[{name}]({name}.md)" for name in needs)
            path.write_text(modified.replace("起点没有前驱", links), encoding="utf-8")
            with self.assertRaises(ValueError):
                Plan(self.root)


if __name__ == "__main__":
    unittest.main()
