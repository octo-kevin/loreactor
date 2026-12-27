"""Replay fixed business mistakes in disposable copies. No submitted command is executed."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from tools.tdd import ROOT, environment, git, seed, source, verdict, need


@dataclass(frozen=True)
class Probe:
    module: str
    test: str
    before: str
    after: str
    rule: str
    violation: str


PROBES = {
    "M5-01": Probe("loreactor/coverage_history.py","Coverage.test_T04_third_consumer_moves_but_display_does_not",
                   "queue.extend(extra)", "pass",
                   "业务依赖传递，展示引用不传递", "只检查直接使用者"),
    "M5-02": Probe("loreactor/specification.py","Approved.test_T02_change_one_term_at_a_time",
                   'actual == expected and goal == task["goal"]', 'actual == expected',
                   "实际目标也在批准范围内", "只比较范围列表，跳过目标"),
    "M5-03": Probe("loreactor/outcomes.py","Evidence.test_T04_path_spelling_cannot_renew_an_old_result",
                   "posixpath.normpath(path) + marker + anchor", "path + marker + anchor",
                   "路径别名不能自动更新凭证", "按相对路径字面值区分同一原件"),
    "M5-04": Probe("loreactor/eligibility.py","Contract.test_T01_one_old_note_cannot_authorize_a_new_pass",
                   "local = pending_impacts(frame, state, nodes)", "local = []",
                   "未登记的活跃旧依赖也会阻塞", "忽略旧笔记的实际影响"),
    "M5-05": Probe("loreactor/technical.py","PlanRead.test_T02_lookalikes_missing_criteria_and_invalid_reviews_keep_the_dispute",
                   'data["rules"] == header["rules"] and ', '',
                   "名称相同仍需相同规则", "把规则不同的修订认作技术条件"),
    "M5-06": Probe("loreactor/local_guard.py","Contract.test_T03_missing_and_stale_indexes_cannot_hide_a_pending_operation",
                   "if lost:", "if lost and present:",
                   "未封存的修改需要可读索引", "索引完全丢失时忽略未提交操作"),
    "M5-07": Probe("tools/m4_handoff.py","Evidence.test_T02_legacy_records_need_exact_review_command_and_outputs",
                   'row["command"] == expected, op+"-command"', 'True, op+"-command"',
                   "观察命令必须属于已审任务", "允许把另一个任务的命令记入观察"),
}


# Six previously surviving handoff errors. M4-13.2 now compares both affected sets.
HANDOFF = {
    "M2-10.2": Probe("loreactor/query_handoff.py", "Handoff.test_blocked_examples_cannot_grant_the_same_access",
                     'examples["blocked"] == dict(required={"ci": "gate/1"}, results=[])',
                     'isinstance(examples["blocked"], dict)',
                     "阻塞示例须保留所缺 CI 凭证", "正反例采用相同放行策略仍能移交"),
    "M2-10.3": Probe("loreactor/query_handoff.py", "Handoff.test_eligibility_command_must_be_present",
                     'and all(any(c.split()[:2] == ["query", key] for c in commands)',
                     'and any(any(c.split()[:2] == ["query", key] for c in commands)',
                     "移交示例覆盖所有查询入口", "有任一查询示例即视为移交完整"),
    "M3-14.1": Probe("loreactor/release.py", "Handoff.test_an_issue_stays_with_its_owner",
                     'and item["owner"] == ("M2" if index == 8 else "M3")',
                     'and text(item["owner"])',
                     "问题归属按原移交核对", "问题归属只检查非空"),
    "M3-14.2": Probe("loreactor/release.py", "Handoff.test_a_command_name_alone_is_not_enough",
                     '"commands": lambda value: value == _COMMANDS',
                     '"commands": lambda value: isinstance(value, dict) and value.keys() == _COMMANDS.keys()',
                     "发布命令核对具体用法", "入口名存在即允许错误命令"),
    "M4-13.1": Probe("tools/m4_handoff.py", "Handoff.test_technical_review_is_for_the_tested_revision",
                     'and review["revision"] == body["revision"] and review["verdict"] == "accepted"',
                     'and review["verdict"] == "accepted"',
                     "技术复核绑定受验提交", "移交认可错版技术复核"),
    "M4-13.2": Probe("tools/m4_handoff.py", "Handoff.test_each_affected_task_requires_an_opinion",
                     'set(item["reviews"]) >= set(first["affected"]) | set(item["affected"])',
                     'bool(set(item["reviews"]) & set(first["affected"]))',
                     "问题结案须覆盖全部受影响任务", "影响多个任务只复查一项便结案"),
}


BOOTSTRAP = {
    "M5-08.T01": Probe("tools/bootstrap.py",
        "Bootstrap.test_T01_green_cannot_stand_in_for_a_missing_source_or_review",
        '"plan","task","approval","preparation","review"', '"plan","task","preparation","review"',
        "计划必须经过复核", "遗漏任务审阅后仍接受绿灯"),
    "M5-08.T02": Probe("tools/bootstrap.py",
        "Bootstrap.test_T02_later_acceptance_needs_two_distinct_complete_rounds",
        'not proofs.intersection(_proof(o["proof"]) for o in new["outcomes"])',
        'not proofs.intersection(o["proof"] for o in new["outcomes"])',
        "证据比较须处理相对路径别名", "同一旧证据改写路径后被当作新凭证"),
    "M5-08.T03": Probe("tools/bootstrap.py",
        "Bootstrap.test_T03_each_side_must_be_complete_consistent_and_unrestricted",
        'page["disputes"]==[] and page["status"]=="current"', 'page["status"]=="current"',
        "两端恢复相同仍需核对争议", "只保留页面状态，忽略未决争议"),
}



UPDATES = {
    "M5-09.T02": Probe("loreactor/update_review.py",
        "Update.test_T02_unbound_or_outdated_reviews_cannot_be_issued",
        'all(text(data[k]) for k in KEYS)', 'all(text(data[k]) for k in KEYS if k!="proof")',
        "受审换版必须有明确依据", "空白依据仍能登记"),
    "M5-09.T03": Probe("loreactor/update_review.py",
        "Update.test_T03_authorization_cannot_outlive_the_pair_or_cover_other_actions",
        'parents==[body["parent"]] and ', '',
        "审阅只适用于一个直接父版本", "父提交前移后仍可复用审阅"),
    "M5-09.T04": Probe("loreactor/tree_check.py",
        "Update.test_T04_local_review_does_not_publish_or_release_a_later_commit",
        'if update:\n        result["pending_updates"]', 'if False and update:\n        result["pending_updates"]',
        "允许记录不等于允许发布", "遗漏换版标记，CI 将中间提交视为完成"),
}

def detected(name, original, changed):
    """Reject an unrelated test failure, a skipped control or a module error."""
    log = changed.stdout.decode(errors="replace")
    failures = re.findall(r"^FAIL: (test_\w+) ",log,re.M)
    return (original.returncode==0 and verdict(original.stdout,{name:1})
            and changed.returncode==1 and set(failures)=={name}
            and log.count("\nAssertionError:")==len(failures)
            and re.findall(r"^Ran (\d+) test",log,re.M)==["1"]
            and log.strip().endswith("FAILED (failures="+str(len(failures))+")"))


def probe(base, key, attempt, output=None):
    script = "docs/m5/checks/handoff.py" if key in HANDOFF else str(source(key.split(".")[0]))
    def run(change):
        with TemporaryDirectory(dir=base.parent) as tmp:
            repo = Path(tmp)/"sample"
            shutil.copytree(base,repo,symlinks=True)
            path = repo/attempt.module
            if change:
                body = path.read_text()
                need(body.count(attempt.before)==1, key+" stale mutation anchor")
                path.write_text(body.replace(attempt.before,attempt.after))
            result = subprocess.run([sys.executable,"-B","-S",script,attempt.test],
                                    cwd=repo,env=environment(tmp),stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180)
            if output:
                (output/(key+("-changed" if change else "-baseline")+".log")).write_bytes(result.stdout)
            return result
    original, changed = run(False), run(True)
    name = attempt.test.split(".")[-1]
    if not detected(name, original, changed):
        print(original.stdout[-500:],changed.stdout[-1000:],file=sys.stderr)
        raise ValueError(key+" control survived or failed for an unrelated reason")
    return dict(protocol="behavior/1",case=key,command="python3 -B -S -m tools.probe_tdd --task "+key,
                baseline="passed",signal="assertion",result="detected",rule=attempt.rule,
                violation=attempt.violation,expected=name,observed=name,evidence=attempt.module,
                original_log=sha256(original.stdout).hexdigest(),changed_log=sha256(changed.stdout).hexdigest())


def main():
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    choose = cli.add_mutually_exclusive_group()
    probes = {**PROBES, **HANDOFF, **BOOTSTRAP, **UPDATES}
    choose.add_argument("--task",action="append",choices=sorted(probes))
    choose.add_argument("--handoff",action="store_true",help="replay six historical handoff errors")
    choose.add_argument("--bootstrap",action="store_true",help="check the two rounds and recovery")
    choose.add_argument("--updates",action="store_true",help="check scoped same-path updates")
    cli.add_argument("--output",type=Path,help="new directory outside the source for raw logs")
    args = cli.parse_args()
    if args.output:
        need(not args.output.resolve().is_relative_to(ROOT),"choose an external log folder")
        args.output.mkdir(parents=True,exist_ok=False)
    need(not git(ROOT,"status","--porcelain","--","tools","loreactor","docs"),"commit tested inputs")
    tip = git(ROOT,"rev-parse","HEAD")
    controls = []
    with TemporaryDirectory() as tmp:
        base = Path(tmp)/"base"
        seed(base,tip)
        batch = PROBES
        if args.bootstrap:
            batch = BOOTSTRAP
        elif args.handoff:
            batch = HANDOFF
        elif args.updates:
            batch = UPDATES
        for key in args.task or batch:
            control = probe(base,key,probes[key],args.output)
            controls.append(control)
            print(key,control["observed"],"detected",flush=True)
    need(git(ROOT,"rev-parse","HEAD")==tip,"source changed during verification")
    if args.output:
        (args.output/"controls.json").write_text(json.dumps(dict(revision=tip,controls=controls),
                                                             indent=2,ensure_ascii=False)+"\n")


if __name__=="__main__":
    main()
