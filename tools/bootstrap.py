"""Check the two real self-use rounds and the cold read. Never execute a recorded command."""
from collections import Counter
from functools import wraps
import re

from loreactor.codec import text
from loreactor.outcomes import _proof
from tools.tdd import verdict


def need(ok, field):
    if not ok:
        raise ValueError("bootstrap: "+field)


def structured(fn):
    @wraps(fn)
    def run(*args):
        try:
            return fn(*args)
        except (KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError("bootstrap: "+fn.__name__+" malformed input") from error
    return run


def oid(value):
    return text(value) and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?",value)


def red_signal(log, methods):
    failures = re.findall(r"^FAIL: (test_\w+) ",log,re.M)
    passed = Counter(re.findall(r"^(test_\w+) \(.+?\) \.\.\. ok\s*$",log,re.M))
    # Multiple failing subtests may report the same method. Each successful method occurs once.
    need(failures and passed+Counter(set(failures))==Counter(methods)
         and log.count("\nAssertionError:")==len(failures)
         and re.findall(r"^Ran (\d+) tests? in ",log,re.M)==[str(len(methods))]
         and log.strip().endswith("FAILED (failures="+str(len(failures))+")")
         and not re.search(r"^ERROR:",log,re.M),"red assertion")
    return {method.split("_")[1] for method in failures}


@structured
def check_delivery(row):
    """Compare original test output against the plan, observations and accepted report."""
    for field in ("source","requirement","scope","revision","plan","task","approval","preparation","review"):
        need(text(row[field]),field)
    need(oid(row["spec"]) and oid(row["task_version"]),"spec and task versions")
    methods = row["methods"]
    need(methods and len(methods)==len(set(methods)) and
         all(re.fullmatch(r"test_T[0-9]+_\w+",m) for m in methods),"test methods")
    groups = {m.split("_")[1] for m in methods}
    red,green = row["red"],row["green"]
    for x in (red,green):
        need(text(x["attempt"]) and oid(x["revision"]) and type(x["exit"]) is int,"observation")
    need(red["exit"]==1 and green["exit"]==0 and red["attempt"]!=green["attempt"]
         and red["revision"]!=green["revision"],"separate attempts")
    need(oid(red["test"]) and red["test"]==green["test"] and text(red["command"])
         and red["command"]==green["command"],"same test contract")
    failed = red_signal(red["log"],methods)
    need(red["tests"]=={g:"fail" if g in failed else "pass" for g in groups},"red groups")
    need(verdict(green["log"].encode(),Counter(methods))
         and green["tests"]==dict.fromkeys(groups,"pass"),"green results")
    report = row["report"]
    need(text(report["ref"]) and report["product"]==green["revision"] and report["spec"]==row["spec"]
         and report["observation"]==green["attempt"] and report["status"]=="DONE"
         and report["final"]=="pending_user","report")
    outcomes = row["outcomes"]
    need(outcomes and all(text(o["proof"]) and o["product"]==report["product"] and
         o["revision"]==row["revision"] and o["report"]==report["ref"] and o["status"]=="passed"
         for o in outcomes),"outcome")
    return report["ref"]


@structured
def check_change(old, new, between):
    """The first approval predates the second request. Its proof stays with that revision."""
    first,second = check_delivery(old),check_delivery(new)
    need((old["days"],new["days"])==(7,14) and between=="pending","new acceptance starts pending")
    need(all(old[k]==new[k] for k in ("requirement","scope")) and old["revision"] in new["prior"],
         "same request, explicit replacement")
    for field in ("source","revision","plan","task_version","approval","spec","preparation","review"):
        need(old[field]!=new[field],"reused "+field)
    need(first!=second and not {old[k]["revision"] for k in ("red","green")}.intersection(
         new[k]["revision"] for k in ("red","green")),"reused execution")
    proofs = {_proof(o["proof"]) for o in old["outcomes"]}
    need(not proofs.intersection(_proof(o["proof"]) for o in new["outcomes"]),"reused proof")
    return [first,second]


@structured
def check_restore(live, cold):
    """An identical failure on both readers cannot be substituted for a successful recovery."""
    for row in (live,cold):
        need(all(oid(row[k]) for k in ("commit","operations","binding","view","reading"))
             and row["resumed"]==row["commit"],"pinned receiver")
        need(type(row["count"]) is int and type(row["restored"]) is int
             and row["count"]==row["restored"]>0,"restored operations")
        need(row["plans"] and set(row["plans"].values())=={"DONE"},"audited tasks")
        need(row["published"] is True and row["pages"],"published team view")
        seen = set()
        for page in row["pages"]:
            pair = (page["id"],page["scope"])
            need(pair not in seen and all(map(text,pair)) and page["selected"]==row["commit"]
                 and page["disputes"]==[] and page["status"]=="current"
                 and page["allowed"]["publish"] is True,"unrestricted page")
            seen.add(pair)
    need(live==cold,"cold copy differs")
    return live["view"]
