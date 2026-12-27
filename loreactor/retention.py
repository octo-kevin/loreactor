"""Protect the complete provenance of historical and current decisions before soft cleanup."""
from collections import deque
import os

from .analysis import names, require
from .codec import digest, fields, text
from .effective import scopes
from .materials import instant
from .projection import cleaned_drafts
from .snapshot import Entry, git
from .trace import catalog
from .workspace import event

ROOTS = {"revision","decision","fact","history.document","review","coverage.receipt",
         "plan.review","mandate","mandate.review","task.report","task.check","task.observation",
         "outcome","evidence","issue","clearance","conflict","bypass","criterion"}


def _history_gaps(repo, commit):
    if git(repo,"rev-parse","--is-shallow-repository").strip() == b"true":
        return [dict(code="SHALLOW_HISTORY")]
    directory = ".loreactor/records"
    # Losing a whole batch can leave a syntactically valid tree. Check replaced objects too.
    raw = git(repo,"log","--format=","--raw","--no-abbrev","--no-renames","--full-history",
              "-m","-z","--diff-filter=DTM",commit,"--",directory).split(b"\0")
    if not raw[0]:
        return []
    present = git(repo,"ls-tree","-rz",commit,"--",directory)
    seen = {e.path:e.oid for e in (Entry.parse(line) for line in present.split(b"\0") if line)}
    lost = set()
    for meta,path in zip(raw[::2],raw[1::2]):
        prior = meta.split()[2].decode("ascii")
        if seen.get(os.fsdecode(path)) != prior:
            lost.add(os.fsdecode(path))
    return [dict(code="MISSING_HISTORY",path=path) for path in sorted(lost)]


def _walk(nodes, seeds, protected, gaps, reason):
    queue = deque((k,[k]) for k in sorted(seeds))
    while queue:
        key,path = queue.popleft()
        if key in protected:
            continue
        if key not in nodes:
            gaps.append(dict(code="MISSING_REFERENCE", missing=key, path=path))
            continue
        protected[key] = dict(reason=reason,path=path)
        node = nodes[key]
        targets = set(node["links"])
        if text(node.get("baseline")) and node["baseline"] in nodes:
            targets.add(node["baseline"])
        queue.extend((k,path+[k]) for k in sorted(targets) if k not in protected)


def retention(work, data):
    require(fields(data, (), ("expect",)), "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    gaps = list(frame["gaps"]) + _history_gaps(work.repo,frame["commit"])
    nodes = catalog(frame)
    cleaned = cleaned_drafts(frame)
    drafts, roots, other = set(), set(), set()
    for key,node in nodes.items():
        body = node["content"]
        kind = node["kind"]
        if kind == "draft.cleanup" or key in cleaned:
            continue
        if kind in ROOTS:
            roots.add(key)
        elif ((kind == "note" and body.get("status") in ("draft","pending"))
              or (kind == "analysis" and body.get("status") == "draft")):
            drafts.add(key)
        else:
            other.add(key)
    protected = {}
    _walk(nodes,roots,protected,gaps,"authority")
    _walk(nodes,other,protected,gaps,"retained_record")
    for key in sorted(drafts - protected.keys()):
        if not scopes(nodes[key]["content"].get("scope")):
            protected[key] = dict(reason="unknown_scope",path=[key])
    for key in cleaned & protected.keys():
        gaps.append(dict(code="CLEANED_REFERENCE",ref=key,path=protected[key]["path"]))
    return dict(version=frame["version"], gaps=gaps, protected=protected, cleaned=sorted(cleaned),
                candidates=[] if gaps else sorted(drafts - protected.keys()))


def cleanup(work, data):
    keys = ("op","expect","actor","reason","at")
    require(fields(data, (*keys,"selection")) and all(text(data[k]) for k in keys)
            and names(data["selection"]) and data["selection"], "INVALID_CLEANUP")
    instant(data["at"])
    table = retention(work, dict(expect=data["expect"]))
    require(not table["gaps"], "HISTORY_INCOMPLETE", gaps=table["gaps"])
    chosen = set(data["selection"])
    refused = chosen - set(table["candidates"])
    require(not refused, "PROTECTED_RECORD", records={k:table["protected"].get(k) for k in sorted(refused)})
    frame = work.frame(data["expect"])
    nodes = catalog(frame)
    for key in set(table["candidates"]) - chosen:
        dependents = chosen & nodes[key]["links"].keys()
        require(not dependents, "DRAFT_DEPENDENCY", owner=key, targets=sorted(dependents))
    body = dict(data, scope="project", status="archived", closes=sorted(chosen),
                historical=sorted(chosen), originals={k:digest(frame["operations"][k]) for k in sorted(chosen)})
    row = event(data["op"], "draft.cleanup", body, refs=sorted(chosen))
    result = work.append([row], expect=data["expect"])
    return dict(result, cleaned=sorted(chosen), retained_bytes=True)
