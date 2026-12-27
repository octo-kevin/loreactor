"""Permit one reviewed local replacement. The ordinary committed review still decides delivery."""

from .analysis import require
from .check import index_entries
from .codec import fields, text
from .fragments import partition
from .legacy_links import identity, reviews, unresolved
from .restore import DIRECTORY, inspect_ref
from .snapshot import Entry, git

KIND = "material.update"
KEYS = ("op","parent","path","before","after","actor","proof","at")


def _validate(data):
    from .materials import instant
    require(fields(data,KEYS) and all(text(data[k]) for k in KEYS),"INVALID_UPDATE")
    instant(data["at"])


def _version(path,oid,mode):
    return dict(path=path,version=oid,mode=mode)


def _pair(repo,entries,body):
    """Read both objects by exact path. A worktree edit can never change the approved bytes."""
    path = body["path"]
    raw = git(repo,"ls-tree","-rz","--full-tree",body["parent"])
    old = {e.path:e for e in (Entry.parse(r) for r in raw.split(b"\0") if r)}
    new = {e.path:e for e in entries}
    a,b = old.get(path),new.get(path)
    require(not path.startswith((".loreactor/","docs/current/")) and a and b and a!=b
            and a.mode==b.mode and a.mode in ("100644","100755")
            and a.oid==body["before"] and b.oid==body["after"],"INVALID_UPDATE_PAIR")
    changed = {p for p in old.keys()|new.keys()
               if not p.startswith(DIRECTORY+"/") and old.get(p)!=new.get(p)}
    require(changed=={path},"UPDATE_NOT_ISOLATED")
    fragments = partition(b,git(repo,"cat-file","blob",b.oid))["fragments"]
    require(fragments and fragments[0]["kind"] not in ("opaque","empty","pointer"),
            "UNSUPPORTED_UPDATE")
    return a.mode


def _registered(rows,body,mode):
    old = _version(body["path"],body["before"],mode)
    new = _version(body["path"],body["after"],mode)
    key = identity(old,new)
    require("legacy-"+key not in rows,"UPDATE_ALREADY_CAPTURED")
    bindings = set()
    for op,row in rows.items():
        data = row["content"]
        if row["kind"]!="legacy.capture" or data.get("new")!=old:
            continue
        use = rows.get(data.get("use"),{})
        source = use.get("content",{})
        if (use.get("kind")=="source" and source.get("origin")=="repo"
                and source.get("path")==old["path"] and source.get("version")==old["version"]
                and not source.get("gap") and any(reviews(rows,data["key"]))):
            bindings.add(data["use"])
    require(bindings,"UNREVIEWED_PARENT_MATERIAL")
    return sorted(bindings)


def review_update(work,data):
    """Record a deliberate pre-commit decision. Do not create a fact, source or outcome."""
    from .workspace import event
    require(fields(data,(*KEYS,"expect")) and text(data["expect"]),"INVALID_UPDATE")
    body = {k:data[k] for k in KEYS}
    _validate(body)
    frame = work.frame(data["expect"])
    require(frame["commit"]==body["parent"] and frame["healthy"],"STALE_UPDATE")
    mode = _pair(work.repo,index_entries(work.repo),body)
    rows = inspect_ref(body["parent"],work.repo)["operations"]
    refs = _registered(rows,body,mode)
    record = event(body["op"],KIND,dict(body,mode=mode),refs=refs)
    return dict(work.append([record],expect=data["expect"]),status="pending_review")


def pending(rows):
    """Only an actual capture and review of this exact transition can lift the hold."""
    for op,row in rows.items():
        if row["kind"]!=KIND:
            continue
        data = row["content"]
        path,mode = data.get("path"),data.get("mode")
        version = data.get("after")
        key = identity(_version(path,data.get("before"),mode),_version(path,version,mode))
        for _,review,capture in reviews(rows,key):
            use = rows.get(capture.get("use"),{})
            source = use.get("content",{})
            if (capture.get("before")==review.get("before")==data.get("parent")
                    and text(capture.get("after")) and capture["after"]==review.get("after")
                    and use.get("kind")=="source"
                    and source.get("origin")=="repo" and source.get("path")==path
                    and source.get("version")==version and not source.get("gap")
                    and any(s.get("commit")==capture["after"] for s in use["sources"])):
                break
        else:
            yield op,row


def admission(repo,parents,entries,rows):
    """An approval can only travel with its one file, on its immediate and sole parent."""
    waiting = list(pending(rows))
    if not waiting:
        return None
    require(len(waiting)==1,"UPDATE_REVIEW_REQUIRED")
    op,row = waiting[0]
    body = dict(row["content"])
    mode = body.pop("mode",None)
    _validate(body)
    require(parents==[body["parent"]] and row["head"]==body["parent"] and op==body["op"],
            "UPDATE_REVIEW_REQUIRED",path=body["path"])
    require(_pair(repo,entries,body)==mode,"INVALID_UPDATE_PAIR")
    prior = inspect_ref(body["parent"],repo)["operations"]
    require(rows.keys()-prior.keys()=={op} and all(rows.get(k)==v for k,v in prior.items()),
            "UPDATE_NOT_ISOLATED")
    require(row["refs"]==_registered(prior,body,mode),"INVALID_UPDATE")
    return body


def covers(accepted,item,rows):
    if not accepted:
        return False
    if item["code"]=="STALE_MATERIAL":
        history = dict(code="SOURCE_CHANGED",path=accepted["path"],reviewed=item.get("version"),
                       observed=accepted["before"])
        return (item.get("path")==accepted["path"] and item.get("observed")==accepted["after"]
                and not any(unresolved(rows,[history])))
    new = item.get("new") or {}
    return (item["code"]=="UNREVIEWED_MATERIAL" and not item.get("use")
            and item.get("kind") in ("added","modified") and new.get("path")==accepted["path"]
            and new.get("version")==accepted["after"])
