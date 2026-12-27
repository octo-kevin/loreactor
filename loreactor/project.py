"""Adopt empty worktrees without modifying user documents, branches or the index."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from . import local_guard
from .analysis import require
from .batches import SCHEMA
from .codec import canonical, loads
from .errors import LoreactorError
from .identity import FORMAT, PROJECT, decode_marker, head, marker, repository_id
from .journal import Journal, local_path, validate
from .query_snapshot import _branch, snapshot
from .restore import files_at, inspect, manifest
from .retention import _history_gaps
from .snapshot import git, pin


def _pending(root):
    path = local_path(root,"local","journal.sqlite3")
    local_guard.require_index(root,path)
    if not path.exists():
        return {}, set(), []
    try:
        require(path.is_file() and path.stat().st_size, "INDEX_UNREADABLE", path=str(path))
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)],"INDEX_UNREADABLE")
            rows = db.execute("""SELECT raw, e.state FROM operations o LEFT JOIN exports e USING(batch)
                                WHERE o.batch IS NULL OR e.state IN ('sealed','reserved')""")
            pending = {}
            for raw,state in rows:
                row = loads(raw)
                validate(row)
                pending[row["op_id"]] = (row,state or "pending")
            known, sealed = set(), []
            for raw,state in db.execute("SELECT manifest,state FROM exports WHERE state IN ('sealed','reserved')"):
                plan = loads(raw)
                known.update([plan["manifest"],*(p["file"] for p in plan["parts"])])
                if state == "sealed":
                    sealed.append(plan)
            return pending,known,sealed
    except (sqlite3.Error, LoreactorError, KeyError, TypeError) as exc:
        raise LoreactorError("INDEX_UNREADABLE", path=str(path),
                             remedy="preserve local files and recover in a separate checkout") from exc


def _names(root, *opts):
    return {os.fsdecode(name) for name in git(root,"ls-files","-z",*opts).split(b"\0") if name}


def _inputs(root, commit):
    files = files_at(commit,root) if commit else {}
    records = inspect(files)
    if commit:
        gaps = _history_gaps(root,commit)
        require(not gaps, "HISTORY_INCOMPLETE", gaps=gaps)
    return files, records


def _other_seals(root, branch, project, pending, sealed):
    """Recognize complete local exports on their owning branch without importing its history."""
    candidates = {}
    for plan in sealed:
        keys = [k for part in plan["parts"] for k in part["ops"]]
        if not keys or not all(k in pending and pending[k][1] == "sealed" for k in keys):
            continue
        origin = pending[keys[0]][0]["branch"]
        if origin and origin != branch and all(pending[k][0]["branch"] == origin for k in keys):
            candidates.setdefault(origin, []).append((plan,keys))
    if not candidates:
        return []
    pins, confirmed = local_guard.read(root), []
    for origin, batches in candidates.items():
        ref = "refs/heads/" + origin
        try:
            git(root, "check-ref-format", ref)
            tip = pin(ref, root)
            if repository_id(root, tip) != project:
                continue
            owner = local_guard.owner(root, origin)
            files, rows = _inputs(root, tip)
            if pin(ref, root) != tip:
                continue
        except LoreactorError:
            # A removed or damaged source branch cannot release local work.
            continue
        for plan, keys in batches:
            path = plan["manifest"]
            if path not in files or canonical(manifest(path, files[path])) != canonical(plan):
                continue
            if all(k in rows and canonical(rows[k]) == canonical(pending[k][0])
                   and local_guard.matches(rows[k], pins.get(k), owner) for k in keys):
                confirmed.append(plan)
    return confirmed


def open_project(repo=".", *, action="open"):
    """Only the checked-out revision can supply shared batches. Never reset a journal."""
    require(action in ("init","open","before-switch"), "INVALID_REQUEST")
    root = Path(os.fsdecode(git(repo,"rev-parse","--show-toplevel").rstrip(b"\n"))).resolve()
    commit, branch = head(root), _branch(root)
    path = local_path(root,"project.json")
    fixed = marker(root,commit)
    local = decode_marker(path.read_bytes()) if path.is_file() else None
    require(not fixed or fixed == local, "PROJECT_MARKER_CHANGED", path=PROJECT)
    files, records = _inputs(root,commit)
    pending,known,sealed = _pending(root)
    paths = _names(root,"--cached","--others","--exclude-standard")
    orphans = {p for p in paths if p.startswith(".loreactor/records/")} - set(files) - known
    require(not orphans,"UNINDEXED_BATCH",paths=sorted(orphans),
            remedy="preserve local batches and inspect the original worktree before switching")
    documents = sorted(p for p in paths if not p.startswith(".loreactor/"))
    if commit:
        documents = sorted(set(documents) | {os.fsdecode(p) for p in
            git(root,"ls-tree","--name-only","-rz",commit).split(b"\0") if p and not p.startswith(b".loreactor/")})
    base = dict(branch=branch,commit=commit,worktree=str(root))
    if not (fixed or local or records or pending):
        if documents or action != "init":
            return dict(base, state="intake_required" if documents else "uninitialized", documents=documents,
                        project=None, safe=not documents, remedy="M1 intake" if documents else "project init")
        if local_path(root,"local",".gitignore").exists():
            local_guard.ignored(root)
        local_path(root,"records").mkdir(parents=True,exist_ok=True)
        with path.open("xb") as out:
            local = uuid4().hex
            out.write(canonical(dict(schema=FORMAT,records=SCHEMA,id=local))+b"\n")
    project = local or repository_id(root,commit)
    confirmed = _other_seals(root,branch,project,pending,sealed)
    for plan in confirmed:
        for part in plan["parts"]:
            for key in part["ops"]:
                pending.pop(key)
    require(head(root)==commit and _branch(root)==branch,"SNAPSHOT_CHANGED")
    count = 0
    if action != "before-switch":
        plans = [manifest(name,raw) for name,raw in files.items() if name.endswith(".json")]
        count = Journal(root).import_records(records.values(),committed=plans+confirmed)
    frame = snapshot(root)
    require(frame["commit"] == commit and frame["branch"] == branch, "SNAPSHOT_CHANGED")
    held = {}
    visible = frame["operations"]
    for key,(row,state) in pending.items():
        if key not in visible or row != visible[key]:
            held[key] = dict(branch=row["branch"],head=row["head"],state=state)
    safe = not (held or frame["local"] or frame["gaps"] or (local and not fixed))
    if held:
        remedy = "return to the original branch and base; undo a rename before sealing its local records"
    elif frame["gaps"]:
        remedy = "resolve the reported gaps before switching"
    elif not safe:
        remedy = "seal this branch and commit its marker and batches before switching"
    else:
        remedy = None
    return dict(base, state="managed" if visible or documents else "empty",
                project=project, repository=frame["repository"],
                version=frame["version"],visible=sorted(visible), imported=count, local=frame["local"],
                held=held, safe=safe, gaps=frame["gaps"],remedy=remedy)


def install(commands):
    parser = commands.add_parser("project",help="initialize, open or protect a worktree")
    parser.add_argument("action",choices=("init","open","before-switch"))
    parser.set_defaults(run=lambda args:open_project(action=args.action))
