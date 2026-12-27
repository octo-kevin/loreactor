"""Per-worktree SQLite journal. Store business operations independently of Git IDs."""

from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3

from . import local_guard
from .codec import canonical, fields, loads, text
from .errors import LoreactorError
from .snapshot import git, pin


_SCHEMA = """
CREATE TABLE IF NOT EXISTS operations(
    op_id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL, raw BLOB NOT NULL, batch TEXT
);
CREATE INDEX IF NOT EXISTS by_kind ON operations(kind);
CREATE INDEX IF NOT EXISTS by_batch ON operations(batch);
CREATE TABLE IF NOT EXISTS links(
    op_id TEXT NOT NULL REFERENCES operations(op_id), target TEXT NOT NULL,
    PRIMARY KEY(target, op_id)
);
CREATE TABLE IF NOT EXISTS exports(
    batch TEXT PRIMARY KEY NOT NULL, manifest BLOB NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checkpoints(
    input TEXT NOT NULL, rule TEXT NOT NULL, progress INTEGER NOT NULL,
    PRIMARY KEY(input, rule)
);
"""
_REQUIRED = ("op_id", "kind", "content")
_OPTIONAL = ("refs", "sources", "change_id", "baseline")


def identifier(value):
    return text(value) and "\0" not in value and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)


def validate(row):
    if not (fields(row, (*_REQUIRED, *_OPTIONAL, "branch", "head"))
            and all(identifier(row[k]) for k in ("kind", "op_id", "change_id"))
            and all(row[k] is None or text(row[k]) for k in ("branch", "head", "baseline"))
            and isinstance(row["content"], dict)
            and isinstance(row["refs"], list) and all(map(identifier, row["refs"]))
            and len(set(row["refs"])) == len(row["refs"])
            and isinstance(row["sources"], list)
            and all(isinstance(src, dict) and text(src.get("path")) and "version" in src
                    and (src["version"] is None or text(src["version"])) for src in row["sources"])):
        raise LoreactorError("INVALID_OPERATION")
    try:
        return canonical(row)
    except (TypeError, ValueError, RecursionError) as exc:
        raise LoreactorError("INVALID_OPERATION") from exc


def insert(db, row, batch=None):
    raw = validate(row)
    key = row["op_id"]
    old = db.execute("SELECT raw FROM operations WHERE op_id=?", (key,)).fetchone()
    if old:
        if raw != old[0]:
            raise LoreactorError("OP_ID_CONFLICT", op_id=key)
        return False
    db.execute("INSERT INTO operations VALUES(?,?,?,?)", (key, row["kind"], raw, batch))
    db.executemany("INSERT INTO links VALUES(?,?)", ((key, ref) for ref in row["refs"]))
    return True


def local_path(root, *parts):
    path = root
    for part in (".loreactor", *parts):
        if part in ("", ".", "..") or Path(part).name != part:
            raise LoreactorError("UNSAFE_PATH")
        path = path / part
        if path.is_symlink():
            raise LoreactorError("UNSAFE_PATH")
    return path


class Journal:
    def __init__(self, repo="."):
        self.repo = Path(os.fsdecode(git(repo, "rev-parse", "--show-toplevel").rstrip(b"\n")))
        self.path = local_path(self.repo, "local", "journal.sqlite3")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Ignore even in a fresh third-party repository. Never edit its root ignore file.
        ignore = local_path(self.repo, "local", ".gitignore")
        try:
            with ignore.open("x", encoding="utf-8") as stream:
                stream.write("*\n")
        except FileExistsError:
            pass
        local_guard.ignored(self.repo)
        local_guard.require_index(self.repo, self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def transaction(self, *, write=True):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
                if write and db.total_changes:
                    local_guard.track(self.repo, db)
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def operation(self, op_id, kind, content, *, refs=(), sources=(), change_id=None, baseline=None):
        try:
            branch = os.fsdecode(git(self.repo, "symbolic-ref", "--quiet", "--short", "HEAD")).strip()
        except LoreactorError:
            branch = None
        try:
            head = pin("HEAD", self.repo)
        except LoreactorError:
            head = None
        row = dict(op_id=op_id, kind=kind, content=content, change_id=op_id if change_id is None else change_id,
                   refs=list(refs) if isinstance(refs, tuple) else refs,
                   sources=list(sources) if isinstance(sources, tuple) else sources,
                   baseline=baseline, branch=branch, head=head)
        validate(row)
        return row

    def record(self, data):
        if not fields(data, _REQUIRED, _OPTIONAL):
            raise LoreactorError("INVALID_OPERATION")
        row = self.operation(**data)
        self.append([row])
        return row

    def append(self, rows, *, checkpoint=None):
        with self.transaction() as db:
            written = sum(insert(db, row) for row in rows)
            if checkpoint is not None:
                fixed, rule, count = checkpoint
                if not (identifier(fixed) and identifier(rule) and type(count) is int
                        and 0 <= count < 2**63):
                    raise LoreactorError("INVALID_CHECKPOINT")
                db.execute("""INSERT INTO checkpoints VALUES(?, ?, ?)
                              ON CONFLICT(input, rule) DO UPDATE SET progress=excluded.progress
                              WHERE progress < excluded.progress""", checkpoint)
        return written

    def progress(self, fixed, rule):
        with self.transaction(write=False) as db:
            row = db.execute("SELECT progress FROM checkpoints WHERE input=? AND rule=?",
                             (fixed, rule)).fetchone()
            return row[0] if row else 0

    def all(self):
        with self.transaction(write=False) as db:
            return [loads(raw) for raw, in db.execute("SELECT raw FROM operations ORDER BY rowid")]

    def pending(self):
        with self.transaction(write=False) as db:
            rows = db.execute("SELECT raw FROM operations WHERE batch IS NULL ORDER BY rowid")
            return [loads(raw) for raw, in rows]

    def referrers(self, target):
        with self.transaction(write=False) as db:
            rows = db.execute("SELECT op_id FROM links WHERE target=? ORDER BY op_id", (target,))
            return [key for key, in rows]

    def export_plan(self, batch_id=None):
        with self.transaction(write=False) as db:
            if batch_id is None:
                row = db.execute("SELECT manifest FROM exports WHERE state='reserved'").fetchone()
            else:
                row = db.execute("SELECT manifest FROM exports WHERE batch=?", (batch_id,)).fetchone()
            return loads(row[0]) if row else None

    def reserve_export(self, manifest):
        """Claim a single recoverable export before any files appear."""
        batch = manifest["batch"]
        with self.transaction() as db:
            if db.execute("SELECT 1 FROM exports WHERE state='reserved'").fetchone():
                raise LoreactorError("EXPORT_IN_PROGRESS")
            available = {r[0] for r in db.execute("SELECT op_id FROM operations WHERE batch IS NULL")}
            if any(key not in available for part in manifest["parts"] for key in part["ops"]):
                raise LoreactorError("BATCH_MISMATCH", batch=batch)
            db.execute("INSERT INTO exports VALUES(?,?,'reserved')", (batch, canonical(manifest)))

    def seal_export(self, manifest):
        batch = manifest["batch"]
        with self.transaction() as db:
            plan = db.execute("SELECT manifest, state FROM exports WHERE batch=?", (batch,)).fetchone()
            if not plan or plan[0] != canonical(manifest):
                raise LoreactorError("BATCH_MISMATCH", batch=batch)
            if plan[1] == "reserved":
                keys = [(batch, key) for part in manifest["parts"] for key in part["ops"]]
                updated = db.executemany("UPDATE operations SET batch=? WHERE op_id=? AND batch IS NULL",
                                         keys)
                if updated.rowcount != len(keys):
                    raise LoreactorError("BATCH_MISMATCH", batch=batch)
                db.execute("UPDATE exports SET state='sealed' WHERE batch=?", (batch,))

    def uncommitted(self):
        with self.transaction(write=False) as db:
            rows = db.execute("""SELECT raw FROM operations JOIN exports USING(batch)
                                 WHERE state='sealed' ORDER BY operations.rowid""")
            return [loads(raw) for raw, in rows]

    def import_records(self, rows, *, committed=()):
        """Apply one previously inspected set. Never remove local-only operations."""
        with self.transaction() as db:
            count = sum(insert(db, row, batch="imported") for row in rows)
            db.executemany("""UPDATE exports SET state='committed'
                              WHERE state='sealed' AND batch=? AND manifest=?""",
                           ((plan["batch"], canonical(plan)) for plan in committed))
        return count
