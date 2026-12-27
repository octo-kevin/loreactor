"""Judge a stated criterion, preserving all older observations and their own evidence."""
from collections import defaultdict
import posixpath
from graphlib import TopologicalSorter, CycleError

from .analysis import require
from .codec import digest, fields, text
from .effective import effective, _covers
from .gate import gate
from .cross import guarded
from .materials import instant
from .projection import requirements
from .workspace import event, get

KEYS = ("id", "revision", "scope", "criterion")


def _current(frame, link):
    state = effective(frame, link["id"], link["scope"])
    fact = next((r for r in state["effective"] if r["ref"] == link["revision"]), None)
    require(fact and link["criterion"] in fact.get("criteria", []), "UNKNOWN_CRITERION")
    return fact


def _matches(row, link):
    return all(row.get(k) == link[k] for k in KEYS)


def criterion(work, data):
    keys = ("op","expect","mode","actor","basis","at",*KEYS)
    require(fields(data, keys, ("expected",)) and all(text(data[k]) for k in keys)
            and data["mode"] in ("objective","subjective")
            and (data["mode"] == "objective") == ("expected" in data), "INVALID_CRITERION")
    instant(data["at"])
    frame = work.frame(data["expect"])
    _current(frame,data)
    require(not any(r["kind"] == "criterion" and _matches(r["content"],data)
                    for r in frame["operations"].values()), "ALREADY_DEFINED")
    rev = data["revision"]
    row = event(data["op"],"criterion",dict(data,depends=[rev]),
                refs=[rev] if rev in frame["operations"] else [])
    return work.append([row], expect=data["expect"])


def _proof(value):
    """Compare references lexically. Never resolve arbitrary files or URLs on a reader's host."""
    if not text(value) or "://" in value:
        return value
    path, marker, anchor = value.partition("#")
    return posixpath.normpath(path) + marker + anchor


def _prior_reports(frame, data, rule):
    for op,row in frame["operations"].items():
        if row["kind"] != "task.report":
            continue
        report = row["content"]
        body = report["body"]
        if body.get("revision") != data["product"]:
            continue
        prep = get(frame, report["preparation"], "task.prepare")["content"]
        task = get(frame, prep["plan"], "plan")["content"]["tasks"][prep["task"]]
        if not any(c["revision"] != rule["revision"] and
                   all(c[k] == rule[k] for k in ("id","scope","criterion")) for c in task["criteria"]):
            continue
        claims = [v.get("evidence") for group in ("tdd","acceptance")
                  if isinstance(body.get(group), dict) for v in body[group].values() if isinstance(v, dict)]
        if any(_proof(v) == _proof(data["proof"]) for v in claims):
            yield op


def _reuse(frame, data, rule):
    require(text(data.get("clearance")) and text(data.get("reuse")), "RECHECK_REQUIRED")
    old = get(frame,data["reuse"],"evidence")["content"]
    approval = get(frame,data["clearance"],"clearance")["content"]
    check = get(frame,approval.get("check"),"recheck")["content"]
    require(approval["decision"] == "reuse" and approval["version"] == check["version"]
            and check["subject"] == data["reuse"] and check["before"] == old["revision"]
            and check["after"] == rule["revision"] and old["status"] == "verified"
            and all(check[k] == old[k] == rule[k] for k in ("id","criterion","scope"))
            and _proof(old["proof"]) == _proof(data["proof"]) and old.get("product") == data["product"],
            "RECHECK_REQUIRED")
    return [data["reuse"],data["clearance"]]


def _task(work, frame, data, rule, passed):
    op = data.get("report")
    if not op:
        return []
    claim = get(frame, op, "task.report")["content"]
    prep = get(frame,claim["preparation"],"task.prepare")["content"]
    task = get(frame,prep["plan"],"plan")["content"]["tasks"][prep["task"]]
    require(any(_matches(c,rule) for c in task["criteria"])
            and claim["body"]["revision"] == data["product"], "WRONG_REPORT")
    check = gate(work,dict(expect=frame["version"],plan=prep["plan"],task=prep["task"]))
    require(check.get("report") == op and (not passed or check["status"] == "DONE"), "STALE_REPORT")
    if data["role"] == "delegated_agent":
        require(claim["body"]["reviewer_type"] == "delegated_agent"
                and claim["body"]["reviewer"] == data["actor"] and claim["review"], "REVIEW_REQUIRED")
    return [op+"#check"]


def outcome(work, data):
    keys = ("op","expect","rule","product","environment","observed","proof","actor","role","at")
    require(fields(data, keys, ("verdict","actual","reuse","clearance","report","prior"))
            and all(text(data[k]) for k in keys)
            and data["role"] in ("human","tool","delegated_agent"), "INVALID_OUTCOME")
    frame = work.frame(data["expect"])
    rule = get(frame,data["rule"],"criterion")["content"]
    _current(frame,rule)
    check = guarded(frame,rule["id"],rule["scope"])
    require(check["allowed"]["accept"],"ACTION_RESTRICTED",reasons=check["reasons"])
    require(instant(data["at"]) >= instant(rule["at"]), "TIME_ORDER")
    if rule["mode"] == "objective":
        require("actual" in data and "verdict" not in data, "OBJECTIVE_VALUE_REQUIRED")
        passed = digest(data["actual"]) == digest(rule["expected"])
    else:
        require("actual" not in data and data.get("verdict") in ("passed","failed")
                and data["role"] != "tool", "REVIEW_REQUIRED")
        passed = data["verdict"] == "passed"
    require(data["role"] != "delegated_agent" or text(data.get("report")), "REVIEW_REQUIRED")
    refs = [data["rule"]] + _task(work,frame,data,rule,passed)
    repeated = {k for k,r in frame["operations"].items() if r["kind"] == "evidence"
                and r["content"].get("revision") != rule["revision"]
                and all(r["content"].get(f) == rule[f] for f in ("id","scope","criterion"))
                and r["content"].get("product") == data["product"]
                and _proof(r["content"].get("proof")) == _proof(data["proof"])}
    reports = set(_prior_reports(frame, data, rule))
    require(not (repeated or reports) or (text(data.get("reuse")) and data["reuse"] in repeated),
            "RECHECK_REQUIRED", matches=sorted(repeated | reports))
    if "reuse" in data or "clearance" in data:
        refs.extend(_reuse(frame,data,rule))
    prior = data.get("prior")
    old = {uid:r["content"] for uid,r in frame["operations"].items()
           if r["kind"] == "outcome" and _matches(r["content"],rule)}
    heads = old.keys() - {r.get("prior") for r in old.values()}
    require((not old and prior is None) or (text(prior) and heads == {prior}),
            "PRIOR_REQUIRED", heads=sorted(heads))
    if prior:
        require(instant(old[prior]["at"]) <= instant(data["at"]), "TIME_ORDER")
        refs.append(prior)
    link = {k:rule[k] for k in KEYS}
    fact = rule["revision"]
    if fact in frame["operations"]:
        refs.append(fact)
    body = dict(data, **link, status="passed" if passed else "failed", historical=[prior] if prior else [],
                depends=[fact])
    op = data["op"]
    evidence = dict(body,status="verified" if passed else "failed",outcome=op)
    rows = [event(op,"outcome",body,refs=refs),event(op+"#evidence","evidence",evidence,refs=[op])]
    result = work.append(rows, expect=data["expect"])
    return dict(result, status=body["status"],evidence=op+"#evidence")


def _aggregate(values):
    return ("failed" if "failed" in values else
            "passed" if values and set(values) == {"passed"} else "pending")


def _condition(frame, fact, key):
    rows = {op:row["content"] for op,row in frame["operations"].items()
            if row["kind"] == "outcome" and row["content"].get("revision") == fact["ref"]
            and row["content"].get("criterion") == key and row["content"].get("id") == fact["id"]
            and _covers(row["content"].get("scope"),fact["area"])}
    heads = rows.keys() - {r.get("prior") for r in rows.values()}
    proofs = fact["evidence"][key]
    status = "passed" if proofs else "pending"
    if len(heads) > 1:
        status = "pending"
    elif any(rows[h]["status"] == "failed" for h in heads):
        status = "failed"
    return dict(criterion=key,revision=fact["ref"],scope=fact["area"],status=status,
                current=sorted(heads),evidence=proofs,
                observations=[dict(r,op=k) for k,r in sorted(rows.items(),key=lambda i:(i[1].get("at",""),i[0]))])


def outcomes(work, data):
    require(fields(data, (), ("expect","id","scope")) and all(map(text,data.values())), "INVALID_QUERY")
    frame = work.frame(data.get("expect"))
    scope = data.get("scope","*")
    ids = {r["id"] for r in requirements(frame).values()}
    require("id" not in data or data["id"] in ids, "UNKNOWN_REQUIREMENT")
    children = defaultdict(set)
    result = {}
    for rid in sorted(ids):
        state = effective(frame,rid,scope)
        if not (state["effective"] or state["disputes"]) and rid != data.get("id"):
            continue
        conditions = []
        for fact in state["effective"]:
            for parent in fact.get("parents", []):
                children[parent].add(rid)
            conditions.extend(_condition(frame,fact,k) for k in fact["evidence"])
        result[rid] = dict(conditions=conditions, conflicts=state["disputes"],
                           gaps=state["gaps"], revisions=[r["ref"] for r in state["effective"]])
    try:
        ordered = list(TopologicalSorter({k:sorted(children[k]) for k in result}).static_order())
    except CycleError:
        require(False,"CONTAINMENT_CYCLE")
    for rid in ordered:
        row = result[rid]
        row["children"] = sorted(children[rid])
        states = [result[k]["status"] for k in row["children"]]
        states.extend(x["status"] for x in row["conditions"])
        if row["conflicts"] or row["gaps"]:
            states.append("pending")
        row["status"] = _aggregate(states)
    if "id" in data:
        keep = {data["id"]}
        for k in reversed(ordered):
            if k in keep:
                keep.update(children[k])
        result = {k:v for k,v in result.items() if k in keep}
    return dict(version=frame["version"],requirements=result,
                status=_aggregate([v["status"] for v in result.values()]))
