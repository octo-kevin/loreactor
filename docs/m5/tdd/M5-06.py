"""Offline first-document, recovery and worktree-switch contracts."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import RepoCase


GUIDE = "docs/guide.md"
TEXT = "离线预览仅展示最近七日的记录。\n"
AT = "2026-12-27T23:00:00+08:00"


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        self.cli("project", "init")
        self.start = self.commit()
        self.local = self.repo / ".loreactor/local"
        self.db = self.local / "journal.sqlite3"
        self.policy = ("--base", self.start, "--watch", "docs")

    def state(self):
        files = [self.repo / ".git/index", *self.local.rglob("*")]
        return {p: p.read_bytes() for p in files if p.is_file()}

    def read(self, *args, **kwargs):
        before = self.state()
        try:
            return self.cli(*args, **kwargs)
        finally:
            self.assertEqual(self.state(), before, args)

    def stage(self, path, text):
        self.put(path, text)
        self.git("add", "--", path)
        return self.git("rev-parse", ":" + path)

    def inspect(self, *batch, blocked=None):
        result = self.read("inspect-tree", "--staged", *self.policy, *batch,
                           error="TREE_CHECK_FAILED" if blocked else None)
        if blocked:
            report = result["report"]
            self.assertTrue(report["selection"]["passed"], report)
            self.assertIn(("UNREVIEWED_MATERIAL", blocked),
                          [(p["code"], p.get("path")) for p in report["tree_check"]["problems"]])
            return
        self.assertTrue(result["passed"], result)
        return result["tree_check"]

    def seal(self):
        result = self.cli("work", "seal")
        self.assertEqual(result["state"], "sealed", result)
        self.assertEqual(len(result["batches"]), 1)
        self.git("add", "--", ".loreactor/records")
        return "--batch", result["batches"][0]

    def commit_checked(self, batch):
        expected = self.inspect(*batch)
        self.git("commit", "-qm", "test-preserve checked batch")
        tip = self.git("rev-parse", "HEAD")
        actual = self.read("inspect-tree", "--ref", tip, *self.policy)
        self.assertEqual(actual["tree_check"], expected)
        return tip

    def collect(self, op, oid, **kwargs):
        request = dict(op=op, origin="repo", locator=GUIDE, purpose="参考", context="首次资料",
                       at=AT, requirements=["R01"], version=oid,
                       expect=self.read("work", "resume")["version"])
        if op == "pinned":
            request["prior"] = "staged"
        return self.cli("work", "collect", data=request, **kwargs)

    def test_T01_index_reference_then_pin_analyze_and_review_the_commit(self):
        oid = self.stage(GUIDE, TEXT)
        self.inspect(blocked=GUIDE)
        self.put(GUIDE, "未暂存的其他内容\n")
        first = self.collect("staged", oid)
        original = self.cli("work", "get", data={"op": first["original"]})
        self.assertEqual(original["content"]["identity"], sha256(TEXT.encode()).hexdigest())
        self.assertEqual(original["sources"], [{"path": GUIDE, "version": oid}])
        self.assertTrue(first["gap"])
        self.assertEqual(first["fragments"], [])
        tip = self.commit_checked(self.seal())
        self.assertEqual(self.git("rev-parse", tip + ":" + GUIDE), oid)
        self.assertEqual((self.repo / GUIDE).read_text(), "未暂存的其他内容\n")
        trace = self.read("query", "trace", "staged")
        self.assertEqual(trace["nodes"]["staged"]["originals"][0]["error"], "UNPINNED_SOURCE")
        scan = self.read("legacy", "scan", self.start)
        self.assertEqual(len(scan["items"]), 1)
        key = scan["items"][0]["key"]
        self.assertEqual(scan["blocking"], [key])

        pinned = self.collect("pinned", oid)
        self.assertEqual(pinned["original"], first["original"])
        self.assertIsNone(pinned["gap"])
        self.assertEqual(len(pinned["fragments"]), 1)
        fragment = pinned["fragments"][0]["id"]
        learned = self.cli("work", "learn", data=dict(op="point", use="pinned", at=AT,
                           expect=pinned["version"], fragment=fragment, claim=TEXT.strip(),
                           conditions="离线预览", position="第一行"))
        delta = dict(before=self.start, key=key, at=AT)
        captured = self.cli("legacy", "capture", data=dict(delta, expect=learned["version"],
                            purpose="参考", requirements=["R01"]))
        self.assertEqual(captured["use"], "pinned")
        self.assertEqual(self.read("legacy", "scan", self.start)["items"][0]["missing"], ["review"])
        self.cli("legacy", "review", data=dict(delta, expect=captured["version"], actor="tester",
                 proof="核对七天限制仅作参考", mode="retain", decisions=[]))
        end = self.commit_checked(self.seal())
        self.assertFalse(self.read("legacy", "scan", self.start, "--after", end)["blocking"])
        record = self.read("query", "trace", "point", "--ref", end)["nodes"]["point"]
        source = record["originals"][0]
        self.assertEqual(source["source"], dict(path=GUIDE, version=oid, commit=tip,
                                               fragment=fragment, start=1, end=1))
        self.assertEqual(source["text"], TEXT.strip())

    def test_T02_exact_path_blob_and_kind_are_rechecked_before_commit(self):
        oid = self.stage(GUIDE, TEXT)
        self.collect("staged", oid)
        batch = self.seal()
        self.inspect(*batch)
        self.stage(GUIDE, TEXT.replace("七", "十四"))
        self.put(GUIDE, TEXT)
        self.inspect(*batch, blocked=GUIDE)
        self.stage(GUIDE, TEXT)
        other = "docs/untracked.md"
        self.stage(other, TEXT)
        self.inspect(*batch, blocked=other)
        self.git("restore", "--staged", "--", other)
        self.git("update-index", "--cacheinfo", "120000," + oid + "," + GUIDE)
        self.inspect(*batch, blocked=GUIDE)
        self.git("update-index", "--cacheinfo", "100644," + oid + "," + GUIDE)
        self.inspect(*batch)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.start)

    def test_T02_wrong_blob_or_link_is_rejected_without_pending_work(self):
        old = self.stage(GUIDE, TEXT)
        self.stage(GUIDE, "换过的材料\n")
        self.collect("wrong", old, error="SOURCE_CHANGED")
        self.git("update-index", "--cacheinfo", "120000," + old + "," + GUIDE)
        self.collect("link", old, error="SOURCE_CHANGED")
        self.assertEqual(self.read("work", "resume")["local"], [])

    def note(self, op):
        version = self.read("work", "resume")["version"]
        return self.cli("work", "collect", data=dict(op=op, origin="chat", locator="chat/" + op,
                        at=AT, expect=version, purpose="记录", context="接续", text="本地记录 " + op))

    def test_T03_missing_and_stale_indexes_cannot_hide_a_pending_operation(self):
        self.note("earlier")
        old = self.db.read_bytes()
        latest = self.note("later")
        backup = self.db.read_bytes()
        for code, raw in (("LOCAL_INDEX_MISSING", None), ("LOCAL_INDEX_INCOMPLETE", old)):
            with self.subTest(code=code):
                if raw is None:
                    self.db.unlink()
                else:
                    self.db.write_bytes(raw)
                for action in ("before-switch", "open"):
                    self.read("project", action, error=code)
                self.assertTrue(self.read("query", "snapshot", "--ref", self.start)["healthy"])
                rejected = self.read("work", "resume", error=code)
                self.assertEqual(set(rejected["operations"]), set(latest["operations"]) if raw
                                 else set(latest["local"]))
            self.db.write_bytes(backup)
            recovered = self.read("work", "resume")
            self.assertEqual(recovered["state"], "pending_export")
            self.assertEqual(recovered["pending"], latest["local"])
        self.seal()
        self.commit()
        self.assertEqual(self.cli("project", "open")["visible"], latest["local"])

    def test_T04_committed_utf8_batch_survives_immediate_switch_to_older_branch(self):
        receipt = self.note("saved")
        self.seal()
        self.assertFalse(self.read("project", "before-switch")["safe"])
        tip = self.commit()
        path = next((self.repo / ".loreactor/records").rglob("*.jsonl"))
        line = next(b for b in path.read_bytes().splitlines() if json.loads(b)["op_id"] == "saved")
        pin = json.loads((self.local / "pending.json").read_bytes())["saved"]["digest"]
        self.assertNotEqual(sha256(line).hexdigest(), pin)
        normalized = json.dumps(json.loads(line), sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(sha256(normalized).hexdigest(), pin)
        self.assertTrue(self.read("project", "before-switch")["safe"])
        self.git("switch", "-qc", self.branch_name("earlier"), self.start)
        opened = self.cli("project", "open")
        self.assertTrue(opened["safe"], opened)
        self.assertFalse(opened["visible"] or opened["held"])
        self.assertEqual(self.read("work", "resume")["state"], "clean")
        self.git("switch", "-q", self.branch)
        restored = self.cli("project", "open")
        self.assertEqual((restored["commit"], restored["visible"]), (tip, receipt["local"]))
        self.assertTrue(restored["safe"])

    def test_T04_committed_batch_cannot_excuse_a_new_unsealed_record(self):
        self.note("saved")
        self.seal()
        self.commit()
        fresh = self.note("pending")
        self.assertFalse(self.read("project", "before-switch")["safe"])
        self.git("switch", "-qc", self.branch_name("other"), self.start)
        opened = self.cli("project", "open")
        self.assertFalse(opened["safe"])
        self.assertEqual(set(opened["held"]), set(fresh["operations"]))
        self.assertFalse(opened["visible"])
        self.git("switch", "-q", self.branch)
        self.assertEqual(self.read("work", "resume")["pending"], sorted(fresh["operations"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
