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
    def run(change):
        with TemporaryDirectory(dir=base.parent) as tmp:
            repo = Path(tmp)/"sample"
            shutil.copytree(base,repo,symlinks=True)
            path = repo/attempt.module
            if change:
                body = path.read_text()
                need(body.count(attempt.before)==1, key+" stale mutation anchor")
                path.write_text(body.replace(attempt.before,attempt.after))
            result = subprocess.run([sys.executable,"-B","-S",str(source(key)),attempt.test],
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
    cli.add_argument("--task",action="append",choices=sorted(PROBES))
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
        for key in args.task or PROBES:
            control = probe(base,key,PROBES[key],args.output)
            controls.append(control)
            print(key,control["observed"],"detected",flush=True)
    need(git(ROOT,"rev-parse","HEAD")==tip,"source changed during verification")
    if args.output:
        (args.output/"controls.json").write_text(json.dumps(dict(revision=tip,controls=controls),
                                                             indent=2,ensure_ascii=False)+"\n")


if __name__=="__main__":
    main()
