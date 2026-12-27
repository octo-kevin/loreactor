"""Locate and process incoming material without treating Git's merge as a decision."""
from collections import defaultdict
import sys

from .analysis import names, require
from .codec import fields, loads, text
from .fragments import RULE as PARTITION, partition
from .impact import reverse, HISTORIC, ENDED
from .legacy_links import RULE, identity, proposal_uses, reviews, unresolved
from .lineage import advance
from .materials import collection, instant
from .query_snapshot import snapshot
from .snapshot import Snapshot, git
from .trace import catalog
from .workspace import Workspace, event, get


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
        if row["kind"] == "source" and body.get("origin") == "repo":
            if not body.get("gap"):
                uses[op] = body
                replaced.add(body.get("prior"))
            elif body.get("gap") == "unread":
                # A new reference needs its staged blob even when removing the
                # file from the index leaves no delta against the base tree.
                uses[op] = body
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


def _affected(nodes, links, refs):
    seen, queue = set(), list(refs)
    while queue:
        key = queue.pop()
        if key in seen:
            continue
        seen.add(key)
        for ref, role in links.get(key,()):
            node = nodes[ref]
            if (role not in HISTORIC | {"display"} and node["content"].get("status") not in ENDED
                    and not node["content"].get("history") and not node["kind"].startswith("legacy.")):
                queue.append(ref)
    return sorted(seen)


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
    nodes = catalog(frame)
    links = reverse(nodes)
    locations = defaultdict(list)
    for op, node in nodes.items():
        if node["content"].get("history") or node["kind"].startswith(("history.","legacy.","coverage.")):
            continue
        for src in node["sources"]:
            locations[src["path"],src["version"]].append((op,src))
    changes = []
    for kind,a,b in _pairs(old,new):
        first = _parts(repo,a)
        delta = _parts(repo,b,first)
        if not first["fragments"] and not delta["fragments"]:
            continue
        origins = _anchors(first,delta)
        changed = [p for p in delta["fragments"] if p["review"]]

        basis, seeds = set(),set()
        if a:
            for op,src in locations[a.path,a.oid]:
                if not origins or "start" not in src or any(not p["start"] or
                    p["start"] <= src.get("end",src["start"]) and p["end"] >= src["start"] for p in origins):
                    basis.add(op)
                    seeds.add(op)
        prior, target = _info(a), _info(b)
        item = dict(kind=kind, old=prior, new=target, key=identity(prior,target), basis=sorted(basis),
                    fragments=changed, removed=delta["removed"],
                    reused=len(delta["fragments"])-len(changed),
                    affected=_affected(nodes,links,seeds) if changed or origins else [])
        changes.append(_evidence(item,rows))
    carried, mismatches = _outstanding(rows,new,{c["key"] for c in changes})
    blocking = [c["key"] for c in changes if c["blocking"]]
    return dict(rule=RULE, before=before, after=after, version=frame["version"], items=changes,
                carried=carried,mismatches=mismatches,
                blocking=blocking+[r["key"] for r in carried+mismatches])


def scan(repo, before, after=None):
    require(text(before) and (after is None or text(after)), "INVALID_REQUEST")
    frame = snapshot(repo,ref=after)
    require(frame["commit"], "HEAD_UNAVAILABLE")
    start, end = Snapshot.scan(before,repo), Snapshot.scan(frame["commit"],repo)
    git(repo,"merge-base","--is-ancestor",start.commit,end.commit,error="NOT_RECEIVING_BASE")
    result = compare_entries(repo,start.files,end.files,frame,before=start.commit,after=end.commit)
    parents = git(repo,"rev-list","--parents","-n","1",end.commit).decode().split()[1:]
    return dict(result,parents=parents,branch=frame["branch"],gaps=frame["gaps"])


def _current(work, data):
    instant(data["at"])
    view = scan(work.repo,data["before"])
    require(view["version"] == data["expect"], "SNAPSHOT_CHANGED")
    item = next((c for c in view["items"] if c["key"] == data["key"]),None)
    require(item is not None,"STALE_DIFFERENCE")
    return view,item,work.frame(view["version"])


def capture(work, data):
    keys = ("expect","before","key","at","purpose")
    require(fields(data,(*keys,"requirements")) and all(text(data[k]) for k in keys)
            and names(data["requirements"]) and data["requirements"], "INVALID_CAPTURE")
    view,item,frame = _current(work,data)
    key = item["key"]
    root, use = "legacy-"+key, "use-"+key
    if item["use"]:
        old = get(frame,root,"legacy.capture")["content"]
        require(old["purpose"] == data["purpose"] and old["requirements"] == data["requirements"],
                "DIFFERENT_USE",use=item["use"])
        return dict(version=view["version"],written=0,use=item["use"],capture=root)
    details = {k:item[k] for k in ("key","old","new","kind","affected","basis")}
    details.update({k:view[k] for k in ("before","after","parents","branch")})
    details.update({k:data[k] for k in ("purpose","requirements","at")})
    target = item["new"]
    raw = dict(op=use,expect=view["version"],purpose=data["purpose"],at=data["at"],
               context=root,requirements=data["requirements"])
    if target:
        raw.update(origin="repo",locator=target["path"],version=target["version"])
        prior = [k for k in item["basis"] if frame["operations"].get(k,{}).get("kind") == "source"]
        if len(prior) == 1:
            raw["prior"] = prior[0]
    else:
        raw.update(origin="external",locator="removed:"+item["old"]["path"],version=item["old"]["version"])
    existing = [op for op,r in sorted(frame["operations"].items())
                if target and r["kind"] == "source" and r["content"].get("origin") == "repo"
                and any(s.get("commit") and s["path"] == target["path"]
                        and s["version"] == target["version"] for s in r["sources"])
                and all(r["content"].get(k) == expected for k,expected in (
                    ("path",target["path"]),("version",target["version"]),
                    ("purpose",data["purpose"]),("requirements",data["requirements"])))]
    if existing:
        use, incoming = existing[0], []
    else:
        incoming, _, _, _ = collection(work,raw)
    incoming.append(event(root,"legacy.capture",dict(details,use=use),
                          refs=[use]+[k for k in item["basis"] if k in frame["operations"]]))
    return dict(work.append(incoming,expect=view["version"]),use=use,capture=root)


def review(work, data):
    keys = ("before","expect","key","at","proof","actor","mode")
    require(fields(data,keys,("decisions",)) and all(text(data[k]) for k in keys)
            and data["mode"] in ("retain","change") and names(data.get("decisions",[])),
            "INVALID_LEGACY_REVIEW")
    view,item,frame = _current(work,data)
    require(item["use"], "CAPTURE_REQUIRED")
    require(not item["uncovered"],"ANALYSIS_REQUIRED",fragments=item["uncovered"])
    choices = data.get("decisions",[])
    require(not item["pending"] and set(choices) == set(item["decisions"]), "DECISION_REQUIRED")
    changing = any(s in ("confirmed","retired") for s in item["decisions"].values())
    require(changing == (data["mode"] == "change"), "DECISION_REQUIRED")
    if item["reviews"]:
        return dict(version=view["version"],written=0,review=item["reviews"][0])
    root = "legacy-"+item["key"]
    body = dict(data,capture=root,points=item["points"],decisions=choices,
                affected=item["affected"],after=view["after"],status="reviewed")
    op = "review-"+identity(item["key"],[item["points"],sorted(choices)])
    row = event(op,"legacy.review",body,refs=[root,*item["points"],*choices])
    return dict(work.append([row],expect=frame["version"]),review=op)


def install(commands):
    parser = commands.add_parser("legacy",help="inspect or explicitly process incoming material")
    actions = parser.add_subparsers(required=True)
    check = actions.add_parser("scan")
    check.add_argument("before")
    check.add_argument("--after")
    check.set_defaults(run=lambda args:scan(".",args.before,args.after))
    for name,fn in (("capture",capture),("review",review)):
        action = actions.add_parser(name)
        action.set_defaults(handler=fn,run=lambda args:args.handler(Workspace(),loads(sys.stdin.buffer.read())))
