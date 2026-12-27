"""Review static task evidence without running any predecessor or submitted command."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from tools import m1_gate as gate

ROOT = Path(__file__).resolve().parents[1]


def need(ok, field):
    if not ok:
        raise ValueError("verification: "+field)


def read(raw):
    return json.loads(raw, object_pairs_hook=gate.unique_object)


def fingerprint(item):
    raw = json.dumps(item, sort_keys=True, ensure_ascii=False, separators=(",",":")).encode()
    return sha256(raw).hexdigest()


def controls(task, values):
    """Old, heterogeneous samples have a separate reviewed index. New samples name the signal."""
    need(isinstance(values,list) and values, "missing control")
    index = read((ROOT/"docs/m5/checks/legacy_controls.json").read_bytes())
    if task in index:
        need(fingerprint(values)==index[task]["controls_sha256"]
             and gate.text(index[task]["review"]), task+" reviewed controls differ")
        return
    cases = set()
    for item in values:
        need(isinstance(item,dict) and item.get("protocol")=="behavior/1", "control format")
        for name in ("case","rule","command","violation","expected","observed","evidence"):
            need(gate.text(item.get(name)), "control "+name)
        name = item["case"]
        need(name not in cases and item["baseline"]=="passed", name+" original")
        cases.add(name)
        signal = item["observed"]
        need(signal==item["expected"] and item["result"]=="detected", name+" survived or wrong failure")
        need((item["signal"]=="assertion" and re.fullmatch(r"test_[A-Za-z0-9_]+",signal))
             or (item["signal"]=="refusal" and re.fullmatch(r"[A-Z][A-Z0-9_]+",signal)
                 and signal not in {"OK","PASS","PASSED","ERROR","EXCEPTION","FAIL","FAILED"}),
             name+" unrelated signal")
    if task in ("M5-07","M5-08","M5-09"):
        from tools.probe_tdd import BOOTSTRAP, HANDOFF, PROBES, UPDATES
        probes = {"M5-07":{**PROBES, **HANDOFF},"M5-08":BOOTSTRAP,"M5-09":UPDATES}[task]
        need(cases==probes.keys(),"missing probe")
        for item in values:
            sample = probes[item["case"]]
            need(item["observed"]==sample.test.split(".")[-1] and item["evidence"]==sample.module
                 and item["rule"]==sample.rule and item["violation"]==sample.violation
                 and item["command"]=="python3 -B -S -m tools.probe_tdd --task "+item["case"]
                 and all(re.fullmatch(r"[a-f0-9]{64}",item[k]) for k in ("original_log","changed_log"))
                 and item["original_log"]!=item["changed_log"], item["case"]+" mismatched probe")


def _run(row, report, ids, phase):
    red = phase=="red"
    anchor = report["red"] if red else report
    for field in ("task","revision","command","test_file"):
        need(row[field]==anchor[field], phase+" "+field)
    need(row["phase"]==phase and row["task"]==report["task"]
         and row["command"]==report["command"] and row["test_file"]==report["test_file"]
         and row["at"]==(anchor["at"] if red else report["tested_at"]), phase+" input")
    need(re.fullmatch("[0-9a-f]{64}",row["log_sha256"]) and type(row["exit"]) is int
         and row["exit"]==(1 if red else 0), phase+" execution")
    if red:
        need(all(row[k]==v for k,v in anchor.items() if k!="observed")
             and gate.text(anchor["observed"]), "reported failure")
    need(set(row["results"])==set(ids),phase+" groups")
    methods, failed, count = set(), {}, 0
    for group, entries in row["results"].items():
        need(isinstance(entries,list) and entries, phase+" "+group)
        failures = set()
        for method, status in entries:
            need(method.startswith("test_"+group+"_") and re.fullmatch(r"test_\w+",method)
                 and status in (("FAIL","ok") if red else ("ok",)), phase+" "+group+" method")
            # unittest can report several failed subcases of a single method.
            need(method not in methods or method in failures and status=="FAIL", phase+" duplicate")
            methods.add(method)
            if status=="FAIL":
                failures.add(method)
                count += 1
        failed[group] = sorted(failures)
    need(failed==row["failed_methods"] and row["methods"]==len(methods)
         and count==row["failures"] and bool(count)==red, phase+" totals")
    return methods


def verify(report, root):
    """Bind the behavior review to the same red, green, test file, report and final authority."""
    try:
        task = report["task"]
        filename = task+".json"
        name = "docs/"+root.name+"/evidence/"+filename
        ref = report["verification"]
        need(ref["path"]==name and name in report["evidence_files"], "evidence path")
        path = root/"evidence"/filename
        need(path.resolve()==path.absolute() and path.is_file(), name)
        raw = path.read_bytes()
        need(gate.digest(raw)==ref["sha256"], "evidence digest")
        body = read(raw)
        need(body["protocol"]=="verification/1" and body["task"]==task
             and body["final"]==report["final"]=="pending_user", "target")
        need(report["command"]=="python3 -B -S docs/"+root.name+"/tdd/"+task+".py", "command")
        before, after = body["red"], body["green"]
        red = _run(before, report, report["tdd"], "red")
        green = _run(after, report, report["tdd"], "green")
        need(red==green and before["revision"]!=after["revision"]
             and before["log_sha256"]!=after["log_sha256"], "test correspondence")
        controls(task, body["controls"])
        need(body["limits"]==report["handoff"]["limits"] and isinstance(body["findings"],list)
             and body["findings"] and all(map(gate.text,body["findings"])), "review")
        return body
    except (KeyError,TypeError,ValueError,AttributeError,OSError) as error:
        raise ValueError("verification: "+str(error)) from error


def registered(root):
    """Read only committed receipts. Local work in progress cannot authorize a handoff."""
    from loreactor.query_snapshot import snapshot
    from loreactor.snapshot import Snapshot
    frame = snapshot(root,ref="HEAD")
    need(frame["healthy"],"receipt history")
    tree = Snapshot.scan(frame["commit"],root)
    return frame,{row.path:row.oid for row in tree.files if row.mode in ("100644","100755")}


def _receipt(key, raw, report, result, witness):
    from loreactor.receipts import _last, check_import
    from loreactor.workspace import get
    frame,files = witness
    batch = "M5-update-execution" if key=="M5-09" else "M5-execution"
    check = _last(frame,batch,key)
    need(check and check["digest"]==gate.digest(raw),key+" receipt digest")
    entry = get(frame,check["report"],"task.report")["content"]
    need(entry["body"]==report and entry["preparation"]==report["preparation"]
         and entry["observation"]==check["observation"],key+" receipt")
    check_import(frame,files,key,report)
    review = get(frame,entry["review"],"mandate.review")["content"]
    opinions = {k:row["evidence"] for area in ("tdd","acceptance") for k,row in report[area].items()}
    need(review["opinions"]==opinions and review["revision"]==report["revision"]
         and review["actor"]==report["reviewer"],key+" receipt review")
    op = entry["observation"]
    for phase in ("green","red"):
        observed = get(frame,op,"task.observation")["content"]
        run = result[phase]
        tests = {k:"fail" if failed else "pass" for k,failed in run["failed_methods"].items()}
        attachment = get(frame,observed["attachment"],"attachment")["content"]
        need(all(observed[k]==run[k] for k in ("phase","task","at","revision","command","exit"))
             and observed["tests"]==tests and attachment["version_id"]==run["test_file"]
             and observed["preparation"]==entry["preparation"],key+" receipt "+phase)
        op = observed.get("red")


def check_task(key, root=ROOT, *, witness=None):
    """Read exact direct input digests and the Git objects cited by one technical report."""
    from loreactor.specification import parse_spec
    from tools.tdd import declared
    root = Path(root)
    docs = root/"docs"/key.split("-")[0].lower()
    spec_path = docs/"specs"/(key+".md")
    data = parse_spec(spec_path.read_bytes(),key)
    spec = gate.Spec(data["needs"],data["outputs"],data["human"],data["tests"],
                     [row["id"] for row in data["acceptance"]],data["version"])
    upstream = {k:gate.digest((root/"docs"/k.split("-")[0].lower()/"reports"/(k+".json")).read_bytes())
                for k in spec.needs}
    raw = (docs/"reports"/(key+".json")).read_bytes()
    report = read(raw)
    status, _ = gate.evaluate(spec,key,upstream,report,docs)
    need(status=="DONE",key+" report")
    result = verify(report,docs)
    def git(*args):
        return subprocess.check_output(["git","--no-replace-objects",*args],cwd=root).decode().strip()
    for phase in ("red","green"):
        run = result[phase]
        commit = run["revision"]
        need(re.fullmatch("[a-f0-9]{40}(?:[a-f0-9]{24})?",commit),key+" commit")
        need(git("rev-parse","--verify",commit+":docs/m5/tdd/"+key+".py")==run["test_file"],
             key+" "+phase+" test")
        need(git("rev-parse",commit+":docs/m5/specs/"+key+".md")==git("hash-object",str(spec_path)),
             key+" "+phase+" spec")
    tests = declared(git("cat-file","blob",result["green"]["test_file"]))
    observed = {method for entries in result["green"]["results"].values() for method,_ in entries}
    need(tests==dict.fromkeys(observed,1),key+" methods in test file")
    for group,entries in result["green"]["results"].items():
        recorded = re.findall(r"\btest_\w+\b",report["tdd"][group]["evidence"])
        need(sorted(recorded)==sorted(method for method,_ in entries),key+" methods in "+group)
    git("merge-base","--is-ancestor",result["red"]["revision"],result["green"]["revision"])
    git("merge-base","--is-ancestor",result["green"]["revision"],"HEAD")
    witness = witness or registered(root)
    _receipt(key,raw,report,result,witness)
    need(git("rev-parse","HEAD")==witness[0]["commit"],key+" receipt changed during verification")
    return dict(task=key,red=result["red"]["failures"],green=result["green"]["methods"],
                controls=len(result["controls"]),technical=status,final=report["final"])


def archived_m4():
    """Do not let the current product masquerade as the original M4 delivery."""
    from tempfile import TemporaryDirectory
    from tools import m4_handoff, tdd
    revision = "74386bde1481d44c9e0d9355db43f898cc864d11e4e4b27b290afc94b64a24ce"
    with TemporaryDirectory() as tmp:
        source = Path(tmp)/"archive"
        tdd.seed(source,revision)
        report = m4_handoff.verify(13,root=source)
    need(report["commit"]==revision and report["technical"]=="verified" and not report["gaps"]
         and report["final"]=="pending_user" and len(report["audits"])==13,str(report["gaps"] or "M4"))
    return report


def main():
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    selection = cli.add_mutually_exclusive_group()
    selection.add_argument("--task",action="append",
                           choices=[p.stem for p in (ROOT/"docs/m5/specs").glob("M5-*.md")])
    selection.add_argument("--m4",action="store_true",help="recheck the original M4 handoff offline")
    args = cli.parse_args()
    if args.m4:
        print(json.dumps(archived_m4(),ensure_ascii=False))
        return
    keys = args.task or sorted(p.stem for p in (ROOT/"docs/m5/specs").glob("M5-*.md"))
    need(keys,"empty plan")
    witness = registered(ROOT)
    for k in keys:
        print(json.dumps(check_task(k,witness=witness)))


if __name__ == "__main__":
    main()
