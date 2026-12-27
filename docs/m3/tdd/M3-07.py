"""M3-07 offline checks for delegated technical decisions."""

from copy import deepcopy
from hashlib import sha256
import importlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import RepoCase
from loreactor.workspace import Workspace, event


START = "2026-12-27T16:00:00+08:00"
END = "2026-12-27T17:00:00+08:00"
DURING = "2026-12-27T16:30:00+08:00"


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.mandate")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.mandate":
                raise
            self.fail("missing implementation: " + error.name)

        for task in ("a", "b"):
            self.put(f"specs/{task}.md", f"# {task}\nT01 检查展示\nA01 离线演练\n")
        self.head = self.commit()
        self.work = Workspace(self.repo)
        self.work.append([event("r", "revision", dict(id="R07", scope="web", target="view",
                          status="confirmed", rules=["预览"], criteria=["展示"]))],
                         expect=self.work.frame()["version"])
        tasks = [dict(id=k, stage="M3", goal="预览", allow=[k+".py"], keep=["主分支"],
                      inputs={"a": ["out-a"]} if k == "b" else {}, outputs=["out-"+k],
                      criteria=[dict(id="R07", scope="web", revision="r", criterion="展示")],
                      human=False) for k in ("a", "b")]
        stage = dict(id="M3", goal="预览", excludes=["合并"], entry=["a"],
                     exit=["b"], outputs=["out-b"])
        page = self.write("plan", op="p", batch="B", milestones=[stage], tasks=tasks)
        self.plan = dict(plan="p", plan_version=page["plan_version"])
        self.write("plan-review", op="approved", **self.plan, actor="owner", reply="按本版执行",
                   approve=["a", "b"], rework=[], at="2026-12-27T15:09:00+08:00")
        self.scope = {k: dict(task_version=t["task_version"], path=f"specs/{k}.md",
                              spec=sha256((self.repo/f"specs/{k}.md").read_bytes()).hexdigest())
                      for k, t in page["tasks"].items()}

    def write(self, command, error=None, **data):
        return self.cli("work", command, data=dict(expect=self.work.frame()["version"], **data),
                        error=error)

    def issue(self, op="g", error=None, **extra):
        data = dict(self.plan, op=op, batch="B", grantor="owner", delegate="agent-1",
                    quote="委托 agent-1 按 B 所列范围做技术复核，例外除外", mode="grant",
                    tasks=self.scope, actions=["technical_review"], exclude=[],
                    at="2026-12-27T15:50:00+08:00", start=START, end=END)
        return self.write("mandate", error, **{**data, **extra})

    def check(self, op="review", task="b", error=None, **extra):
        scope = self.scope[task]
        data = dict(self.plan, op=op, mandate="g", batch="B", task=task,
                    task_version=scope["task_version"], spec=scope["spec"], revision=self.head,
                    inputs={"a": "3"*64} if task == "b" else {}, actor="agent-1",
                    role="delegated_agent", action="technical_review", at=DURING,
                    verdict="accepted", opinions={"T01": "展示一致", "A01": "另树已核对"})
        return self.write("mandate-review", error, **{**data, **extra})

    def status(self, op="review"):
        return self.cli("work", "mandate-status", data={"op": op})

    def test_T01_intent_and_basis(self):
        self.issue(quote=" ", error="MISSING_GRANT_TEXT")
        self.issue(batch="M1", error="MANDATE_SCOPE")
        self.issue(mode="intent", quote="以后会授权")
        self.check(error="INTENT_ONLY")
        self.issue("forged", tasks={"a": dict(self.scope["a"], spec="f"*64)},
                   error="SPEC_MISMATCH")
        missing = dict(self.scope["b"], path="specs/later.md")
        self.assertEqual(self.issue("later", tasks={"b": missing})["status"], "intent")
        self.check(mandate="later", error="INTENT_ONLY")
        self.issue("real")
        self.check(batch="M1", mandate="real", error="MANDATE_SCOPE")

    def test_T02_interval_revocation_and_spec(self):
        self.issue()
        self.check(at="2026-12-27T07:59:59Z", error="OUTSIDE_MANDATE")
        self.check(at=END, error="OUTSIDE_MANDATE")
        self.check(at="2026-12-27T08:00:00Z")
        self.write("mandate-revoke", op="stop", mandate="g", actor="owner",
                   quote="即刻撤回", at=DURING)
        self.check("after", at=DURING, error="MANDATE_REVOKED")
        self.check("backdated", at=START, error="MANDATE_REVOKED")
        self.issue("another")
        self.check("wrong", mandate="another", spec="e"*64, error="SPEC_MISMATCH")
        self.put("specs/b.md", "# b 新版\n")
        self.commit()
        self.check("old", mandate="another", error="SPEC_MISMATCH")
        status = self.status()
        self.assertTrue(status["valid"])
        self.assertEqual(status["review"]["spec"], self.scope["b"]["spec"])
        self.assertEqual(status["revocations"][0]["op"], "stop")

    def test_T03_explicit_scope_and_role(self):
        self.issue(exclude=["a"])
        before = self.work.frame()["version"]
        self.check(task="a", error="MANDATE_SCOPE")
        self.check(role="human", error="INVALID_DELEGATE")
        self.check(actor="agent-2", error="INVALID_DELEGATE")
        self.check(task_version="f"*64, error="MANDATE_SCOPE")
        self.check(inputs={}, error="INVALID_REVIEW_INPUTS")
        self.check(opinions={}, error="INVALID_OPINIONS")
        for action in ("merge", "business_decision", "requirement_change", "final_acceptance"):
            self.issue("illegal", actions=[action], error="NON_DELEGABLE")
            self.check(action=action, error="NON_DELEGABLE")
        self.assertEqual(before, self.work.frame()["version"])
        self.check()
        saved = self.status()["review"]
        self.assertEqual((saved["actor"], saved["role"]), ("agent-1", "delegated_agent"))
        self.assertEqual(saved["inputs"], {"a": "3"*64})
        self.assertEqual(saved["opinions"]["A01"], "另树已核对")
        self.assertNotIn("final", saved)

    def test_T04_history_keeps_its_own_mandate(self):
        self.issue()
        self.check()
        self.issue("new", delegate="agent-2", quote="另授权 agent-2 复核", exclude=["b"])
        self.work.seal()
        self.commit()
        frame = self.work.frame()
        old = self.api.review_status(frame, "review",
                                     expected=dict(spec=self.scope["b"]["spec"], revision=self.head))
        self.assertTrue(old["valid"])
        self.assertEqual(old["mandate"]["op"], "g")
        self.assertFalse(self.api.review_status(frame, "review", expected={"revision": "other"})["valid"])
        for op, field in (("review", "at"), ("g", "tasks")):
            damaged = deepcopy(frame)
            del damaged["operations"][op]["content"][field]
            pending = self.api.review_status(damaged, "review")
            self.assertFalse(pending["valid"])
            self.assertTrue(pending["reasons"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
