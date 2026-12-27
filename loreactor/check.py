"""Check actual Git objects. No checkout, index refresh, export, Agent or write-tree."""

import hashlib
import os
from pathlib import Path
import sqlite3

from .codec import canonical, digest, loads
from .errors import LoreactorError
from . import coverage_gate
from .journal import local_path
from .restore import DIRECTORY, files_at, inspect
from .review import select_review
from .snapshot import Entry, git, pin


LEGACY = "check/2"
RULE = "check/3"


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


def source_problems(repo, entries, baseline):
    """Compare Git objects and file types. Derivatives can never replace an original."""
    expected = {row["path"]: row for row in baseline["coverage"] if row["state"] != "excluded"}
    actual = {entry.path: entry for entry in entries
              if not entry.path.startswith((".loreactor/", "docs/current/"))}
    problems = []
    for name in sorted(actual.keys() | expected.keys()):
        row, entry = expected.get(name), actual.get(name)
        was_file = row is not None and row["role"] != "pointer"
        is_file = entry is not None and entry.mode in ("100644", "100755")
        if (not row and is_file and name.lower().endswith((".md", ".markdown"))
                and git(repo, "cat-file", "blob", entry.oid).startswith(b"<!-- generated by loreactor")):
            continue
        old = row["version"] if row else None
        new = entry.oid if entry else None
        if old != new:
            problems.append({"code": "SOURCE_CHANGED", "path": name, "reviewed": old, "observed": new})
        elif was_file != is_file:
            problems.append({"code": "SOURCE_TYPE_CHANGED", "path": name, "version": new,
                             "role": row["role"], "mode": entry.mode})
    return problems


def final_relationships(approved):
    """Deciding two conflicts separately may orphan a previously valid relationship."""
    active = [f for f in approved if f["status"] not in ("proposed", "pending")]
    owners = {f["id"] for f in active if f["kind"] == "requirement"}
    specs = {f["value"]["task"] for f in active
             if f["kind"] == "attachment" and f["value"]["slot"] == "specs"}
    problems = [] if owners else [{"code": "NO_ACTIVE_REQUIREMENTS"}]
    for item in active:
        if item["kind"] not in ("attachment", "scenario"):
            continue
        data = item["value"]
        if item["kind"] == "attachment" and data["slot"] != "specs":
            if data["task"] not in specs:
                problems.append({"code": "DANGLING_TASK", "target": item["id"], "source": item["source"]})
            continue
        missing = sorted(set(data["requirements"]) - owners)
        if missing or not data["requirements"]:
            problems.append({"code": "DANGLING_OWNER", "target": item["id"],
                             "source": item["source"], "missing": missing})
    return problems


def unbound(records, review, *, coverage=False):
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
    if coverage:
        required.update(row["kind"] for row in records.values() if row["kind"].startswith("coverage."))
    return sorted(k for k, row in records.items() if k not in connected and row["kind"] in required)


def check(repo=".", *, ref=None, staged=False, batches=None, legacy=False, _changes=None, _fixed=None):
    """Queries may separately inspect source drift on an otherwise valid intake.

    The original check and render commands always require all sources to match.
    """
    rule = LEGACY if legacy else RULE
    if (ref is not None) == bool(staged) or (batches and not staged):
        raise LoreactorError("INVALID_CHECK_INPUT")
    snapshot = {"kind": "index" if staged else "commit", "commit": None, "tree": None}
    problems = []
    try:
        if _fixed is not None:
            # Reuse the intake verifier on an already pinned tree without consulting the index.
            entries,files,snapshot["tree"] = _fixed
        elif staged:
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
        if staged and _fixed is None:
            problems.extend(check_selection(repo, records, files, batches))
        root = coverage_gate.active(records)
        if legacy and root:
            raise LoreactorError("NEW_COVERAGE_PRESENT")
        if root is None and not legacy:
            problems.append({"code": "COVERAGE_REQUIRED", "rule": rule,
                             "remedy": "attach verified analysis and export the receipt"})
        uid = coverage_gate._load(records, root)["review"] if root else None
        result = select_review(list(records.values()), uid)
        if root:
            result["coverage"], issues = coverage_gate.verify(records, repo, root, result)
            problems.extend(issues)
        missing = unbound(records, root or result["review"], coverage=bool(root))
        if _changes is not None:
            # M3 uses the same kind names for scoped proposals and impact checks.
            def incremental(key):
                row = records[key]
                body = row["content"]
                if row["kind"] == "decision" and "conflict" not in body:
                    proposal = body.get("proposal")
                    return (proposal in row["refs"] and records[proposal]["kind"] == "proposal.set"
                            and body.get("proposal_version") == records[proposal]["content"]["proposal_version"])
                return (row["kind"] == "recheck" and "decision" not in body and
                        any(records[k]["kind"] == "assessment" and key in records[k]["content"]["checks"]
                            for k in row["refs"]))
            missing = [key for key in missing if not incremental(key)]
        if missing:
            problems.append({"code": "UNBOUND_RECORD", "op_ids": missing})
        receipt = records[result["review"]]["content"]
        drift = source_problems(repo, entries, receipt["baseline"])
        (problems if _changes is None else _changes).extend(drift)
        if not result["unresolved"]:
            problems.extend(final_relationships(result["approved"]))
        for conflict in result["unresolved"]:
            problems.append({"code": "UNRESOLVED", **{k: conflict[k] for k in
                             ("op_id", "field", "target", "scope", "versions", "sources",
                              "reason", "affects")}})
    except LoreactorError as exc:
        problems.append(exc.as_dict())
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        problems.append({"code": "CHECK_INDETERMINATE", "reason": type(exc).__name__})
    if problems:
        raise LoreactorError("CHECK_FAILED", snapshot=snapshot, rule=rule, problems=problems)
    binding = digest([rule, snapshot["tree"], result])
    channel = "prior" if _changes else "checked"
    return {"channel": channel, "snapshot": snapshot, "rule": rule, "binding": binding, **result}
