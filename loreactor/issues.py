"""Review history, affected task paths and proposed priorities, without re-planning."""
from .analysis import names, require
from .codec import fields, text
from .issue_state import heads
from .materials import instant
from .workspace import event, get

COST = ("low","medium","high")
FREQUENCY = ("once","repeated","frequent")
TYPES = ("structural","unknown","defect","improvement")


def _paths(plan, roots, propagate):
    require(names(roots) and roots and set(roots) <= plan["tasks"].keys(), "UNKNOWN_TASK")
    paths = {k:[k] for k in roots}
    if propagate:
        for key in plan["order"]:
            for parent in plan["tasks"][key]["inputs"]:
                if parent in paths and key not in paths:
                    paths[key] = paths[parent]+[key]
    return paths


def _priority(body):
    severity = body["severity"]
    blocking = body["blocking"]
    if blocking:
        level = "P0" if severity == "structural" else "P1"
    elif body["status"] in ("unaffected","resolved"):
        level = "closed"
    else:
        level = "P2" if body["frequency"] == "frequent" or len(body["affected"]) > 1 else "P3"
    return dict(body,priority=level,rationale=dict(correctness=severity,breach=body["breach"],
                spread=len(body["affected"]),frequency=body["frequency"],cost=body["cost"]))


def issue(work, data):
    keys = ("op","expect","issue","at","actor","found","owner","version","plan","id","scope",
            "severity","reproduce","impact","evidence","status","frequency","cost","next")
    require(fields(data, (*keys,"tasks","breach"), ("prior","reviews","fix","dissent","refs"))
            and all(text(data[k]) for k in keys) and data["severity"] in TYPES
            and data["cost"] in COST and data["frequency"] in FREQUENCY
            and type(data["breach"]) is bool and names(data.get("refs",[]))
            and all(text(data[k]) for k in ("prior","fix","dissent") if k in data)
            and data["status"] in ("open","deferred","resolved","unaffected"), "INVALID_ISSUE")
    frame = work.frame(data["expect"])
    when = instant(data["at"])
    plan = get(frame,data["plan"],"plan")["content"]
    paths = _paths(plan,data["tasks"],data["severity"] in ("unknown","structural"))
    latest = [r for r in heads(frame) if r["issue"] == data["issue"]]
    prior = data.get("prior")
    require((not latest and not prior) or (len(latest) == 1 and prior == latest[0]["op"]),
            "PRIOR_REQUIRED", heads=[r["op"] for r in latest])
    old = latest[0] if latest else {}
    if prior:
        require(instant(old["at"]) <= when, "TIME_ORDER")
    status = data["status"]
    previously_failed = old.get("blocking") and old["breach"]
    if status in ("unaffected","deferred") or (previously_failed and not data["breach"] and status != "resolved"):
        require(not previously_failed and not data["breach"] and data["severity"] == "improvement",
                "UNRESOLVED_FAILURE")
    if old.get("blocking") and status not in ("unaffected","resolved"):
        require(status == "open" and (data["breach"] or data["severity"] != "improvement"),
                "INCOMPLETE_REVIEW")
        require(old["batch"] == plan["batch"] and set(old["affected"]) <= paths.keys()
                and all(old[k] == data[k] for k in ("id","scope")), "SCOPE_LOST")
    if status in ("resolved","unaffected"):
        reviews = data.get("reviews")
        affected = set(paths) | (set(old["affected"]) if old.get("blocking") else set())
        require(isinstance(reviews,dict) and affected <= reviews.keys() and all(map(text,reviews.values()))
                and (status == "unaffected" or text(data.get("fix"))), "INCOMPLETE_REVIEW")
    block = status == "open" and (data["breach"] or data["severity"] != "improvement")
    body = dict(data, batch=plan["batch"], paths=paths, target=data["issue"], blocking=block,
                affected=[key for key in plan["order"] if key in paths])
    refs = [data["plan"]]+[data["plan"]+"#"+k for k in paths]+data.get("refs",[])
    if prior:
        refs.append(prior)
    rows = [event(data["op"],"issue",body,refs=refs,change=data["issue"])]
    if prior or status in ("resolved","unaffected","deferred"):
        close = ([prior] if prior else [])+([data["op"]] if status != "open" else [])
        rows.append(event(data["op"]+"#closure","change",
                          dict(scope="project",status="closed",closes=close),
                          refs=[data["op"]],change=data["issue"]))
    work.append(rows,expect=data["expect"])
    return _priority(body)


def issues(work,data):
    require(fields(data, (), ("batch","issue","expect")) and all(map(text,data.values())), "INVALID_QUERY")
    frame = work.frame(data.get("expect"))
    findings = []
    for row in heads(frame):
        if "issue" in data and row["issue"] != data["issue"]:
            continue
        history = []
        item = row
        seen = set()
        while True:
            require(item["op"] not in seen, "ISSUE_CYCLE")
            seen.add(item["op"])
            history.append(_priority(item))
            if not item.get("prior"):
                break
            item = get(frame,item["prior"],"issue")["content"]
        if "batch" not in data or any(r["batch"] == data["batch"] for r in history):
            findings.append(dict(_priority(row),history=history[::-1]))
    findings.sort(key=lambda r:(r["priority"],-len(r["affected"]),-FREQUENCY.index(r["frequency"]),
                                COST.index(r["cost"]),r["issue"],r["op"]))
    return dict(version=frame["version"],issues=findings,final="pending_user")
