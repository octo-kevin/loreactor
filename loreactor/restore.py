"""Read batch files as data and check closure before opening a write transaction."""

from hashlib import sha256
import re

from .batches import SCHEMA, prefix
from .codec import canonical, fields, loads
from .errors import LoreactorError
from .journal import Journal, identifier, validate
from .snapshot import Entry, git, pin


DIRECTORY = ".loreactor/records"


def files_at(commit, repo="."):
    """Read the committed bytes, never a path supplied by a manifest."""
    raw = git(repo, "ls-tree", "-rz", "--full-tree", commit, "--", DIRECTORY)
    files = {}
    for line in raw.split(b"\0"):
        if line:
            entry = Entry.parse(line)
            if entry.mode != "100644":
                raise LoreactorError("INVALID_RECORD_FILE", file=entry.path)
            files[entry.path] = git(repo, "cat-file", "blob", entry.oid)
    return files


def manifest(path, data):
    def require(ok):
        if not ok:
            raise LoreactorError("INVALID_MANIFEST", file=path)

    try:
        plan = loads(data.decode("utf-8"))
    except (LoreactorError, UnicodeError) as exc:
        raise LoreactorError("INVALID_MANIFEST", file=path) from exc
    require(fields(plan, ("schema", "batch", "manifest", "total", "parts")))
    batch = plan["batch"]
    require(plan["schema"] == SCHEMA and isinstance(batch, str)
            and re.fullmatch("[a-f0-9]{32}", batch))
    require(path == plan["manifest"] == prefix(batch) + ".json")
    require(isinstance(plan["parts"], list) and type(plan["total"]) is int
            and plan["total"] == len(plan["parts"]) > 0)
    seen = set()
    for i, part in enumerate(plan["parts"]):
        require(fields(part, ("file", "index", "ops", "bytes", "sha256")))
        require(type(part["index"]) is int and part["index"] == i
                and part["file"] == f"{prefix(batch)}-{i:04}.jsonl")
        require(type(part["bytes"]) is int and part["bytes"] > 0
                and isinstance(part["sha256"], str) and re.fullmatch("[a-f0-9]{64}", part["sha256"]))
        ids = part["ops"]
        require(isinstance(ids, list) and ids and all(map(identifier, ids))
                and len(set(ids)) == len(ids) and seen.isdisjoint(ids))
        seen.update(ids)
    return plan


def read_part(part, raw):
    path = part["file"]
    if not raw.endswith(b"\n"):
        raise LoreactorError("INVALID_LINE", file=path, line=raw.count(b"\n") + 1)
    rows = []
    for number, line in enumerate(raw[:-1].split(b"\n"), 1):
        try:
            row = loads(line.decode("utf-8"))
            validate(row)
        except (UnicodeError, LoreactorError) as exc:
            raise LoreactorError("INVALID_LINE", file=path, line=number) from exc
        rows.append(row)
    if (len(raw) != part["bytes"] or sha256(raw).hexdigest() != part["sha256"]
            or [row["op_id"] for row in rows] != part["ops"]):
        raise LoreactorError("PART_MISMATCH", file=path, index=part["index"])
    return rows


def check_references(records):
    for key, row in records.items():
        for target in row["refs"]:
            if target not in records:
                raise LoreactorError("MISSING_REFERENCE", op_id=key, target=target)
        if "together" not in row["content"]:
            continue
        group = row["content"]["together"]
        if not (isinstance(group, list) and all(map(identifier, group))
                and len(group) == len(set(group)) and key in group):
            raise LoreactorError("INVALID_GROUP", op_id=key)
        for target in group:
            other = records.get(target)
            members = other["content"].get("together") if other else None
            if (not isinstance(members, list) or not all(map(identifier, members))
                    or set(members) != set(group) or other["change_id"] != row["change_id"]):
                raise LoreactorError("INCOMPLETE_GROUP", op_id=key, target=target)


def inspect(files):
    """Check a mapping of repository-relative path to bytes. No filesystem access."""
    records, remaining = {}, set(files)
    for path in sorted(files):
        if not path.endswith(".json"):
            continue
        plan = manifest(path, files[path])
        remaining.remove(path)
        for part in plan["parts"]:
            file = part["file"]
            if file not in files:
                raise LoreactorError("MISSING_PART", batch=plan["batch"], file=file, index=part["index"])
            remaining.remove(file)
            for row in read_part(part, files[file]):
                key = row["op_id"]
                if key in records and canonical(records[key]) != canonical(row):
                    raise LoreactorError("OP_ID_CONFLICT", op_id=key, file=file)
                records[key] = row
    if remaining:
        raise LoreactorError("MISSING_MANIFEST", file=min(remaining))
    records = dict(sorted(records.items()))
    check_references(records)
    return records


def inspect_ref(ref, repo="."):
    commit = pin(ref, repo)
    return {"commit": commit, "operations": inspect(files_at(commit, repo))}


def restore_files(journal, files):
    return journal.import_records(inspect(files).values())


def restore_ref(ref, repo="."):
    commit = pin(ref, repo)
    files = files_at(commit, repo)
    records = inspect(files)
    if not records:
        raise LoreactorError("NO_RECORDS", commit=commit)
    confirmed = []
    if commit == pin("HEAD", repo):
        confirmed = [manifest(name, body) for name, body in files.items() if name.endswith(".json")]
    count = Journal(repo).import_records(records.values(), committed=confirmed)
    return {"commit": commit, "imported": count, "total": len(records)}
