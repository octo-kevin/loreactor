"""Translate versioned impact paths into scoped, append-only review obligations."""
from .analysis import names, require
from .codec import digest, fields, text
from .effective import effective, overlaps, scopes
from .impact import domains, impact, intersect
from .trace import catalog, diff
from .workspace import event, get


def _uses(body, owner, area):
    uses = body.get("uses")
    if not uses:
        owners = body.get("requirements") or [body.get("id") or owner]
        require(names(owners), "INVALID_OWNER")
        uses = [dict(id=rid, scope=body.get("scope") or area, criterion=body.get("criterion"))
                for rid in owners]
    require(isinstance(uses, list), "INVALID_USE")
    for use in uses:
        require(isinstance(use, dict) and text(use.get("id")) and scopes(use.get("scope"))
                and (use.get("criterion") is None or text(use["criterion"])), "INVALID_USE")
        for scope in sorted(intersect(domains(area), domains(use["scope"]))):
            yield use["id"], scope, use.get("criterion")


def _register(op, details):
    key = digest(details)
    ref = op+"#"+key
    body = dict(details, version=key, status="pending", historical=details["path"])
    return event(ref, "recheck", body, refs=[op], change=op)


def _checks(frame, data, page, nodes):
    known = {r["content"].get("version") for r in frame["operations"].values()
             if r["kind"] == "recheck"}
    result = {}
    for kind in ("review", "possible"):
        for entry in page[kind]:
            ref = entry["ref"]
            body = nodes[ref]["content"]
            for rid, area, criterion in _uses(body, data["id"], entry["scope"]):
                details = dict(id=rid, scope=area, criterion=criterion, subject=ref,
                               target=body.get("target") or ref, category=kind,
                               before=data["before"], after=data["after"],
                               path=entry.get("path", [data["before"], ref]),
                               relation=entry.get("reasons", entry.get("via", [])))
                row = _register(data["op"], details)
                if row["content"]["version"] not in known:
                    result[row["op_id"]] = row
    return list(result.values())


def assess(work, data):
    keys = ("op", "expect", "before", "after", "scope", "id", "reason")
    require(fields(data, keys, ("mode", "location"))
            and all(text(data[k]) for k in keys)
            and data.get("mode", "changed") in ("changed", "relocate"), "INVALID_ASSESSMENT")
    frame = work.frame(data["expect"])
    nodes = catalog(frame)
    a, b = data["before"], data["after"]
    page = impact(frame, a, b, scope=data["scope"], repo=work.repo)
    delta = diff(frame, a, b, repo=work.repo)
    old, new = nodes[a]["content"], nodes[b]["content"]
    domain = intersect(domains(old.get("scope")), domains(new.get("scope")))
    require(intersect(domains(data["scope"]), domain), "DISJOINT_SCOPE")
    require(not any(old.get(k) and new.get(k) and old[k] != new[k] for k in ("id", "target")),
            "DIFFERENT_TARGET")
    op = data["op"]
    rows, moved = [], []
    refs = [x for x in (a, b) if x in frame["operations"]]
    if data.get("mode") == "relocate":
        require(text(data.get("location")) and nodes[a]["kind"] == nodes[b]["kind"] == "knowledge"
                and text(old.get("claim")) and old.get("rule") == new.get("rule")
                and set(delta["fields"]) <= {"position", "fragment", "version", "use", "at"},
                "VALUE_CHANGED")
        candidates = page["review"] + page["relocate"]
        touched = {r["ref"] for r in candidates}
        moved = sorted({r["ref"] for r in candidates if not touched.intersection(r["path"][1:-1])})
        rows.append(event(op+"#same", "equivalence", dict(before=a, after=b, scope=data["scope"],
                          status="verified", location=data["location"], reason=data["reason"],
                          historical=[a,b]), refs=refs))
    else:
        rows = _checks(frame, data, page, nodes)
    checks = [dict(r["content"], ref=r["op_id"]) for r in rows if r["kind"] == "recheck"]
    tasks = [r["subject"] for r in checks if nodes[r["subject"]]["kind"] == "task"]
    followup = None
    if tasks:
        followup = op+"#next"
        body = dict(id=data["id"], scope=data["scope"], target=new.get("target") or data["id"],
                    status="pending", previous=sorted(set(tasks)), before=a, after=b, historical=[op])
        rows.append(event(followup, "followup", body, refs=[op], change=op))
    body = dict(data, fields=delta["fields"], basis=delta["basis"], relocated=moved,
                gaps=page["gaps"], followup=followup, checks=[c["ref"] for c in checks],
                historical=[a,b])
    rows.append(event(op, "assessment", body, refs=refs))
    result = work.append(rows, expect=frame["version"])
    return dict(result, **{k: body[k] for k in ("basis","fields","relocated","followup")}, checks=checks,
                impact_gaps=page["gaps"])


def _closed(frame):
    return {ref: uid for uid, row in frame["operations"].items() if row["kind"] == "clearance"
            and row["content"].get("status") == "reviewed" for ref in row["refs"]
            if ref == row["content"].get("check")}


def resolve(work, data):
    keys = ("op", "expect", "check", "scope", "version", "actor", "proof", "decision")
    require(fields(data, keys, ("revision", "next")) and all(text(data[k]) for k in keys)
            and data["decision"] in ("reuse", "invalidate", "propagate", "change"), "INVALID_REVIEW")
    frame = work.frame(data["expect"])
    ref = data["check"]
    check = get(frame, ref, "recheck")["content"]
    require(ref not in _closed(frame), "ALREADY_REVIEWED")
    require(data["version"] == check["version"] and data["scope"] == check["scope"],
            "VERSION_MISMATCH")
    refs = [ref]
    if data["decision"] == "change":
        require(text(data.get("revision")), "DECISION_REQUIRED")
        row = get(frame, data["revision"], "revision")["content"]
        live = effective(frame, check["id"], check["scope"])["effective"]
        require(row.get("id") == check["id"] and row.get("target") == check["target"]
                and text(row.get("decision")) and any(i["ref"] == data["revision"] for i in live)
                and check["subject"] in row.get("supersedes", []), "DECISION_REQUIRED")
        get(frame, row["decision"], "decision")
        refs.append(data["revision"])
    elif data["decision"] == "propagate":
        require(names(data.get("next")) and data["next"], "MISSING_NEXT")
        for uid in data["next"]:
            target = get(frame, uid, "recheck")["content"]
            require(uid != ref and uid not in _closed(frame)
                    and target["before"] == check["before"] and target["after"] == check["after"]
                    and check["subject"] in target["path"][:-1], "UNRELATED_CHECK")
    body = dict(data, id=check["id"], subject=check["subject"], criterion=check["criterion"],
                status="reviewed", reviewed_version=data["version"], closes=[ref], historical=refs)
    action = event(data["op"], "clearance", body, refs=refs, change=ref)
    return work.append([action], expect=frame["version"])


def rechecks(work, data):
    require(fields(data, (), ("expect","id","scope")) and all(map(text, data.values())), "INVALID_QUERY")
    frame = work.frame(data.get("expect"))
    closed = _closed(frame)
    rows = [dict(row["content"], ref=key, by=closed.get(key))
            for key,row in sorted(frame["operations"].items()) if row["kind"] == "recheck"
            and ("id" not in data or data["id"] == row["content"].get("id"))
            and overlaps(data.get("scope","*"), row["content"].get("scope"))]
    return dict(version=frame["version"], pending=[r for r in rows if not r["by"]],
                reviewed=[r for r in rows if r["by"]])


def unregistered(frame, page, current):
    """Registered subjects are enforced by eligibility on each use and its clearance."""
    covered = [(r["content"].get("subject"), r["content"].get("scope"))
               for r in frame["operations"].values() if r["kind"] == "recheck"
               and r["content"].get("before") == page["before"]
               and r["content"].get("after") in current]
    def pending(entry):
        return entry["ref"] not in current and not any(
            entry["ref"] == ref and (scope in ("*", "project") or entry["scope"] == scope)
            for ref, scope in covered)
    return dict(page, **{k: [r for r in page[k] if pending(r)] for k in ("review", "possible")})
