"""Check actual Git objects. No checkout, index refresh, export, Agent or write-tree."""

import hashlib
import os
from pathlib import Path
import sqlite3

from .codec import canonical, digest, loads
from .errors import LoreactorError
from .journal import local_path
from .restore import DIRECTORY, files_at, inspect
from .review import select_review
from .snapshot import Entry, git, pin


RULE = "check/1"


def tree_oid(entries, algorithm):
    """Compute Git's tree ID from stage zero entries without writing cache-tree data."""
    root = {}
    for entry in entries:
        *folders, name = os.fsencode(entry.path).split(b"/")
        parent = root
        for folder in folders:
            parent = parent.setdefault(folder, {})
        parent[name] = entry

    def subtree(items):
        blobs = []
        for name, child in items.items():
            directory = isinstance(child, dict)
            mode = b"40000" if directory else child.mode.encode("ascii")
            oid = subtree(child) if directory else bytes.fromhex(child.oid)
            blobs.append((name + (b"/" if directory else b""), mode + b" " + name + b"\0" + oid))
        body = b"".join(value for _, value in sorted(blobs))
        return hashlib.new(algorithm, b"tree %d\0" % len(body) + body).digest()

    return subtree(root).hex()


def index_entries(repo):
    raw = git(repo, "ls-files", "--stage", "-z", "--full-name", "--", ":/")
    # ls-files includes intent-to-add placeholders. A real commit omits them.
    common = ("diff", "--cached", "--no-ext-diff", "--no-renames", "--name-only", "-z")
    shown = git(repo, *common, "--ita-visible-in-index", "--", ":/")
    hidden = git(repo, *common, "--ita-invisible-in-index", "--", ":/")
    intents = set(shown.split(b"\0")) - set(hidden.split(b"\0"))
    entries = []
    for row in raw.split(b"\0"):
        if row:
            meta, name = row.split(b"\t", 1)
            mode, oid, stage = meta.decode("ascii").split()
            if stage != "0" or mode == "040000" or not oid.strip("0"):
                raise LoreactorError("INDEX_UNRESOLVED", path=os.fsdecode(name))
            if name not in intents:
                entries.append(Entry(os.fsdecode(name), oid, mode))
    return entries


def selected(repo, batches):
    """Read the selected sealed rows in a single read-only database snapshot."""
    path = local_path(Path(repo).resolve(), "local", "journal.sqlite3")
    if not path.is_file():
        if batches:
            raise LoreactorError("SELECTION_UNKNOWN", batches=batches)
        return {}, {}
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("BEGIN")
        plans = {uid: loads(raw) for uid, raw in db.execute(
            "SELECT batch, manifest FROM exports WHERE state='sealed'")}
        wanted = set(plans) if batches is None else set(batches)
        if wanted - plans.keys():
            raise LoreactorError("SELECTION_UNKNOWN", batches=sorted(wanted - plans.keys()))
        rows = {uid: loads(raw) for uid, raw, batch in db.execute(
            "SELECT op_id, raw, batch FROM operations WHERE batch IS NOT NULL") if batch in wanted}
        return rows, {plans[k]["manifest"]: plans[k] for k in wanted}
    finally:
        db.close()


def check_selection(repo, records, files, batches):
    head = pin("HEAD", repo)
    original = files_at(head, repo)
    previous = inspect(original)
    chosen, manifests = selected(repo, batches)
    problems = []
    for path, data in original.items():
        if files.get(path) != data:
            problems.append({"code": "SEALED_FILE_CHANGED", "file": path})
    expected = {**previous, **chosen}
    for code, keys in (
        ("MISSING_OPERATIONS", expected.keys() - records.keys()),
        ("EXTRA_OPERATIONS", records.keys() - expected.keys()),
        ("CHANGED_OPERATIONS", [k for k in expected.keys() & records.keys()
                                if canonical(expected[k]) != canonical(records[k])]),
    ):
        if keys:
            problems.append({"code": code, "op_ids": sorted(keys)})
    for path in sorted(set(files) - original.keys()):
        if path.endswith(".json") and (path not in manifests or loads(files[path]) != manifests[path]):
            problems.append({"code": "UNEXPECTED_BATCH", "file": path})
    for path in sorted(manifests.keys() - files.keys()):
        problems.append({"code": "MISSING_BATCH", "file": path})
    return problems


def source_problems(entries, baseline):
    """Detect movement since the fixed intake. Generated output never becomes source."""
    expected = {row["path"]: row["version"] for row in baseline["coverage"]}
    actual = {entry.path: entry.oid for entry in entries if not entry.path.startswith(".loreactor/")}
    return [{"code": "SOURCE_CHANGED", "path": name, "reviewed": expected.get(name),
             "observed": actual.get(name)}
            for name in sorted(actual.keys() | expected.keys())
            if actual.get(name) != expected.get(name) and not name.startswith("docs/current/")]


def unbound(records, review):
    """Check the review closure, including decisions and rechecks pointing back into it."""
    connected, queue = set(), [review]
    while queue:
        uid = queue.pop()
        if uid not in connected:
            connected.add(uid)
            queue.extend(records[uid]["refs"])
    for kind, field in (("decision", "conflict"), ("recheck", "decision")):
        connected.update(uid for uid, row in records.items() if row["kind"] == kind
                         and row["content"].get(field) in connected)
    required = {"history.step", "history.document", "conflict", "decision", "recheck"}
    return sorted(k for k, row in records.items() if k not in connected and row["kind"] in required)


def check(repo=".", *, ref=None, staged=False, batches=None):
    if (ref is not None) == bool(staged) or (batches and not staged):
        raise LoreactorError("INVALID_CHECK_INPUT")
    snapshot = {"kind": "index" if staged else "commit", "commit": None, "tree": None}
    problems = []
    try:
        if staged:
            entries = index_entries(repo)
            algorithm = git(repo, "rev-parse", "--show-object-format").decode("ascii").strip()
            snapshot["tree"] = tree_oid(entries, algorithm)
            files = {}
            for item in entries:
                if item.path.startswith(DIRECTORY + "/"):
                    if item.mode != "100644":
                        raise LoreactorError("INVALID_RECORD_FILE", file=item.path)
                    files[item.path] = git(repo, "cat-file", "blob", item.oid)
        else:
            commit = pin(ref, repo)
            snapshot["commit"] = commit
            snapshot["tree"] = git(repo, "rev-parse", commit + "^{tree}").decode("ascii").strip()
            raw = git(repo, "ls-tree", "-rz", "--full-tree", commit)
            entries = [Entry.parse(row) for row in raw.split(b"\0") if row]
            files = files_at(commit, repo)
        for item in entries:
            if item.path.startswith(".loreactor/local/"):
                problems.append({"code": "LOCAL_STATE_INCLUDED", "path": item.path})
        records = inspect(files)
        if staged:
            problems.extend(check_selection(repo, records, files, batches))
        result = select_review(list(records.values()))
        missing = unbound(records, result["review"])
        if missing:
            problems.append({"code": "UNBOUND_RECORD", "op_ids": missing})
        receipt = records[result["review"]]["content"]
        problems.extend(source_problems(entries, receipt["baseline"]))
        for conflict in result["unresolved"]:
            problems.append({"code": "UNRESOLVED", **{k: conflict[k] for k in
                             ("op_id", "field", "target", "scope", "versions", "sources",
                              "reason", "affects")}})
    except LoreactorError as exc:
        problems.append(exc.as_dict())
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, IndexError, RecursionError) as exc:
        problems.append({"code": "CHECK_INDETERMINATE", "reason": type(exc).__name__})
    if problems:
        raise LoreactorError("CHECK_FAILED", snapshot=snapshot, rule=RULE, problems=problems)
    binding = digest([RULE, snapshot["tree"], result])
    return {"channel": "checked", "snapshot": snapshot, "rule": RULE, "binding": binding, **result}
