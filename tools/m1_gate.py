"""Read M1 specifications and evidence reports. Never run a task or its tests."""

import argparse
from dataclasses import dataclass
from datetime import datetime
from graphlib import TopologicalSorter
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1] / "docs" / "m1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def unique_object(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "JSON 中有同名字段")
    return obj


def digest(data):
    return hashlib.sha256(data).hexdigest()


def names(values, label, *, allow_empty=False):
    require(isinstance(values, list) and all(map(text, values)), f"{label} 格式错误")
    require(len(values) == len(set(values)) and (allow_empty or values), f"{label} 重复或缺失")
    return tuple(values)


@dataclass(frozen=True)
class Spec:
    needs: tuple
    outputs: tuple
    human: bool
    tests: tuple
    criteria: tuple
    version: str

    @classmethod
    def read(cls, path):
        body = path.read_text(encoding="utf-8")
        require(re.fullmatch(r"M1-\d{2}", path.stem) and body.startswith("# " + path.stem + " "),
                f"{path.name} 的任务编号不匹配")
        blocks = re.findall(r"^```json\n(.*?)\n```$", body, re.M | re.S)
        require(len(blocks) == 1, f"{path.name} 缺少唯一的任务声明")
        meta = json.loads(blocks[0], object_pairs_hook=unique_object)
        require(isinstance(meta, dict) and set(meta) <= {"needs", "outputs", "human"}
                and isinstance(meta.get("human", False), bool), f"{path.name} 任务声明不合法")
        needs = names(meta.get("needs"), "前驱", allow_empty=True)
        outputs = names(meta.get("outputs"), "输出")
        parts = re.split(r"^## (.+)$", body, flags=re.M)
        require(parts[1::2] == ["上文", "任务边界", "TDD", "验收", "下文"],
                f"{path.name} 章节不完整")
        upstream, boundary, tdd, acceptance, handoff = parts[2::2]
        require(text(boundary), f"{path.name} 缺少任务边界")
        links = re.findall(r"\]\((M1-\d{2})\.md\)", upstream)
        require(set(links) == set(needs), f"{path.name} 上文与前驱不匹配")
        require(re.findall(r"^- `([a-z_]+)` ", handoff, re.M) == list(outputs),
                f"{path.name} 下文与输出不匹配")
        tests = names(re.findall(r"^\| (T\d+) \|", tdd, re.M), "TDD")
        criteria = names(re.findall(r"^- (A\d+) ", acceptance, re.M), "验收条件")
        return cls(needs, outputs, meta.get("human", False), tests, criteria,
                   digest(body.encode("utf-8")))


def blank(ids):
    return {key: {"status": "pending", "evidence": ""} for key in ids}


def check_rows(rows, ids, allowed):
    require(isinstance(rows, dict) and set(rows) == set(ids), f"用例必须完整覆盖 {', '.join(ids)}")
    statuses = set()
    for key, row in rows.items():
        require(isinstance(row, dict) and row.get("status") in allowed, f"{key} 状态无效")
        if row["status"] != "pending":
            require(text(row.get("evidence")), f"{key} 缺少证据")
        statuses.add(row["status"])
    return statuses


def check_delegation(root, spec, report):
    """Read dated evidence only. An Agent must never be recorded as a human reviewer."""
    def evidence(name, field):
        path = root / "reviews" / f"{name}.json"
        if field == "mandate":
            fingerprint = report.get(field)
            require(text(fingerprint) and re.fullmatch(r"[a-f0-9]{64}", fingerprint),
                    "缺少有效的委托版本")
            scoped = root / "mandates" / f"{fingerprint}.json"
            if scoped.is_file():
                path = scoped
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise ValueError("缺少委托或复核记录") from exc
        require(digest(raw) == report.get(field), "委托或复核记录已变化")
        obj = json.loads(raw, object_pairs_hook=unique_object)
        require(isinstance(obj, dict), "复核记录无效")
        return obj

    def timestamp(value):
        require(text(value), "缺少委托时间")
        date = datetime.fromisoformat(value)
        require(date.tzinfo is not None, "缺少时区")
        return date

    task = report["task"]
    grant = evidence("mandate", "mandate")
    review = evidence(task, "review")
    require(spec.human and grant.get("author") == "user" and text(grant.get("instruction"))
            and isinstance(grant.get("tasks"), dict)
            and grant["tasks"].get(task) == spec.version, "未获本版 SDD 复核授权")
    require(timestamp(grant.get("starts")) <= timestamp(review.get("reviewed_at"))
            <= timestamp(grant.get("ends")), "复核不在授权时段内")
    require(all(review.get(key) == report[key] for key in
                ("task", "reviewer", "revision", "inputs", "spec", "verdict"))
            and review.get("final") == "pending_user", "复核对象或结论与委托不符")
    findings = review.get("findings")
    require(isinstance(findings, dict) and set(findings) == set(spec.criteria)
            and all(map(text, findings.values())), "缺少逐项复核依据")


def evaluate(spec, task, inputs, report, root=ROOT):
    require(isinstance(report, dict) and report.get("task") == task, "报告任务不匹配")
    require(report.get("spec") == spec.version, "SDD 已变化")
    require(report.get("inputs") == inputs, "前驱报告缺失或已变化")
    tests = check_rows(report.get("tdd"), spec.tests, ("pending", "red", "green"))
    checks = check_rows(report.get("acceptance"), spec.criteria, ("pending", "failed", "passed"))
    verdict = report.get("verdict")
    require(verdict in ("pending", "rejected", "accepted"), "缺少有效验收结论")
    if tests != {"pending"} or checks != {"pending"}:
        require(text(report.get("command")) and text(report.get("revision")), "缺命令或受检版本")
    if "red" in tests:
        return "RED", "本任务存在失败用例"
    if "pending" in tests:
        return "PENDING", "用例尚未全部运行"
    if "failed" in checks or verdict == "rejected":
        return "REJECTED", "验收未通过"
    if checks != {"passed"} or verdict != "accepted":
        return "GREEN", "测试全绿，待验收"
    require(text(report.get("reviewer")), "缺少验收主体")
    delegated = report.get("reviewer_type") == "delegated_agent"
    if delegated:
        check_delegation(root, spec, report)
    else:
        require(report.get("reviewer_type") in ("tool", "human"), "缺少验收人或验收工具")
        require(not spec.human or report["reviewer_type"] == "human", "此任务需要人工验收")
    handoff = report.get("handoff")
    require(isinstance(handoff, dict) and text(handoff.get("result")), "缺少实际结果")
    outputs = handoff.get("outputs")
    require(isinstance(outputs, dict) and set(outputs) == set(spec.outputs)
            and all(map(text, outputs.values())), "下文资源缺失或不符")
    names(handoff.get("limits"), "限制", allow_empty=True)
    if task.startswith("M5-") or "verification" in report:
        from tools.verification import verify
        verify(report, root)
    return "DONE", "受托复核通过，待用户最终验收" if delegated else "验收合格，交付齐全"


class Plan:
    def __init__(self, root=ROOT):
        self.root = root
        self.specs = {p.stem: Spec.read(p) for p in sorted((root / "specs").glob("*.md"))}
        require(self.specs, "缺少 SDD")
        graph = {key: spec.needs for key, spec in self.specs.items()}
        for task, needs in graph.items():
            require(task not in needs and set(needs) <= graph.keys(), f"{task} 存在自引用或未知前驱")
        self.order = tuple(TopologicalSorter(graph).static_order())

    def _parents(self, task, memo):
        require(task in self.specs, f"未知任务 {task}")
        inputs, upstream, blocked = {}, {}, []
        for key in self.specs[task].needs:
            status, _, report, fingerprint = self._inspect(key, memo)
            if status != "DONE":
                blocked.append(f"{key}={status}")
                continue
            inputs[key] = fingerprint
            upstream[key] = {**report["handoff"], "revision": report["revision"]}
        return inputs, upstream, blocked

    def _inspect(self, task, memo):
        if task in memo:
            return memo[task]
        inputs, _, blocked = self._parents(task, memo)
        report = fingerprint = None
        if blocked:
            status, detail = "BLOCKED", ", ".join(blocked)
        else:
            try:
                raw = (self.root / "reports" / f"{task}.json").read_bytes()
                report = json.loads(raw, object_pairs_hook=unique_object)
                status, detail = evaluate(self.specs[task], task, inputs, report, self.root)
                fingerprint = digest(raw)
            except FileNotFoundError:
                status, detail = "READY", "可进入准备，没有当前报告"
            except (ValueError, OSError) as error:
                status, detail = "INVALID", str(error)
        memo[task] = status, detail, report, fingerprint
        return memo[task]

    def status(self, task):
        return self._inspect(task, {})[:2]

    def prepare(self, task):
        inputs, upstream, blocked = self._parents(task, {})
        require(not blocked, "尚不能准备 " + task + " " + ", ".join(blocked))
        spec = self.specs[task]
        report = {
            "task": task, "spec": spec.version, "inputs": inputs,
            "revision": "", "command": "", "tdd": blank(spec.tests),
            "acceptance": blank(spec.criteria), "verdict": "pending",
            "reviewer_type": "", "reviewer": "",
            "handoff": {"result": "", "outputs": dict.fromkeys(spec.outputs, ""), "limits": []},
        }
        return {"upstream": upstream, "report": report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "prepare", "check"))
    parser.add_argument("task", nargs="?")
    args = parser.parse_args()
    if args.action != "status" and not args.task:
        parser.error("请指定任务，如 M1-01")
    try:
        plan = Plan()
        if args.action == "prepare":
            print(json.dumps(plan.prepare(args.task), indent=2, ensure_ascii=False))
            return 0
        for task in ([args.task] if args.task else plan.order):
            status, detail = plan.status(task)
            print(f"{task}  {status:<9}  {detail}")
            if args.action == "check" and status != "DONE":
                return 1
        return 0
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
