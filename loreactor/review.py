"""Append conflict, human decision and recheck records. Evaluate them without side effects."""

from collections import defaultdict
from copy import deepcopy
import re
import sqlite3
from pathlib import Path

from .codec import digest, fields, loads, text
from .compare import compare, locate
from .errors import LoreactorError
from .journal import local_path
from .replay import history_state


RULE = "review/2"


def require(ok, code="INVALID_REVIEW", **details):
    if not ok:
        raise LoreactorError(code, **details)


def identity(kind, content):
    return kind + "-" + digest(content)


def record(book, existing, kind, content, refs, *, sources=()):
    uid = identity(kind, content)
    if uid in existing:
        row = existing[uid]
        require(row["kind"] == kind and row["content"] == content, "OP_ID_CONFLICT", op_id=uid)
        return row
    return book.operation(uid, kind, content, refs=list(dict.fromkeys(refs)), sources=sources,
                          baseline=refs[0] if refs else None)


def conflict_data(diff):
    # Reuse a resolution only for the same observed claims, locations, field and scope.
    specific = {k: v for k, v in diff.items() if k not in ("id", "explanation")}
    sides = [specific[side] for side in ("history", "baseline") if specific[side]]
    sources = []
    for side in sides:
        sources.extend(side.get("sources", []))
        if side.get("source"):
            sources.append(side["source"])
        sources.extend(item["source"] for item in side.get("alternatives", []))
    return {**specific, "versions": [digest(side) for side in sides], "sources": sources}


def begin(book, history, baseline, *, explanations=()):
    """Record a comparison and its inputs atomically, without deciding disputed facts."""
    rows = book.all()
    existing = {row["op_id"]: row for row in rows}
    diff = compare(history, baseline, explanations=explanations)
    require(history_state(rows, history["run"]) == history, "HISTORY_MISMATCH")
    steps = {step["commit"]: step["op_id"] for step in history["steps"]}
    conflicts = []
    for item in diff["differences"]:
        data = conflict_data(item)
        refs = locate(rows, item) + [steps[s["commit"]] for s in data["sources"] if s.get("commit") in steps]
        conflicts.append(record(book, existing, "conflict", data, refs, sources=data["sources"]))
    receipt = {"rule": RULE, "commit": diff["commit"], "run": history["run"],
               "inputs": diff["inputs"], "baseline": baseline,
               "explanations": list(explanations), "conflicts": [r["op_id"] for r in conflicts]}
    root = record(book, existing, "review", receipt,
                  [history["steps"][-1]["op_id"], *receipt["conflicts"]])
    book.append([*conflicts, root])
    return root["op_id"]


def get(records, uid, kind):
    require(text(uid) and uid in records, "MISSING_RECORD", op_id=uid)
    row = records[uid]
    require(row["kind"] == kind and identity(kind, row["content"]) == uid,
            "RECORD_MISMATCH", op_id=uid)
    return row


def fact_identity(item):
    version = item["source"]["version"] if item["kind"] == "attachment" else None
    return digest([item["value"], item["status"], version])


def alternatives(problem):
    """Stable order, one copy per variant, using the final citation when both sides agree."""
    by_version = {}
    for side in (problem["history"], problem["baseline"]):
        for item in (side or {}).get("alternatives", []):
            by_version[fact_identity(item)] = item
    return list(by_version.values())


def choices(problem):
    history, baseline = problem["history"], problem["baseline"]
    if history and history.get("claims"):
        return history["claims"]
    variants = alternatives(problem)
    if variants:
        return [item["value"] for item in variants]
    return [side["value"] for side in (history, baseline) if side and "value" in side]


def validate_decision(problem, data):
    require(problem["scope"] not in ("?", "unknown") and data["scope"] == problem["scope"]
            and data["versions"] == problem["versions"], "UNCOVERED_CONFLICT")
    authority = data["confirmation"]
    require(fields(authority, ("type", "by", "source", "quote")) and authority["type"] == "human"
            and all(map(text, authority.values())) and text(data["reason"]), "HUMAN_DECISION_REQUIRED")
    choice = data["choice"]
    if problem["kind"] != "evidence_gap":
        require(data["proof"] is None, "INVALID_EVIDENCE")
    if problem["kind"] == "evidence_gap":
        proof = data["proof"]
        require(choice == "supply" and fields(proof, ("path", "version", "position"))
                and all(map(text, proof.values())), "EVIDENCE_REQUIRED")
    elif problem["kind"] == "conflict":
        require(choice in ("first", "second", "coexist") and len(choices(problem)) >= 2,
                "INVALID_CHOICE")
    else:
        require(choice in ("history", "baseline", "coexist")
                and (choice != "coexist" or len(choices(problem)) == 2), "INVALID_CHOICE")


def decide(book, *, conflict, scope, versions, choice, confirmation, reason, proof=None, supersedes=None):
    records = {row["op_id"]: row for row in book.all()}
    problem = get(records, conflict, "conflict")["content"]
    data = dict(conflict=conflict, scope=scope, versions=versions, choice=choice, reason=reason,
                confirmation=confirmation, proof=proof, supersedes=supersedes)
    validate_decision(problem, data)
    refs = [conflict]
    if supersedes is not None:
        old = get(records, supersedes, "decision")
        require(old["content"]["conflict"] == conflict, "UNCOVERED_CONFLICT")
        refs.append(supersedes)
    row = record(book, records, "decision", data, refs, sources=[proof] if proof else [])
    book.append([row])
    return row["op_id"]


def recheck(book, decision, *, verdict, reviewer, evidence):
    records = {row["op_id"]: row for row in book.all()}
    get(records, decision, "decision")
    require(verdict in ("passed", "failed") and text(reviewer) and text(evidence), "INVALID_RECHECK")
    data = dict(decision=decision, verdict=verdict, reviewer=reviewer, evidence=evidence)
    row = record(book, records, "recheck", data, [decision])
    book.append([row])
    return row["op_id"]


def resolution(records, problem, decisions, checks):
    conflict = problem["op_id"]
    active = set()
    replaced = set()
    for row in decisions:
        uid, data = row["op_id"], row["content"]
        if data.get("conflict") != conflict:
            continue
        get(records, uid, "decision")
        validate_decision(problem, data)
        require(conflict in row["refs"], "MISSING_REFERENCE", target=conflict)
        active.add(uid)
        old = data.get("supersedes")
        if old is not None:
            require(old in row["refs"] and get(records, old, "decision")["content"]["conflict"] == conflict)
            replaced.add(old)
    active -= replaced
    if len(active) != 1:
        return None, "awaiting_decision" if not active else "competing_decisions"
    decision = active.pop()
    approvals = [r for r in checks if r["content"].get("decision") == decision]
    if not approvals:
        return None, "awaiting_recheck"
    for row in approvals:
        get(records, row["op_id"], "recheck")
        item = row["content"]
        require(decision in row["refs"] and text(item.get("evidence")) and text(item.get("reviewer")))
        if item.get("verdict") != "passed":
            return None, "failed_recheck"
    selected = records[decision]["content"]
    choice = selected["choice"]
    if choice == "coexist":
        kept = choices(problem)
    elif choice in ("first", "second"):
        kept = [choices(problem)[int(choice == "second")]]
    elif choice == "supply":
        kept = [selected["proof"]]
    else:
        side = problem[choice]
        kept = [] if side is None else [side["value"]]
    return {"conflict": conflict, "decision": decision, "choice": choice, "kept": kept,
            "recheck": min(row["op_id"] for row in approvals), "scope": problem["scope"],
            "target": problem["target"], "field": problem["field"]}, None


def settled(frame):
    """Release only the exact conflicts and checks witnessed by this intake.

    New journal entries may be present after the commit was checked. Revalidate
    the active decision against them before retiring a restriction.
    """
    records, checked = frame["operations"], frame.get("checked")
    if (not checked or checked.get("channel") != "checked" or not checked.get("resolved")
            or frame.get("intake_binding") != (frame["version"], checked.get("binding"))
            or frame.get("commit") != checked.get("snapshot", {}).get("commit")):
        return set()
    decisions = [r for r in records.values() if r["kind"] == "decision"]
    checks = [r for r in records.values() if r["kind"] == "recheck"]
    closed = set()
    try:
        root = get(records, checked["review"], "review")
        if checked["commit"] != root["content"]["commit"]:
            return set()
        for receipt in checked["resolved"]:
            uid = receipt["conflict"]
            if uid not in root["refs"] or uid not in root["content"]["conflicts"]:
                continue
            data = get(records, uid, "conflict")["content"]
            active, reason = resolution(records, dict(data, op_id=uid), decisions, checks)
            if not reason and active == receipt:
                closed.add(uid)
                closed.update(r["op_id"] for r in checks
                              if r["content"].get("decision") == active["decision"])
    except (LoreactorError, KeyError, TypeError, ValueError):
        return set()
    return closed


def evaluate(rows, review_id):
    """Reconstruct the comparison from immutable inputs, independent of record order."""
    records = {row["op_id"]: row for row in rows}
    root = get(records, review_id, "review")
    receipt = root["content"]
    require(receipt["rule"] == RULE, "RULE_MISMATCH")
    history = history_state(rows, receipt["run"])
    baseline = receipt["baseline"]
    diff = compare(history, baseline, explanations=receipt["explanations"])
    require(receipt["commit"] == diff["commit"] and receipt["inputs"] == diff["inputs"],
            "INPUT_MISMATCH")
    expected = [identity("conflict", conflict_data(d)) for d in diff["differences"]]
    require(receipt["conflicts"] == expected and root["refs"] == [history["steps"][-1]["op_id"], *expected],
            "CONFLICT_SET_MISMATCH")
    decisions = [r for r in rows if r["kind"] == "decision"]
    checks = [r for r in rows if r["kind"] == "recheck"]
    unresolved, resolved, blocked = [], [], set()
    for uid in expected:
        data = get(records, uid, "conflict")["content"]
        problem = {"op_id": uid, **data}
        verdict, reason = resolution(records, problem, decisions, checks)
        if verdict:
            resolved.append(verdict)
        else:
            unresolved.append({**problem, "reason": reason})
            blocked.update([data["target"], *data["affects"]])
    approved = approved_content(history, baseline, resolved, blocked, records)
    return {"review": review_id, "commit": receipt["commit"], "run": receipt["run"],
            "unresolved": unresolved, "resolved": resolved, "approved": approved,
            "advisories": diff["advisories"]}


def mix_fields(old, current, decisions, records, *, use_both):
    # Rule offsets refer to the original history. Apply them from right to left.
    require(old and current and old[0]["kind"] != "attachment", "INCOMPATIBLE_DECISIONS")
    item = deepcopy(old[0])
    replacements = []
    for decision in decisions:
        if decision["choice"] != "baseline" and not (use_both and decision["choice"] == "coexist"):
            continue
        problem = records[decision["conflict"]]["content"]
        field, value = decision["field"], problem["baseline"]
        span = re.fullmatch(r"rules\[(\d+):(\d+)\]", field)
        if span:
            replacements.append((*map(int, span.groups()), value["value"] if value else []))
        elif field == "requirements":
            refs = set(item["value"][field])
            if value:
                refs.add(value["value"])
            else:
                refs.discard(problem["history"]["value"])
            item["value"][field] = sorted(refs)
        elif field == "status":
            item["status"] = value["value"]
        elif value:
            item["value"][field] = value["value"]
        else:
            item["value"].pop(field, None)
    for start, end, values in sorted(replacements, reverse=True):
        item["value"]["rules"][start:end] = values
    item["bases"] = [old[0]["source"], current[0]["source"]]
    return item


def approved_content(history, baseline, resolved, blocked, records):
    """Materialize the actual approved side, including mixed, field-level choices."""
    if "*" in blocked:
        return []
    sides = []
    for state in (history, baseline):
        indexed = defaultdict(list)
        for item in state["facts"]:
            scope = item.get("scope")
            if not text(item.get("id")) or item["id"] in blocked or scope is None:
                continue
            for area in (scope if isinstance(scope, list) else [scope]):
                indexed[item["kind"], item["id"], area].append({**item, "scope": area})
        sides.append(indexed)
    left, right = sides
    approved = []
    by_target = defaultdict(list)
    for decision in resolved:
        problem = records[decision["conflict"]]["content"]
        # A note or evidence receipt has no fields to write into an original document.
        if problem["kind"] == "evidence_gap" or (problem["history"] or {}).get("claims"):
            continue
        by_target[decision["target"], decision["scope"]].append(decision)
    for topic in sorted(left.keys() | right.keys()):
        _, name, scope = topic
        if name in blocked:
            continue
        old, current = left[topic], right[topic]
        decisions = by_target[name, scope]
        selected = {r["choice"] for r in decisions}
        if selected & {"first", "second"}:
            require(len(decisions) == 1, "INCOMPATIBLE_DECISIONS")
            problem = records[decisions[0]["conflict"]]["content"]
            option = alternatives(problem)[int(decisions[0]["choice"] == "second")]
            chosen = [{**option, "scope": scope}]
        elif selected == {"coexist"}:
            chosen = [*current, *old]
        elif selected <= {"baseline"}:
            chosen = current
        elif selected == {"history"}:
            chosen = old
        else:
            chosen = [mix_fields(old, current, decisions, records, use_both=False)]
            if "coexist" in selected:
                chosen.append(mix_fields(old, current, decisions, records, use_both=True))
        seen = set()
        for item in chosen:
            stamp = fact_identity(item)
            if stamp not in seen and not blocked.intersection(item["value"].get("requirements", [])):
                approved.append(item)
                seen.add(stamp)
    return approved


def select_review(rows, uid=None):
    if uid is None:
        candidates = [r["op_id"] for r in rows if r["kind"] == "review"]
        require(len(candidates) == 1, "REVIEW_REQUIRED", candidates=sorted(candidates))
        uid = candidates[0]
    return evaluate(rows, uid)


def read_local(repo="."):
    """Read an existing journal only. Never initialize one from a review command."""
    path = local_path(Path(repo).resolve(), "local", "journal.sqlite3")
    require(path.is_file(), "NO_JOURNAL")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        return [loads(raw) for raw, in db.execute("SELECT raw FROM operations ORDER BY rowid")]
    finally:
        db.close()


def submit(book, action, data):
    if action == "decide":
        require(fields(data, ("conflict", "scope", "versions", "choice", "confirmation", "reason"),
                       ("proof", "supersedes")), "INVALID_DECISION")
        uid = decide(book, **data)
    else:
        require(fields(data, ("decision", "verdict", "reviewer", "evidence")), "INVALID_RECHECK")
        uid = recheck(book, **data)
    return {"op_id": uid}
