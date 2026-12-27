"""Compare coverage by position and by overlapping obligations, never by counts."""
from collections import defaultdict
from itertools import combinations

from .analysis import RULE as ANALYSIS, fragment_map, names, require
from .codec import digest, fields, loads, text
from .coverage_history import RULE as HISTORY
from .semantic import RULE as REVIEW, valid

RULE = "findings/1"
UNKNOWN = ("?", "unknown", "")


def _side(row, commit, value=None):
    if not row:
        return None
    src = {k: row[k] for k in ("path", "version", "start", "end")}
    src.update(commit=commit, fragment=row["id"])
    return dict(source=src, value=value if value is not None else sorted(row.get("points", [])),
                status=row.get("disposition", "inventory"))


def _relations(proofs, analysis):
    result = {}
    for p in proofs:
        require(fields(p, ("points", "analysis_id", "relation", "reason", "actor"))
                and p["analysis_id"] == analysis["analysis_id"] and names(p["points"])
                and len(p["points"]) == 2 and set(p["points"]) <= analysis["knowledge"].keys()
                and p["relation"] in ("equivalent", "disjoint", "conflict", "unknown")
                and text(p["reason"]) and text(p["actor"]), "INVALID_RELATION")
        pair = tuple(sorted(p["points"]))
        require(pair not in result, "DUPLICATE_RELATION")
        result[pair] = p
    return result


def locate(snapshot, history, analysis, review, *, relations=(), owners=None):
    commit, rule = snapshot["commit"], snapshot["rule"]
    require(history["commit"] == analysis["commit"] == commit, "BASELINE_MISMATCH")
    require(analysis["inventory_rule"] == rule and analysis["rule"] == ANALYSIS and
            history["rule"].startswith("/".join([HISTORY, rule, ANALYSIS, ""])), "RULE_MISMATCH")
    parts = fragment_map(snapshot)
    problems, explanations = {}, []
    proofs = _relations(relations, analysis)
    checked = set()
    missing = "missing_review"
    if review is not None:
        missing = "stale_review"
        if (valid(analysis, "analysis_id") and valid(review, "review") and review["commit"] == commit
                and review["rule"] == REVIEW and review["analysis_id"] == analysis["analysis_id"]
                and review["actor"] != analysis["actor"]):
            checked.update(review["checked"])
            missing = "insufficient_review"

    def emit(code, target, first, second, *, scope="?", affects=(), critical=True,
             reason=None, remedy="supply evidence and independently recheck", field="coverage"):
        body = dict(kind=code, target=target, scope=scope, field=field, affects=sorted(set(affects)),
                    history=first, baseline=second, blocking=critical, reason=reason or code, remedy=remedy)
        uid = digest([RULE, rule, commit, body])
        problems[uid] = dict(body, id=uid)

    def index(data, left):
        groups, ok = defaultdict(list), {}
        for k, row in data["items"].items():
            groups[row["id"]].append((k, row))
        for key in sorted(parts.keys() | groups.keys()):
            group = groups[key]
            expected = parts.get(key)
            row = group[0][1] if group else None
            if len(group) > 1:
                code = "duplicate_position"
            elif not group:
                code = "missing_position"
            elif not expected or group[0][0] != key or any(
                    row.get(k) != expected[k] for k in ("path", "version", "start", "end", "scope", "content")):
                code = "invalid_source"
            else:
                ok[key] = row
                continue
            sides = (_side(row, commit), _side(expected, commit))
            emit(code, (expected or row)["path"], *(sides if left else sides[::-1]))
        return ok

    left, right = index(history, True), index(analysis, False)
    claims = analysis["knowledge"]
    sources = defaultdict(list)
    for key in sorted(left.keys() & right.keys()):
        before, now = left[key], right[key]
        target = now["path"]
        pair = _side(before, commit), _side(now, commit)
        refs = set(now["points"])
        for point in refs:
            sources[point].append(key)
        affects = {r for k in refs & claims.keys() for r in claims[k]["requirements"]}
        essential = not (key in checked and before["importance"] == now["importance"] == "reference"
                         and all(claims.get(k, {}).get("role") == "reference" for k in refs))
        if set(before["points"]) != refs or before["disposition"] != now["disposition"] or any(
                history["knowledge"].get(p) != claims.get(p) for p in refs):
            emit("analysis_mismatch", target, *pair, affects=affects)
        if key not in checked:
            emit(missing, target, *pair, affects=affects, reason="no valid independent review for position")
        if not now["recorded"] or not before["recorded"]:
            emit("unassigned", target, *pair, affects=affects)
        elif not now["complete"] or not before["complete"]:
            emit("pending", target, *pair, affects=affects, critical=essential)
        if any(k not in claims or key not in analysis["sources"].get(k, ()) for k in refs):
            emit("dangling_point", target, *pair, affects=affects)
        if (refs and not affects) or (owners is not None and affects - set(owners)):
            emit("unknown_owner", target, *pair, affects=affects)
    for gap in history.get("steps", [{}])[-1].get("gaps", []):
        emit("history_gap", gap["commit"], dict(value=gap), None)
    active = defaultdict(list)
    for key, claim in sorted(claims.items()):
        if not sources[key] or sorted(analysis["sources"].get(key, [])) != sorted(sources[key]):
            emit("lost_source", key, None, dict(value=claim), affects=claim["requirements"])
            continue
        if claim["role"] != "rule":
            continue
        active[claim["target"]].append(key)
        if claim["scope"] in UNKNOWN or claim["conditions"] in UNKNOWN:
            emit("unknown_scope", claim["target"], None, _side(right[sources[key][0]], commit, claim),
                 affects=claim["requirements"])

    for target, keys in sorted(active.items()):
        for a, b in combinations(keys, 2):
            first, second = claims[a], claims[b]
            proof = proofs.get((a, b))
            scoped = {v["scope"] for v in (first, second)} - {"project", "*"}
            scope = next(iter(scoped)) if len(scoped) == 1 else "?" if scoped else "project"
            unknown = any(p["scope"] in UNKNOWN or p["conditions"] in UNKNOWN for p in (first, second))
            equivalent = first.get("value", first["claim"]) == second.get("value", second["claim"])
            same_limits = all(first[k] == second[k] for k in ("conditions", "exceptions"))
            opposed = not equivalent and all("value" in v for v in (first, second))
            relation = proof["relation"] if proof else None
            if not unknown and (relation == "disjoint" and (not same_limits or scope == "?")
                                or relation == "equivalent" and not opposed):
                explanations.append(proof)
                continue
            if not unknown and equivalent and same_limits and not relation:
                continue
            conflict = relation == "conflict" or (opposed and same_limits and scope != "?" and not unknown)
            emit("conflict" if conflict else "overlap_unresolved", target,
                 _side(right[sources[a][0]], commit, first), _side(right[sources[b][0]], commit, second),
                 affects=first["requirements"]+second["requirements"], scope=scope, field="claim",
                 reason=proof["reason"] if proof else "overlapping rules need comparison",
                 remedy="locate both rules, resolve disputed scope and recheck")
    differences = [problems[k] for k in sorted(problems)]
    return dict(commit=commit, rule=RULE, differences=differences, explanations=explanations,
                blocking=[p for p in differences if p["blocking"]],
                warnings=[p for p in differences if not p["blocking"]])


def command(raw):
    data = loads(raw)
    require(fields(data, ("snapshot", "history", "analysis", "review"), ("relations", "owners")),
            "INVALID_COVERAGE_INPUT")
    try:
        return locate(**data)
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        from .errors import LoreactorError
        raise LoreactorError("INVALID_COVERAGE_INPUT") from exc
