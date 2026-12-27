"""Verify the producer-specific relationships that an explicit refs list cannot express."""
from collections import defaultdict
from hashlib import sha256

from .analysis import names, require
from .codec import digest, fields, text
from .errors import LoreactorError
from .legacy_links import unresolved, reviews
from .impact_review import closed
from .snapshot import Entry, git, pin


def _attachment(repo, rows, row):
    data = row["content"]
    key = data.get("artifact")
    raw = rows.get(key,{})
    require(raw.get("kind")=="artifact" and key in row["refs"] and data.get("uses")
            and isinstance(data.get("bindings"),dict) and data.get("bindings"),"INVALID_ATTACHMENT")
    fixed,path,oid = data["commit"],data["path"],data["version_id"]
    require(all(map(text,(fixed,path,oid))) and pin(fixed,repo)==fixed,"INVALID_ATTACHMENT")
    entry = git(repo,"ls-tree","-z","--full-tree",fixed,"--",":(literal)"+path).split(b"\0")
    require(len(entry)==2 and Entry.parse(entry[0]) in (Entry(path,oid,"100644"),Entry(path,oid,"100755"))
            and dict(commit=fixed,path=path,version=oid) in row["sources"],"INVALID_ATTACHMENT")
    payload = git(repo,"cat-file","blob",oid)
    checksum = sha256(payload).hexdigest()
    require(key=="artifact-"+checksum and data["sha256"]==checksum
            and raw["content"]==dict(sha256=checksum,size=len(payload)),"INVALID_ATTACHMENT")
    verified = {}
    reviews = [rows[k]["content"] for k in row["refs"] if rows.get(k,{}).get("kind")=="plan.review"]
    for use in data["uses"]:
        require(fields(use,("plan","task","id","scope","criterion","revision")) and all(map(text,use.values())),
                "INVALID_ATTACHMENT")
        task = use["plan"]+"#"+use["task"]
        linked = rows.get(task,{})
        condition = {k:use[k] for k in ("id","scope","revision","criterion")}
        require(task in row["refs"] and linked.get("kind")=="task"
                and condition in linked["content"].get("uses",[])
                and any(v.get("plan")==use["plan"] and use["task"] in v.get("approve",[]) for v in reviews),
                "INVALID_ATTACHMENT")
        verified[task] = linked["content"]["task_version"]
    require(data["bindings"]==verified,"INVALID_ATTACHMENT")


def _knowledge(rows, row):
    data = row["content"]
    key = data["use"]
    source = rows.get(key,{})
    require(key in row["refs"] and source.get("kind")=="source" and text(data.get("claim"))
            and text(data.get("position")) and text(data.get("conditions")),"INVALID_KNOWLEDGE")
    original = source["content"]
    require(original.get("version") in (None,data.get("version")),"INVALID_KNOWLEDGE")
    fragment = data.get("fragment")
    if fragment:
        require(any(f["id"]==fragment for f in original["fragments"]) and any(
            s.get("fragment")==fragment and s["version"]==data["version"] and s["path"]==original["path"]
            for s in row["sources"]),"INVALID_KNOWLEDGE")


def _retired_references(rows,record):
    """An old coverage pass may have observed unscoped, reference-only material.

    Its original findings remain part of history. Only exact invalidations of every
    listed use can close this particular transition. Never infer a business scope.
    """
    analysis = record["content"]
    old,new = analysis["before"],analysis["after"]
    owner,scope = analysis.get("id"),analysis.get("scope")
    if not text(owner) or not text(scope) or not analysis.get("checks"):
        return False
    origins = [rows[k]["content"] for k in (old,new)]
    if (origins[0]["path"]!=origins[1]["path"]
            or any(v.get("gap") or v.get("requirements")!=[owner] for v in origins)):
        return False
    # The two actual files must have been separately captured and reviewed.
    authorized = set()
    seen = set()
    for entry in rows.values():
        if entry["kind"]!="legacy.capture":
            continue
        key = entry["content"]["key"]
        if entry["content"].get("use") not in (old,new):
            continue
        for vote,review,capture in reviews(rows,key):
            use = capture["use"]
            src = rows[use]["content"]
            file = capture.get("new") or {}
            if (file.get("version")!=src["version"] or file.get("path")!=src["path"]
                    or review["mode"]!="retain" or review["decisions"]):
                continue
            seen.add(use)
            if use==old:
                authorized.update([review["capture"],vote])
                authorized.update(k for k in review["points"]
                                  if rows[k]["content"].get("use")==old)
    if seen!={old,new}:
        return False
    cleared = closed(rows)
    retired = set()
    for ref in analysis["checks"]:
        if ref not in cleared or rows[ref]["change_id"]!=record["op_id"]:
            return False
        check = rows[ref]["content"]
        if (rows[cleared[ref]]["content"]["decision"]!="invalidate"
                or check["id"]!=owner or check["scope"]!=scope or check["subject"] not in authorized):
            return False
        retired.add(check["subject"])
    if retired!=authorized or len(retired)!=len(analysis["checks"]):
        return False
    return all(gap.get("code")=="UNKNOWN_SCOPE" and gap.get("scope")==scope
               and gap.get("ref") in retired for gap in analysis["gaps"])


def _source(repo, rows, op, row):
    body = row["content"]
    original = body["original"]
    require(original in row["refs"] and rows.get(original,{}).get("kind")=="original","MISSING_ORIGINAL")
    if body.get("origin")=="repo" and body.get("gap") not in ("unavailable","restricted","unread"):
        path,oid = body["path"],body["version"]
        matches = [s for s in row["sources"] if s.get("path")==path and s.get("version")==oid]
        require(len(matches)==1 and text(matches[0].get("commit")),"MISSING_SOURCE",path=path)
        fixed = matches[0]["commit"]
        require(pin(fixed,repo)==fixed,"INVALID_ORIGINAL",path=path)
        raw = git(repo,"ls-tree","-z","--full-tree",fixed,"--",":(literal)"+path).split(b"\0")
        require(len(raw)==2 and Entry.parse(raw[0]) in (Entry(path,oid,"100644"),Entry(path,oid,"100755")),
                "INVALID_ORIGINAL",path=path)
        identity = sha256(git(repo,"cat-file","blob",oid,error="BLOB_UNAVAILABLE")).hexdigest()
        require(identity==rows[original]["content"]["identity"],"INVALID_ORIGINAL",path=path)
    prior = body.get("prior")
    if not prior or body.get("origin")!="repo":
        return
    require(prior in row["refs"] and rows.get(prior,{}).get("kind")=="source","MISSING_SOURCE")
    before = rows[prior]["content"]
    if before.get("version") in (None,body.get("version")) or before.get("origin")!="repo":
        return
    gap = dict(code="SOURCE_CHANGED",path=before["path"],reviewed=before["version"],
               observed=body["version"] if body["path"]==before["path"] else None)
    if not any(unresolved(rows,[gap])):
        return
    for record in rows.values():
        analysis = record["content"]
        if (record["kind"]=="assessment" and (analysis.get("before"),analysis.get("after"))==(prior,op)
                and text(analysis.get("reason"))
                and prior in record["refs"] and op in record["refs"]
                and all(rows.get(k,{}).get("kind")=="recheck" for k in analysis["checks"])
                and (not analysis.get("gaps") or _retired_references(rows,record))):
            return
    require(False,"SOURCE_REVIEW_REQUIRED",path=body["path"],prior=prior)


def _proposal(rows, key, row):
    body = row["content"]
    analysis = rows[body["analysis"]]
    require(analysis["kind"]=="interpretation" and body["analysis"] in row["refs"]
            and names(body["items"]) and body["items"],"INVALID_PROPOSAL")
    contents, groups = [], defaultdict(list)
    for item in body["items"]:
        option = rows[item]["content"]
        require(rows[item]["kind"]=="proposal" and item in row["refs"] and option["proposal"]==key
                and item==key+"#"+option["key"] and option["op"]==item
                and option["version"]==digest({k:v for k,v in option.items() if k!="version"}),
                "INVALID_PROPOSAL")
        contents.append(option)
        if option.get("group"):
            groups[option["group"]].append(option["key"])
    expected = digest([{k:v for k,v in body.items() if k!="proposal_version"}, analysis["content"], contents])
    require(groups==body["groups"] and body["proposal_version"]==expected,"INVALID_PROPOSAL")


def _vote(rows, key, row, sets, votes):
    data = row["content"]
    page = data.get("proposal")
    require(text(page) and page in row["refs"] and rows.get(page,{}).get("kind")=="proposal.set",
            "INVALID_DECISION")
    entry = rows[page]["content"]
    item = page+"#"+data["key"]
    require(item in row["refs"] and item in entry["items"] and rows.get(item,{}).get("kind")=="proposal"
            and key==data["op"]+"#decision#"+data["key"] and text(data["reply"]) and text(data["actor"]),
            "INVALID_DECISION")
    option = rows[item]["content"]
    require(data["version"]==option["version"] and entry["proposal_version"]==data["proposal_version"]
            and all(data[k]==option[k] for k in ("id","scope","target","base")),"INVALID_DECISION")
    from .revision import ACTIONS
    require(data["action"] in ACTIONS and data["status"] == (
            "parsed" if row["kind"]=="interpretation.review" else ACTIONS[data["action"]]),
            "INVALID_DECISION")
    group = option.get("group")
    if group:
        unit = page,group,data["op"],row["kind"]
        sets[unit] = entry["groups"][group]
        votes[unit][data["key"]] = (key, data["status"])
    if data["status"] not in ("confirmed","retired"):
        return
    uid = data["op"]+"#"+data["key"]
    value = rows.get(uid,{})
    require(value.get("kind")=="revision" and key in value["refs"]
            and value["content"].get("decision")==key,"MISSING_REVISION",expected=uid)
    expected = dict(option["after"],id=data["id"],scope=data["scope"],target=data["target"],decision=key,
                    status=data["status"],supersedes=[data["base"]] if data["base"] else [])
    require(value["content"]==expected and row["change_id"]==value["change_id"]==rows[page]["change_id"],
            "REVISION_MISMATCH",expected=uid)


def _groups(sets, votes):
    for unit, required in sorted(sets.items()):
        page,name,op,kind = unit
        seen = votes[unit]
        accepted = {s in ("confirmed","retired") for _,s in seen.values()}
        if not names(required) or set(required)!=seen.keys() or len(accepted)!=1:
            yield dict(code="INCOMPLETE_GROUP",scope="*",ops=[page]+[k for k,_ in seen.values()],
                       group=name,decision=op,kind=kind,expected=required,observed=sorted(seen))


def bindings(repo, rows, problems):
    sets,votes = {},defaultdict(dict)
    for key,row in rows.items():
        kind,data = row["kind"],row["content"]
        try:
            if kind=="proposal.set":
                _proposal(rows,key,row)
            if kind=="attachment":
                _attachment(repo,rows,row)
            if kind=="knowledge":
                _knowledge(rows,row)
            if kind=="source":
                _source(repo,rows,key,row)
            if kind in ("decision","interpretation.review") and "conflict" not in data:
                _vote(rows,key,row,sets,votes)
            if kind=="revision" and "decision" in data:
                target = data["decision"]
                vote = rows.get(target,{})
                require(target in row["refs"] and vote.get("kind")=="decision"
                        and vote["content"].get("status")==data.get("status")
                        and key==vote["content"]["op"]+"#"+vote["content"]["key"],"INVALID_DECISION")
        except (KeyError,ValueError,TypeError,AttributeError,LoreactorError) as exc:
            problem = exc.as_dict() if isinstance(exc,LoreactorError) else dict(code="INVALID_BINDING")
            if kind in ("source","attachment") and text(data.get("path")):
                problem.setdefault("path",data["path"])
            problems.append(dict(problem,ops=[key],scope=data.get("scope","*"),id=data.get("id")))
    problems.extend(_groups(sets,votes))
