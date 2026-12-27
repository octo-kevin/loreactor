"""Atomic single-worktree additions. Export, staging and commit are distinct steps."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3

from .analysis import require
from .batches import export
from .codec import digest, fields, text
from .cross import guarded
from .errors import LoreactorError
from .journal import Journal, insert, local_path
from .snapshot import git
from .projection import cleaned_drafts
from .query_snapshot import snapshot


def event(op, kind, body, *, refs=(), sources=(), change=None, baseline=None):
    """Internal input for typed producers; the CLI does not accept arbitrary event kinds."""
    require(text(op) and text(kind) and isinstance(body, dict), "INVALID_OPERATION")
    return dict(op_id=op, kind=kind, content=body, refs=list(dict.fromkeys(refs)),
                sources=list(sources), change_id=change, baseline=baseline)


def get(frame, op, kind=None):
    require(text(op) and op in frame["operations"], "MISSING_REFERENCE", op_id=op)
    row = frame["operations"][op]
    require(kind is None or row["kind"] == kind, "WRONG_KIND", op_id=op, expected=kind)
    return row


class Workspace:
    def __init__(self, repo=".", *, defer=False):
        self._book = None if defer else Journal(repo)
        self.repo = (self._book.repo if self._book else
                     Path(os.fsdecode(git(repo,"rev-parse","--show-toplevel").rstrip(b"\n"))))

    @property
    def book(self):
        if self._book is None:
            self._book = Journal(self.repo)
        return self._book

    def frame(self, expect=None, *, strict_local=False):
        return snapshot(self.repo, expect=expect, strict_local=strict_local)

    def append(self, rows, *, expect, seal=False):
        require(text(expect) and rows and type(seal) is bool, "INVALID_WRITE")
        require(len({r["op_id"] for r in rows}) == len(rows), "DUPLICATE_OPERATION")
        with self.book.transaction() as db:
            frame = self.frame()
            current = frame["operations"]
            cleaned = cleaned_drafts(frame)
            incoming = {r["op_id"] for r in rows}
            pending = []
            for data in rows:
                row = self.book.operation(**dict(data, baseline=data.get("baseline") or expect))
                key = row["op_id"]
                require(row["head"] == frame["commit"] and row["branch"] == frame["branch"],
                        "SNAPSHOT_CHANGED", observed=frame["version"])
                require(key not in frame["conflicts"], "OP_ID_CONFLICT", op_id=key)
                if key in current:
                    stored = current[key]
                    changed = sorted(k for k in row if k not in ("branch", "head")
                                     and digest(row[k]) != digest(stored[k]))
                    require(not changed, "OP_ID_CONFLICT", op_id=key, changed=changed,
                            existing=digest(stored), incoming=digest(row))
                    continue
                linked = set(row["refs"])
                for attr in ("depends","display","supersedes","historical"):
                    values = row["content"].get(attr)
                    if isinstance(values,list):
                        linked.update(k for k in values if text(k))
                require(not linked & cleaned, "CLEANED_DRAFT", refs=sorted(linked & cleaned))
                for ref in row["refs"]:
                    require(ref in incoming or ref in current, "MISSING_REFERENCE", op_id=key, target=ref)
                pending.append(row)
            require(not pending or expect == frame["version"], "SNAPSHOT_CHANGED",
                    expected=expect, observed=frame["version"], remedy="resume")
            written = sum(insert(db, row) for row in pending)
        result = self.seal() if seal else self.status()
        return dict(result, written=written, operations=sorted(incoming))

    def status(self, frame=None):
        frame = self.frame() if frame is None else frame
        ids = set(frame["local"])
        path = local_path(self.repo,"local","journal.sqlite3")
        pending, retry = [], None
        if path.is_file():
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                db.execute("BEGIN")
                pending = sorted(k for k, in db.execute(
                    "SELECT op_id FROM operations WHERE batch IS NULL") if k in ids)
                reserved = db.execute("SELECT batch FROM exports WHERE state='reserved'").fetchone()
                retry = reserved[0] if reserved else None
        state = "pending_export" if pending or retry else "sealed" if ids else "clean"
        return dict(version=frame["version"], commit=frame["commit"], branch=frame["branch"],
                    local=sorted(ids), state=state, pending=pending, retry=retry,
                    committed=False, gaps=frame["gaps"])

    def seal(self):
        """Resume the original reservation first. Never export a different branch's drafts."""
        batches = []
        try:
            frame = self.frame()
            require(not frame["conflicts"], "OP_ID_CONFLICT")
            reserved = self.book.export_plan()
            if reserved:
                group = {k for part in reserved["parts"] for k in part["ops"]}
                require(group <= set(frame["local"]), "RESERVATION_OUT_OF_SCOPE")
                batches.append(export(self.book)["batch"])
            ids = self.status(frame)["pending"]
            if ids:
                batches.append(export(self.book, ids)["batch"])
        except (OSError, sqlite3.Error, LoreactorError) as exc:
            code = exc.code if isinstance(exc, LoreactorError) else type(exc).__name__
            return dict(self.status(), state="pending_export", batches=batches,
                        error=code, remedy="resolve export error and retry work seal")
        return dict(self.status(), batches=batches)


def save(work, data):
    keys = ("expect", "op", "id", "scope", "target", "body")
    require(fields(data, keys, ("refs", "seal", "change")) and all(text(data[k]) for k in keys)
            and isinstance(data.get("refs", []), list) and all(map(text, data.get("refs", []))),
            "INVALID_DRAFT")
    body = {key: data[key] for key in ("id", "scope", "target", "body")}
    row = event(data["op"], "note", dict(body, status="pending"),
                refs=data.get("refs", []), change=data.get("change"))
    return work.append([row], expect=data["expect"], seal=data.get("seal", False))


def resume(work, data):
    require(fields(data, (), ("id", "scope", "expect", "policy")), "INVALID_REQUEST")
    frame = work.frame(strict_local=True)
    result = work.status(frame)
    if "id" in data or "expect" in data or "policy" in data:
        gate = guarded(frame, data.get("id"), data.get("scope", "*"), policy=data.get("policy"))
        if data.get("expect", frame["version"]) != frame["version"]:
            gate["reasons"].append(dict(code="SNAPSHOT_CHANGED", expected=data["expect"],
                                        observed=frame["version"], remedy="read current context"))
            for action in ("implement", "accept", "publish"):
                gate["allowed"][action] = False
        result.update(allowed=gate["allowed"], reasons=gate["reasons"])
    return result
