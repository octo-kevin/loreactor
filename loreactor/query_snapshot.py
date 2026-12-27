"""Read-only anchor for every query. Never imports or exports the user's journal."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3

from . import local_guard
from .check import check, RULE as CHECK
from .codec import digest, loads
from .errors import LoreactorError
from .journal import local_path, validate
from .restore import files_at, inspect
from .snapshot import git, pin
from .identity import head, repository_id
from .legacy_links import unresolved
from .technical import classify
from .update_review import pending as pending_updates

RULE = "snapshot/1"


def _branch(repo):
    try:
        return os.fsdecode(git(repo,"symbolic-ref","--quiet","--short","HEAD")).strip()
    except LoreactorError:
        return None


def _local(repo, branch):
    path = local_path(repo,"local","journal.sqlite3")
    local_guard.require_index(repo,path)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        rows = db.execute("""SELECT raw FROM operations o LEFT JOIN exports e USING(batch)
                            WHERE o.batch IS NULL OR e.state IN ('sealed','reserved')
                            ORDER BY o.op_id""")
        result = []
        pins = local_guard.read(repo)
        active = local_guard.owner(repo) if pins else None
        for raw, in rows:
            row = loads(raw)
            validate(row)
            if row["branch"] == branch and local_guard.matches(row,pins.get(row["op_id"]),active):
                result.append(row)
        return result


def gap(code, row=None, **detail):
    content = row["content"] if row else {}
    return {"code":code,"scope":content.get("scope") or "*","target":content.get("id"),
            **({"op_id":row["op_id"]} if row else {}),**detail}


def snapshot(repo=".", *, ref=None, expect=None, strict_local=False):
    """Pin a commit once. Only an implicit ref admits current worktree operations."""
    root=Path(os.fsdecode(git(repo,"rev-parse","--show-toplevel").rstrip(b"\n"))).resolve()
    current=ref is None
    branch=_branch(root) if current else None
    commit=head(root) if current else pin(ref,root)
    repository=repository_id(root,commit)
    gaps, conflicts, local, files, records = [], {}, [], {}, {}
    state=None
    drift=[]
    try:
        files=files_at(commit,root) if commit else {}
        records=inspect(files)
        if any(r["kind"] in ("review","coverage.receipt") for r in records.values()):
            state=check(root,ref=commit,_changes=drift)
    except LoreactorError as exc:
        if exc.code=="CHECK_FAILED":
            for problem in exc.details["problems"]:
                gaps.append({"scope":"*",**problem})
        else:
            gaps.append({"scope":"*",**exc.as_dict()})
    if current:
        try:
            pending=_local(root,branch)
        except (sqlite3.Error,OSError,LoreactorError) as exc:
            if strict_local:
                if isinstance(exc, LoreactorError):
                    raise
                raise LoreactorError("INDEX_UNREADABLE") from exc
            pending=[]
            gaps.append(gap("LOCAL_UNAVAILABLE",reason=type(exc).__name__))
        attached={}
        for row in pending:
            uid=row["op_id"]
            if uid in records:
                if records[uid]!=row:
                    conflicts[uid]=[records.pop(uid),row]
                    gaps.append(gap("OP_ID_CONFLICT",row))
                continue
            base=row["head"]
            if base and not commit:
                attached[base]=False
            if base and base not in attached:
                try:
                    git(root,"merge-base","--is-ancestor",base,commit)
                    attached[base]=True
                except LoreactorError:
                    attached[base]=False
            if (base and not attached[base]) or row["content"].get("requires_commit",commit)!=commit:
                gaps.append(gap("STALE_LOCAL",row,head=base))
                continue
            local.append(uid)
            records[uid]=row
        if branch!=_branch(root) or commit!=head(root):
            raise LoreactorError("SNAPSHOT_CHANGED",commit=commit)
    if not state:
        # Empty-project initialization has no intake coverage to flag additions.
        # A committed temporary reference still requires an exact addition review.
        for uid,row in records.items():
            body = row["content"]
            if (row["kind"] == "source" and body.get("origin") == "repo"
                    and body.get("gap") == "unread" and uid not in local):
                for target in body.get("requirements") or [None]:
                    drift.append(dict(code="SOURCE_CHANGED", path=body["path"], reviewed=None,
                                      observed=body["version"], target=target, op_id=uid))
    for op,row in pending_updates(records):
        if op not in local:
            gaps.append(dict(code="UPDATE_REVIEW_REQUIRED",scope="*",op_id=op,
                             path=row["content"].get("path")))
    if drift:
        gaps.extend({"scope":"*",**g} for g in unresolved(records,drift))
    for op in records.values():
        for target in op["refs"]:
            if target not in records:
                gaps.append(gap("MISSING_REFERENCE",op,missing=target))
    worktree=str(root) if current else None
    roles = classify(root, records, state, tips=[commit])
    identity = [RULE,CHECK,repository,commit,branch,worktree,sorted(local),
                [(uid,digest(records[uid])) for uid in sorted(local)],conflicts,gaps]
    if roles or (state and state["resolved"]):
        identity.append(["intake-roles/1", roles, state["binding"]])
    version=digest(identity)
    if expect is not None and expect!=version:
        raise LoreactorError("SNAPSHOT_CHANGED",expected=expect,observed=version,commit=commit)
    return dict(version=version,repository=repository,commit=commit,branch=branch,worktree=worktree,
                current=current,rule=RULE,check_rule=CHECK,healthy=not gaps,gaps=gaps,
                batches=sorted(p for p in files if p.endswith(".json")),operations=records,
                conflicts=conflicts,local=sorted(local),checked=state,technical=roles,
                intake_binding=(version, state["binding"]) if state else None,
                states={k:r["content"].get("status","recorded") for k,r in records.items()})


def describe(data):
    keys=("version","repository","commit","branch","worktree","current","rule","check_rule",
          "healthy","gaps","batches","local","conflicts","states")
    info={k:data[k] for k in keys}
    checked=data["checked"] or {}
    info.update(binding=checked.get("binding"),review=checked.get("review"),
                coverage=checked.get("coverage",{}).get("id"),
                operations=[dict(op=k,kind=r["kind"],branch=r["branch"],head=r["head"],
                                 local=k in data["local"]) for k,r in sorted(data["operations"].items())])
    return info
