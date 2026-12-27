"""Shared, deterministic checks against immutable Git entries, independent of the local DB."""
from hashlib import sha256
import os
from pathlib import PurePosixPath

from .analysis import names, require
from .check import RULE as INTAKE, check, tree_oid
from .codec import canonical, text
from .effective import effective
from .errors import LoreactorError
from .identity import PROJECT, decode_marker, marker
from .impact import known_scopes, reverse
from .impact_state import pending_impacts
from .legacy_links import pending_decisions, unresolved
from .merge_state import inspect_cases
from .restore import DIRECTORY
from .snapshot import Entry, Snapshot, git, pin
from .trace import catalog
from .technical import classify
from .tree_bindings import bindings
from .tree_records import decode

RULE = "tree-check/4"


def _tree(repo, revision, path=None):
    limit = ("--",path) if path else ()
    raw = git(repo,"ls-tree","-rz","--full-tree",revision,*limit)
    return [Entry.parse(item) for item in raw.split(b"\0") if item]


def _parents(repo, commit):
    raw = git(repo,"cat-file","commit",commit).partition(b"\n\n")[0]
    return [line[7:].decode("ascii") for line in raw.splitlines() if line.startswith(b"parent ")]


def _watch(paths):
    require(names(paths),"INVALID_WATCH")
    for item in paths:
        path = PurePosixPath(item)
        require(not path.is_absolute() and path.parts and ".." not in path.parts
                and str(path)==item and path.parts[0]!=".loreactor","INVALID_WATCH")
    return sorted(paths)


def _prior_objects(repo, parent, current, project, problems):
    """Check past losses against the candidate tree so an exact restore works at once."""
    if git(repo,"rev-parse","--is-shallow-repository").strip()==b"true":
        problems.append(dict(code="SHALLOW_HISTORY"))
        return
    raw = git(repo,"log","--format=","--raw","--no-abbrev","--no-renames","--full-history",
              "-m","-z","--diff-filter=DTM",parent,"--",DIRECTORY,PROJECT).split(b"\0")
    for meta,name in zip(raw[::2],raw[1::2]):
        path = os.fsdecode(name)
        previous = meta.split()[2].decode("ascii")
        if path==PROJECT:
            if project!=decode_marker(git(repo,"cat-file","blob",previous)):
                problems.append(dict(code="PROJECT_MARKER_CHANGED",path=path,parent=parent))
        elif current.get(path)!=Entry(path,previous,"100644"):
            problems.append(dict(code="MISSING_HISTORY",path=path,parent=parent,expected=previous))


def _read(repo, entries, parents, problems):
    current = {e.path:e for e in entries}
    files, project = {}, None
    for e in entries:
        path = e.path
        if path.startswith((".loreactor/local/",".loreactor/acceptance/")):
            problems.append(dict(code="LOCAL_STATE_INCLUDED",path=path))
        if path.startswith(DIRECTORY+"/") or path in (PROJECT,DIRECTORY):
            if e.mode!="100644" or path==DIRECTORY:
                problems.append(dict(code="INVALID_RECORD_FILE",file=path))
                continue
            raw = git(repo,"cat-file","blob",e.oid)
            if path==PROJECT:
                try:
                    project = decode_marker(raw)
                except LoreactorError as exc:
                    problems.append(exc.as_dict())
            else:
                files[path] = raw
    for parent in parents:
        try:
            old = marker(repo,parent)
            if old and old!=project:
                problems.append(dict(code="PROJECT_MARKER_CHANGED",path=PROJECT,parent=parent))
            for record in _tree(repo,parent,DIRECTORY):
                if current.get(record.path)!=record:
                    problems.append(dict(code="SEALED_FILE_CHANGED",file=record.path,parent=parent))
            _prior_objects(repo,parent,current,project,problems)
        except LoreactorError as exc:
            problems.append(dict(exc.as_dict(),parent=parent))
    return files,project


def _authority(repo, entries, rows, files, oid, problems):
    # A project initialized empty has no historical M1 coverage to verify.
    if not any(r["kind"] in ("history.step","history.document","review","coverage.receipt") for r in rows.values()):
        return None
    try:
        return check(repo,staged=True,_changes=[],_fixed=(entries,files,oid))
    except LoreactorError as exc:
        for issue in exc.details.get("problems",[exc.as_dict()]):
            problems.append({k:v for k,v in issue.items() if k in (
                "code","target","scope","rule","field","op_id","op_ids","reason","file","path","line")})
    return None


def _reviews(rows, problems):
    """Impact checks are distinct from intake rechecks carrying a decision."""
    from .impact_review import clears
    cleared = set()
    for uid,row in rows.items():
        if row["kind"]!="clearance":
            continue
        data = row["content"]
        key = data.get("check")
        check = rows.get(key,{})
        if check.get("kind")!="recheck":
            continue
        target = check["content"]
        if clears(rows, row):
            cleared.add(key)
        else:
            problems.append(dict(code="INVALID_CLEARANCE",id=target.get("id"),
                                 scope=target.get("scope","*"),ops=[uid,key]))
    for key,row in rows.items():
        body = row["content"]
        if row["kind"]=="assessment":
            for ref in body.get("checks",[]):
                check = rows.get(ref,{})
                if check.get("kind")!="recheck" or key not in check["refs"]:
                    problems.append(dict(code="MISSING_RECHECK",ops=[key,ref],scope=body.get("scope","*"),
                                         id=body.get("id")))
        if row["kind"]=="recheck" and "decision" not in body and key not in cleared:
            problems.append(dict(code="REVIEW_REQUIRED",id=body.get("id"),scope=body.get("scope","*"),
                                 version=body.get("version"),target=body.get("target"),ops=[key]))


def _actions(repo, frame, problems):
    rows = frame["operations"]
    ids = set()
    cases = inspect_cases(rows)
    held = pending_decisions(rows)
    for op,entry in rows.items():
        body = entry["content"]
        if entry["kind"]=="revision":
            owner, area = body.get("id"), body.get("scope")
            if (not text(owner) or not text(body.get("target",owner)) or not known_scopes(area)):
                problems.append(dict(code="UNKNOWN_TARGET_OR_SCOPE",scope="*",ops=[op]))
                continue
            ids.add(owner)
            if "merge_case" in body and cases.get(body["merge_case"],{}).get("revision")!=op:
                problems.append(dict(code="INVALID_RESOLUTION",id=owner,scope=area,ops=[op]))
            if body.get("decision") in held:
                problems.append(dict(code="LEGACY_REVIEW_REQUIRED",id=owner,scope=area,ops=[op]))
        if entry["kind"] in ("merge.review","merge.decision") and body.get("case") not in cases:
            problems.append(dict(code="MISSING_CASE",scope="*",ops=[op]))
    nodes = catalog(frame)
    users = reverse(nodes)
    ids.update(node["content"]["id"] for node in nodes.values() if node["kind"] == "fact"
               and node["content"].get("baseline") and not node["content"].get("history"))
    for owner in sorted(ids):
        state = effective(frame,owner)
        for page in pending_impacts(frame, state, nodes, users=users, sources_only=True):
            for group in ("review", "possible", "gaps"):
                for item in page[group]:
                    problems.append(dict(code="UNREVIEWED_DEPENDENCY", id=item.get("id") or owner,
                                         scope=item["scope"], group=group, reason=item.get("code"),
                                         ops=[page["before"], page["after"], item["ref"]]))
        for issue in state["disputes"]:
            problems.append(dict(code="DISPUTE",reason=issue["reason"],id=owner,scope=issue["area"],
                                 target=issue["target"],ops=issue["heads"],
                                 **({"technical_errors":issue["technical_errors"]}
                                    if "technical_errors" in issue else {})))
        for gap in state["gaps"]:
            if gap["code"] in ("UNKNOWN_SCOPE_OR_LINEAGE","UNKNOWN_TARGET","STALE_TECHNICAL_BASIS"):
                problems.append(dict(gap,id=owner))
    for ref,item in cases.items():
        if item["type"]=="bypass":
            from .resolution import verify_notice
            try:
                verify_notice(repo,item)
            except LoreactorError as exc:
                problems.append(dict(code="BYPASS_PROOF_UNAVAILABLE",id=item["id"],scope=item["scope"],
                                     ops=[ref],reason=exc.code))
        if item["missing"]:
            problems.append(dict(code="MERGE_REVIEW_REQUIRED",id=item["id"],scope=item["scope"],
                                 version=item["version"],target=item.get("target"),ops=[ref,*item["path"]],
                                 missing=item["missing"]))


def _reference(repo, item, rows):
    # A new file may be registered only for reference, without adopting any of its claims.
    data = item.get("new")
    if not data or item.get("old") or item.get("use"):
        return False
    for row in rows.values():
        body = row["content"]
        if row["kind"]!="source" or body.get("origin")!="repo" or not text(body.get("purpose")):
            continue
        if body.get("path")!=data["path"] or body.get("version")!=data["version"]:
            continue
        original = rows.get(body.get("original"),{})
        if (original.get("kind")=="original" and body["original"] in row["refs"]
                and data["mode"] in ("100644","100755")
                and original["content"].get("identity")==sha256(git(repo,"cat-file","blob",data["version"])).hexdigest()):
            return True
    return False


def _materials(repo, before, entries, frame, watch, parents, problems):
    from .update_review import admission, covers
    update = admission(repo,parents,entries,frame["operations"])
    from .legacy import compare_entries
    from .merge_candidates import material_findings
    prior = Snapshot.scan(before,repo).files if before else []
    rows = frame["operations"]
    tracked = {s["path"] for row in rows.values() for s in row["sources"]}
    if frame["checked"]:
        receipt = rows[frame["checked"]["review"]]["content"]
        tracked.update(c["path"] for c in receipt["baseline"]["coverage"] if c["state"]!="excluded")

    def keep(entry):
        return (not watch or entry.path in tracked or
                any(entry.path==p or entry.path.startswith(p+"/") for p in watch))

    old,new = (list(filter(keep,items)) for items in (prior,entries))
    report = compare_entries(repo,old,new,frame,before=before,after=frame["version"])
    for item in material_findings(report,rows):
        if covers(update,item,rows):
            continue
        if item["code"]=="UNREVIEWED_MATERIAL":
            if _reference(repo,item,rows):
                continue
            a,b = item["old"],item["new"]
            path = (b or a)["path"]
            if item.get("use") is None and not list(unresolved(rows,[dict(
                    code="SOURCE_CHANGED",path=path,reviewed=a and a["version"],observed=b and b["version"])])):
                # Identity equality alone must not excuse a type change or a moved file.
                if not a or not b or (a["path"]==b["path"] and a["version"]!=b["version"]):
                    continue
        else:
            path = item.get("path") or (item.get("new") or item.get("old") or {}).get("path")
        problems.append(dict(code=item["code"],path=path,key=item["key"],missing=item.get("missing",[]),
                             fragments=item.get("uncovered",[]),ops=item.get("affected",[]),scope="*"))
    return update


def _guard(problems, fn, *args):
    try:
        return fn(*args,problems)
    except LoreactorError as exc:
        problems.append(exc.as_dict())
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,RecursionError) as exc:
        problems.append(dict(code="INVALID_TREE_INPUT",reason=type(exc).__name__,section=fn.__name__))


def evaluate(repo, entries, parents, *, base=None, watch=()):
    """The index and committed readers supply exactly the same inputs to this function."""
    watch = _watch(list(watch))
    algorithm = git(repo,"rev-parse","--show-object-format").decode("ascii").strip()
    oid = tree_oid(entries,algorithm)
    problems = []
    files,project = _read(repo,entries,parents,problems)
    rows,locations,faults = decode(files)
    problems.extend(faults)
    checked = _guard(problems,_authority,repo,entries,rows,files,oid)
    before = base
    if before:
        require(pin(before,repo)==before,"PINNED_INPUT_REQUIRED")
        require(bool(parents),"BASE_UNAVAILABLE")
        git(repo,"merge-base","--is-ancestor",before,parents[0],error="NOT_RECEIVING_BASE")
    if checked:
        before = checked["commit"]
    frame = dict(operations=rows,checked=checked,version=oid,check_rule=INTAKE,gaps=[],
                 technical=classify(repo, rows, checked, tips=parents, entries=entries))
    _guard(problems,bindings,repo,rows)
    _guard(problems,_reviews,rows)
    _guard(problems,_actions,repo,frame)
    update = _guard(problems,_materials,repo,before,entries,frame,watch,parents)
    for p in problems:
        if "ops" in p:
            p["locations"] = [loc for uid in p["ops"] for loc in locations.get(uid,[])]
    ordered = {canonical(p):p for p in problems}
    result = dict(rule=RULE,tree=oid,parents=parents,project=project,base=before,watch=watch,
                  operations=len(rows),problems=[ordered[k] for k in sorted(ordered)],passed=not problems)
    if update:
        result["pending_updates"] = [update["path"]]
    return result,rows,locations,files


def committed(repo,ref,*,base=None,watch=()):
    commit = pin(ref,repo)
    entries = _tree(repo,commit)
    report = evaluate(repo,entries,_parents(repo,commit),base=base,watch=watch)[0]
    require(report["tree"]==git(repo,"rev-parse",commit+"^{tree}").decode("ascii").strip(),
            "TREE_MISMATCH")
    return report
