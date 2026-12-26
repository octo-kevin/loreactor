"""Compare versioned facts, retaining both sides and the limits of any interpretation."""

from collections import defaultdict
from difflib import SequenceMatcher

from .baseline import RULE as BASELINE_RULE
from .codec import digest, fields, text
from .errors import LoreactorError
from .replay import RULE as HISTORY_RULE


RULE = "compare/2"


def locate(rows, difference):
    """Return matching history operation IDs using the versioned source and target."""
    side = difference["history"]
    if not side or not side.get("source"):
        return []
    source = side["source"]
    return [row["op_id"] for row in rows if row["kind"] == "history.document"
            and any(item["source"] == source and item["id"] == difference["target"]
                    for item in row["content"]["revisions"])]


def index(items, side, emit):
    grouped = defaultdict(list)
    for item in items:
        if not (isinstance(item, dict) and text(item.get("kind")) and text(item.get("status"))
                and isinstance(item.get("value"), dict) and isinstance(item.get("source"), dict)):
            raise LoreactorError("INVALID_FACT", side=side)
        if item["kind"] == "attachment" and not all(text(field) for field in
                (item["value"].get("task"), item["value"].get("slot"), item["source"].get("version"))):
            raise LoreactorError("INVALID_FACT", side=side)
        name = item.get("id")
        scope = item.get("scope")
        areas = scope if isinstance(scope, list) else [scope]
        if name is not None and not isinstance(name, str):
            raise LoreactorError("INVALID_FACT", side=side)
        if not text(name) or not areas or not all(text(v) and v not in ("?", "unknown") for v in areas):
            emit("unlocated" if not text(name) else "unknown_scope", name or item["source"].get("path"),
                 "?", item["kind"], **{side: item})
            continue
        for area in sorted(set(areas)):
            grouped[item["kind"], name, area].append(item)
    return grouped


def portion(item, value):
    return {"source": item["source"], "value": value, "status": item["status"]}


def changes(left, right, emit):
    for kind, name, scope in sorted(left.keys() | right.keys()):
        a, b = left[kind, name, scope], right[kind, name, scope]
        def identity(item):
            version = item["source"]["version"] if kind == "attachment" else None
            return digest([item["value"], item["status"], version])

        if any(len({identity(v) for v in group}) > 1 for group in (a, b)):
            emit("conflict", name, scope, kind, history={"alternatives": a} if a else None,
                 baseline={"alternatives": b} if b else None)
            continue
        if not a or not b:
            emit("extra" if a else "missing", name, scope, kind,
                 history=a[0] if a else None, baseline=b[0] if b else None)
            continue
        old, current = a[0], b[0]
        before = {**old["value"], "status": old["status"]}
        after = {**current["value"], "status": current["status"]}
        if kind == "attachment":
            before["version"], after["version"] = old["source"]["version"], current["source"]["version"]
        for field in sorted(before.keys() | after.keys()):
            x, y = before.get(field), after.get(field)
            if x == y:
                continue
            if field == "requirements" and isinstance(x, list) and isinstance(y, list):
                if not all(map(text, x + y)):
                    raise LoreactorError("INVALID_FACT", target=name)
                for ref in sorted(set(x) ^ set(y)):
                    emit("missing_link" if ref in y else "extra_link", name, scope, field,
                         history=portion(old, ref) if ref in x else None,
                         baseline=portion(current, ref) if ref in y else None, affects=[ref])
            elif field == "rules" and isinstance(x, list) and isinstance(y, list):
                if not all(map(text, x + y)):
                    raise LoreactorError("INVALID_FACT", target=name)
                for action, i, j, k, end in SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
                    if action == "equal":
                        continue
                    label = {"delete": "extra_rule", "insert": "missing_rule", "replace": "stale"}[action]
                    if action == "insert" and any("例外" in s or "exception" in s.lower() for s in y[k:end]):
                        label = "missing_exception"
                    emit(label, name, scope, f"rules[{i}:{j}]",
                         history=portion(old, x[i:j]) if i < j else None,
                         baseline=portion(current, y[k:end]) if k < end else None)
            else:
                emit("stale", name, scope, field, history=portion(old, x) if field in before else None,
                     baseline=portion(current, y) if field in after else None)


def ownership(left, right, baseline, emit):
    """Matching inputs can still contain an empty project or a dangling relationship."""
    owners = {name for kind, name, _ in right if kind == "requirement"}
    if not owners:
        coverage = baseline.get("coverage", [])
        required = ("path", "commit", "version")
        if not isinstance(coverage, list) or not all(isinstance(row, dict) and
                all(text(row.get(k)) for k in required) for row in coverage):
            raise LoreactorError("INVALID_INPUT", side="baseline")
        sources = [{key: row[key] for key in required}
                   for row in coverage if row.get("state") != "excluded"]
        emit("evidence_gap", "project", "?", "NO_REQUIREMENTS",
             baseline={"sources": sources}, affects=["*"])
    tasks = {row["value"].get("task") for (kind, _, _), group in right.items()
             if kind == "attachment" for row in group if row["value"].get("slot") == "specs"}
    for topic, group in right.items():
        kind, name, _ = topic
        if kind not in ("scenario", "attachment"):
            continue
        for item in group:
            data = item["value"]
            if kind == "attachment" and data.get("slot") != "specs":
                if data.get("task") not in tasks:
                    emit("unlocated", name, "?", "task", history=next(iter(left.get(topic, [])), None),
                         baseline=item, affects=["*"])
                continue
            links = data.get("requirements", [])
            if not isinstance(links, list) or not all(map(text, links)):
                raise LoreactorError("INVALID_FACT", target=name)
            missing = sorted(set(links) - owners)
            if not links or missing:
                emit("unlocated", name, "?", "requirements", history=next(iter(left.get(topic, [])), None),
                     baseline=item, affects=missing or ["*"])


def compare(history, baseline, *, explanations=(), rules=(HISTORY_RULE, BASELINE_RULE)):
    for data, channel in ((history, "history"), (baseline, "baseline")):
        if not (isinstance(data, dict) and data.get("channel") == channel and text(data.get("commit"))
                and isinstance(data.get("facts"), list) and isinstance(data.get("gaps"), list)):
            raise LoreactorError("INVALID_INPUT", side=channel)
    if history["commit"] != baseline["commit"]:
        raise LoreactorError("BASELINE_MISMATCH", history=history["commit"], baseline=baseline["commit"],
                             required="align both inputs to the same commit")
    if (history.get("rule"), baseline.get("rule")) != rules:
        raise LoreactorError("RULE_MISMATCH", required=list(rules),
                             actual=[history.get("rule"), baseline.get("rule")])
    if history.get("complete") is not True:
        raise LoreactorError("INCOMPLETE_HISTORY")
    target_commit = history["commit"]
    results = {}

    def emit(kind, target, scope, field, *, history=None, baseline=None, affects=None, blocking=True):
        item = {"kind": kind, "target": target, "scope": scope, "field": field,
                "history": history, "baseline": baseline, "affects": affects or [target],
                "blocking": blocking}
        uid = digest([RULE, target_commit, rules, item])
        results[uid] = {"id": uid, **item}

    left = index(history["facts"], "history", emit)
    right = index(baseline["facts"], "baseline", emit)
    changes(left, right, emit)
    ownership(left, right, baseline, emit)
    for side, data in (("history", history), ("baseline", baseline)):
        for gap in data["gaps"]:
            if not (isinstance(gap, dict) and text(gap.get("code"))
                    and type(gap.get("blocking", True)) is bool):
                raise LoreactorError("INVALID_GAP", side=side)
            source = gap.get("source") or {}
            if not isinstance(source, dict):
                raise LoreactorError("INVALID_GAP", side=side)
            emit("evidence_gap", gap.get("target") or source.get("path") or gap["code"],
                 gap.get("scope", "?"), gap["code"], affects=gap.get("affects"),
                 blocking=gap.get("blocking", True), **{side: gap})
    if not isinstance(history.get("issues", []), list):
        raise LoreactorError("INVALID_ISSUE")
    for issue in history.get("issues", []):
        if not (isinstance(issue, dict) and issue.get("state") in ("open", "resolved")
                and all(text(issue.get(k)) for k in ("kind", "target", "scope"))
                and isinstance(issue.get("affects"), list) and all(map(text, issue["affects"]))):
            raise LoreactorError("INVALID_ISSUE")
        if issue["state"] != "resolved":
            emit("conflict" if issue["kind"] == "conflict" else "evidence_gap",
                 issue["target"], issue["scope"], issue["kind"], history=issue, affects=issue["affects"])
    if history.get("requires_review"):
        if not text(history.get("run")):
            raise LoreactorError("INVALID_INPUT", side="history")
        emit("evidence_gap", "processing_rule", "project", "reprocessed",
             history={"run": history["run"], "rule": history["rule"]})

    if not isinstance(explanations, (list, tuple)):
        raise LoreactorError("INVALID_EXPLANATION")
    for note in explanations:
        if not (fields(note, ("id", "judgment", "reason", "impact")) and all(map(text, note.values()))
                and note["judgment"] in ("equivalent", "opposite", "uncertain")):
            raise LoreactorError("INVALID_EXPLANATION")
        item = results.get(note["id"])
        if not item or "explanation" in item:
            raise LoreactorError("STALE_EXPLANATION")
        item["explanation"] = note
    return {"channel": "differences", "commit": target_commit, "rule": RULE,
            "inputs": {"history": digest(history), "baseline": digest(baseline),
                       "run": history.get("run"), "rules": list(rules)},
            "differences": [d for d in results.values() if d["blocking"]],
            "advisories": [d for d in results.values() if not d["blocking"]]}
