"""Compare index entries and an explicit selection, without staging or exporting."""
import os
from pathlib import Path
import sqlite3

from .analysis import names, require
from .check import index_entries, selected
from .codec import canonical
from .errors import LoreactorError
from .identity import PROJECT, decode_marker, head
from .journal import local_path, validate
from .query_snapshot import _branch, _local
from .restore import files_at, inspect
from .snapshot import git, pin
from .tree_check import committed, evaluate


def _parents(repo):
    first = head(repo)
    if not first:
        return []
    name = os.fsdecode(git(repo,"rev-parse","--git-path","MERGE_HEAD")).rstrip("\n")
    path = Path(repo)/name
    parents = [first]
    if path.is_file():
        for line in path.read_text(encoding="ascii").splitlines():
            require(pin(line,repo)==line,"INVALID_PARENT")
            parents.append(line)
    return parents


def _selection(repo, parents, batches, ops, rows, locations, files):
    previous, original = {}, {}
    for tip in parents:
        old = files_at(tip,repo)
        previous.update(inspect(old))
        original.update(old)
    require(names(batches) and names(ops) and not (batches and ops),"INVALID_SELECTION")
    chosen, plans = selected(repo,None if ops else batches)
    if ops:
        require(set(ops)<=chosen.keys(),"SELECTION_UNKNOWN",ops=sorted(set(ops)-chosen.keys()))
        chosen = {k:chosen[k] for k in ops}
        plans = {path:p for path,p in plans.items() if any(set(part["ops"]) & chosen.keys()
                                                          for part in p["parts"])}
    live = {r["op_id"]:r for r in _local(Path(repo).resolve(),_branch(repo))}
    problems = []
    expected = dict(previous)
    for uid,row in sorted(chosen.items()):
        validate(row)
        if row["op_id"]!=uid or live.get(uid)!=row or uid in previous:
            problems.append(dict(code="NOT_LOCAL_SELECTION", op=uid))
        if row["head"]:
            try:
                require(bool(parents),"STALE_LOCAL")
                git(repo,"merge-base","--is-ancestor",row["head"],parents[0],error="STALE_LOCAL")
            except LoreactorError:
                problems.append(dict(code="STALE_LOCAL",op=uid))
        expected[uid] = row

    parts, source = {}, {}
    for path,plan in sorted(plans.items()):
        for part in plan["parts"]:
            parts[part["file"]] = path
            for line,uid in enumerate(part["ops"],1):
                source[uid] = dict(op=uid,file=part["file"],manifest=path,line=line,batch=plan["batch"])
        if path not in files:
            problems.append(dict(code="MISSING_BATCH",file=path))
        elif files[path] != canonical(plan)+b"\n":
            problems.append(dict(code="CHANGED_BATCH",file=path))
    for path in sorted(files.keys()-original.keys()-plans.keys()-parts.keys()):
        problems.append(dict(code="UNEXPECTED_BATCH",file=path))
    for uid in sorted(chosen.keys()-source.keys()):
        problems.append(dict(code="UNBOUND_SELECTION",op=uid))
    missing = sorted(expected.keys()-rows.keys())
    extra = sorted(rows.keys()-expected.keys())
    changed = sorted(k for k in rows.keys() & expected.keys() if canonical(rows[k])!=canonical(expected[k]))
    for label,ids in (("MISSING_OPERATIONS",missing),("EXTRA_OPERATIONS",extra),("CHANGED_OPERATIONS",changed)):
        if ids:
            where = [item for op in ids for item in locations.get(op,[])]
            problems.append(dict(code=label,op_ids=ids,locations=where,
                                 expected=[source[k] for k in ids if k in source]))
    return dict(selected=sorted(chosen),batches=sorted(p["batch"] for p in plans.values()),
                missing=missing,extra=extra,changed=changed,problems=problems,passed=not problems)


def inspect_index(repo=".",*,base=None,batches=(),ops=(),watch=()):
    """Observe the index twice. Never initialize a workspace as a side effect."""
    parents,entries = _parents(repo),index_entries(repo)
    report, rows, locations, files = evaluate(repo,entries,parents,base=base,watch=watch)
    try:
        local = _selection(repo,parents,list(batches),list(ops),rows,locations,files)
        path = local_path(Path(repo).resolve(),"project.json")
        if path.is_file() and decode_marker(path.read_bytes())!=report["project"]:
            local["passed"] = False
            local["problems"].append(dict(code="PROJECT_MARKER_CHANGED",path=PROJECT))
    except LoreactorError as exc:
        local = dict(passed=False,problems=[exc.as_dict()])
    except (OSError,sqlite3.Error,AttributeError,KeyError,ValueError,IndexError,TypeError) as exc:
        local = dict(passed=False,problems=[dict(code="SELECTION_UNAVAILABLE",reason=type(exc).__name__)])
    if _parents(repo)!=parents or index_entries(repo)!=entries:
        local["passed"] = False
        local["problems"].append(dict(code="INDEX_CHANGED"))
    return dict(tree_check=report,selection=local,passed=report["passed"] and local["passed"])


def install(commands):
    check = commands.add_parser("inspect-tree",help="compare a staged or committed tree and its records")
    mode = check.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged",action="store_true")
    mode.add_argument("--ref")
    choice = check.add_mutually_exclusive_group()
    choice.add_argument("--batch",action="append",default=[])
    choice.add_argument("--op",action="append",default=[])
    check.add_argument("--base",help="pinned approved starting commit for material changes")
    check.add_argument("--watch",action="append",default=[],help="literal document path or directory")

    def run(args):
        if args.staged:
            report = inspect_index(".",base=args.base,batches=args.batch,ops=args.op,watch=args.watch)
        else:
            require(not args.batch and not args.op,"INVALID_SELECTION")
            core = committed(".",args.ref,base=args.base,watch=args.watch)
            report = dict(passed=core["passed"],tree_check=core)
        require(report["passed"],"TREE_CHECK_FAILED",report=report)
        return report

    check.set_defaults(run=run)
