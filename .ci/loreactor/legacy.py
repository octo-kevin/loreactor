from collections import defaultdict
from .analysis import require
from .fragments import RULE as PARTITION, partition
from .legacy_links import RULE, identity, proposal_uses, reviews, unresolved
from .lineage import advance
from .snapshot import git


def _files(entries):
    return {e.path:e for e in entries if not e.path.startswith((".loreactor/", "docs/current/"))}


def _pairs(old, new):
    """Exact moves only. Leave ambiguous copies as additions and removals."""
    missing = old.keys() - new.keys()
    added = new.keys() - old.keys()
    by_value = defaultdict(list)
    for name in missing | added:
        e = (old if name in missing else new)[name]
        by_value[e.oid, e.mode].append(name)
    paired = set()
    for path in sorted(old.keys() | new.keys()):
        if path in paired:
            continue
        a, b = old.get(path), new.get(path)
        if a == b:
            continue
        if a and b:
            yield "modified", a, b
            continue
        names_ = set(by_value[(a or b).oid, (a or b).mode])
        if len(names_) == 2 and names_ & missing and names_ & added:
            paired.update(names_)
            yield "moved", old[next(iter(names_ & missing))], new[next(iter(names_ & added))]
        else:
            yield ("deleted" if a else "added"), a, b


def _info(entry):
    return dict(path=entry.path, version=entry.oid, mode=entry.mode) if entry else None


def _parts(repo, entry, previous=None):
    if not entry:
        return advance(previous,dict(files=[],rule=PARTITION,commit=None))
    raw = git(repo, "cat-file","blob",entry.oid) if entry.mode in ("100644","100755") else None
    doc = partition(entry,raw)
    return advance(previous,dict(files=[doc],rule=PARTITION,commit=entry.oid))


def _anchors(first, delta):
    """Repeated text in separate sections can still be unique within its own context."""
    prior, current = defaultdict(list), defaultdict(list)
    for part in first["fragments"]:
        prior[part["revision"]].append(part)
    for part in delta["fragments"]:
        current[part["revision"]].append(part)
    reused = set()
    for part in delta["fragments"]:
        key = part["revision"]
        if (part["change"] == "ambiguous" and len(prior[key]) == len(current[key]) == 1
                and prior[key][0]["identity"] in part["candidates"]):
            old = prior[key][0]
            part.update(parents=[old["id"]],identity=old["identity"],change="moved",review=False,
                        candidates=[])
            reused.add(old["id"])
    delta["removed"] = [p for p in delta["removed"] if p["id"] not in reused]
    parents = {p["start"]:p["parents"] for p in delta["fragments"] if p["parents"]}
    affected = set()
    for part in delta["fragments"]:
        if not part["review"]:
            continue
        affected.update(part["parents"])
        if not part["parents"]:
            for line in reversed(part["context"]):
                if line in parents:
                    affected.update(parents[line])
                    break
    return [p for p in first["fragments"] if p["id"] in affected] + delta["removed"]


def _outstanding(rows, entries, keys):
    carried, mismatches, replaced = [], [], set()
    uses = {}
    for op,row in rows.items():
        body = row["content"]
        if row["kind"] == "legacy.capture" and body["key"] not in keys:
            if not any(reviews(rows,body["key"])):
                carried.append(dict(key=body["key"],capture=op,before=body["before"],
                                    old=body["old"],new=body["new"],use=body["use"]))
        if row["kind"] == "source" and body.get("origin") == "repo" and not body.get("gap"):
            uses[op] = body
            replaced.add(body.get("prior"))
    for op,item in sorted(uses.items()):
        if op in replaced:
            continue
        path = item["path"]
        observed = entries[path].oid if path in entries else None
        if observed != item["version"]:
            gap = dict(code="SOURCE_CHANGED", path=path,reviewed=item["version"],observed=observed)
            if any(unresolved(rows,[gap])):
                mismatches.append(dict(key="mismatch-"+op,use=op,path=path,version=item["version"],
                                       observed=observed,sources=rows[op]["sources"]))
    return sorted(carried,key=lambda c:c["key"]),mismatches


def _evidence(item, rows):
    key = item["key"]
    cap = rows.get("legacy-"+key, {})
    use = cap.get("content", {}).get("use") if cap.get("kind") == "legacy.capture" else None
    points, proposals, decisions, pending = {}, set(), {}, set()
    covered = set()
    if use:
        require(use in rows, "MISSING_REFERENCE", op_id=use)
        for op,r in rows.items():
            body = r["content"]
            if r["kind"] == "knowledge" and body.get("use") == use:
                points[op] = body.get("fragment")
                covered.add(body.get("fragment"))
            if r["kind"] == "proposal.set" and use in proposal_uses(rows,op):
                proposals.add(op)
        replaced = {r["content"].get("prior") for r in rows.values() if r["kind"] == "proposal.set"}
        for p in proposals - replaced:
            pending.update(rows[p]["content"]["items"])
        for op,r in rows.items():
            if r["kind"] == "decision" and r["content"].get("proposal") in proposals:
                decisions[op] = r["content"]["status"]
                pending.difference_update(r["refs"])
    # A whole, non-text object can be read externally with explicit proof and position.
    gaps = [p["id"] for p in item["fragments"] if p["id"] not in covered
            and not (p["kind"] in ("opaque","pointer","empty") and
                     any(rows[k]["content"].get("proof") for k in points))]
    prior = [op for op, r, _ in reviews(rows,key) if set(decisions) == set(r["decisions"])
             and set(r["points"]) == set(points)]
    missing = []
    if not use:
        missing.append("capture")
    if gaps:
        missing.append("analysis")
    if pending:
        missing.append("confirmation")
    if not prior:
        missing.append("review")
    state = ("reviewed" if not missing else "untracked" if not use else "collected" if gaps else
             "awaiting_decision" if pending else "review_required")
    item.update(use=use, purpose=cap.get("content",{}).get("purpose"),
                status=state, missing=missing, blocking=bool(missing), pending=sorted(pending),
                decisions=decisions, reviews=prior, uncovered=gaps, points=sorted(points))
    return item


def compare_entries(repo, old_entries, new_entries, frame, *, before, after):
    """Accept verified Git entries. No access to an index, working copy or branch here."""
    old, new = _files(old_entries), _files(new_entries)
    rows = frame["operations"]
    require(not old and before is None, "UNSUPPORTED_CHECK_POLICY")
    changes = []
    for kind,a,b in _pairs(old,new):
        first = _parts(repo,a)
        delta = _parts(repo,b,first)
        if not first["fragments"] and not delta["fragments"]:
            continue
        origins = _anchors(first,delta)
        changed = [p for p in delta["fragments"] if p["review"]]

        require(a is None and not origins, "UNSUPPORTED_MATERIAL_CHANGE")
        basis = set()
        prior, target = _info(a), _info(b)
        item = dict(kind=kind, old=prior, new=target, key=identity(prior,target), basis=sorted(basis),
                    fragments=changed, removed=delta["removed"],
                    reused=len(delta["fragments"])-len(changed),
                    affected=[])
        changes.append(_evidence(item,rows))
    carried, mismatches = _outstanding(rows,new,{c["key"] for c in changes})
    blocking = [c["key"] for c in changes if c["blocking"]]
    return dict(rule=RULE, before=before, after=after, version=frame["version"], items=changes,
                carried=carried,mismatches=mismatches,
                blocking=blocking+[r["key"] for r in carried+mismatches])
