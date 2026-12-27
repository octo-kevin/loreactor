"""Append immutable coverage receipts. Verification is a pure read of pinned Git inputs."""
from .analysis import analyze, require
from .codec import digest, fields, loads, text
from .coverage_history import read_history
from .errors import LoreactorError
from .findings import locate, RULE as FINDINGS
from .fragments import inventory
from .packet import pack, unpack
from .review import conflict_data, get, identity, record, resolution, select_review
from .semantic import compare, freeze, isolate

RULE = "intake-coverage/1"
KIND = "coverage.receipt"


def _audit(repo, analysis, audit):
    if audit is None:
        return None
    require(fields(audit, ("blind", "answers")), "INVALID_AUDIT")
    blind = audit["blind"]
    raw = isolate(analysis["commit"], repo, paths=list(blind["positions"]))
    observations = [{k: v for k, v in item.items() if k not in ("quote", "version")}
                    for item in blind["observations"]]
    require(freeze(raw, blind["actor"], observations) == blind, "STALE_REVIEW")
    return compare(blind, analysis, audit["answers"])


def _grants(rows, analysis, checked):
    seen = set()
    require(isinstance(rows, list), "INVALID_GRANT")
    for item in rows:
        require(fields(item, ("point", "owner", "scope", "version", "confirmation"))
                and text(item["point"]) and text(item["owner"]), "INVALID_GRANT")
        p = analysis["knowledge"].get(item["point"])
        proof = item["confirmation"]
        pair = (item["point"], item["owner"])
        require(p and p["role"] == "rule" and pair not in seen and item["scope"] == p["scope"]
                and item["owner"] in p["requirements"] and item["version"] == digest(p)
                and set(analysis["sources"][item["point"]]) <= checked
                and fields(proof, ("type", "by", "source", "quote"))
                and proof["type"] == "human" and all(map(text, proof.values())), "INVALID_GRANT")
        seen.add(pair)


def _inspect(records, repo, base, payload):
    require(payload["rule"] == RULE and payload["review"] == base["review"], "RULE_MISMATCH")
    source = inventory(base["commit"], repo)
    history = read_history(records.values(), payload["history"])
    analysis = analyze(base["commit"], payload["note"], repo, snapshot=source)
    audit = _audit(repo, analysis, payload["audit"])
    _grants(payload["grants"], analysis, set(audit["checked"]) if audit else set())
    owners = {p["id"] for p in base["approved"] if p["kind"] == "requirement"}
    findings = locate(source, history, analysis, audit, relations=payload["relations"], owners=owners)
    business = [conflict_data(d) for d in findings["blocking"] if d["kind"] == "conflict"]
    return findings, analysis, audit, business


def _load(records, key):
    body = unpack(records, key, KIND)
    require(key == identity(KIND, body), "INVALID_COVERAGE_RECEIPT", op=key)
    deps = [body["review"], body["history"], *body["conflicts"]]
    if body["supersedes"]:
        deps.append(body["supersedes"])
    require(set(records[key]["refs"]) == set(deps + records[key]["content"].get("parts", [])),
            "INVALID_COVERAGE_REFS", op=key)
    return body


def _prior(records, old):
    if not old:
        return []
    return _load(records, old)["conflicts"]


def attach(book, *, review, history, note, audit, relations=(), grants=(), supersedes=None):
    rows = book.all()
    records = {r["op_id"]: r for r in rows}
    base = select_review(rows, review)
    body = dict(rule=RULE, review=review, history=history, note=note, audit=audit,
                relations=list(relations), grants=list(grants), supersedes=supersedes)
    findings, analysis, checked, business = _inspect(records, book.repo, base, body)
    conflicts = [record(book, records, "conflict", problem, [history], sources=problem["sources"])
                 for problem in business]
    ids = sorted(set(_prior(records, supersedes)) | {row["op_id"] for row in conflicts})
    body.update(conflicts=ids, findings=digest(findings))
    key = identity(KIND, body)
    refs = [review, history, *ids] + ([supersedes] if supersedes else [])
    if key not in records:
        book.append(conflicts + pack(book, KIND, key, body, refs=refs, baseline=base["commit"]))
    else:
        _load(records, key)
    return dict(id=key, analysis=analysis["analysis_id"], audit=checked["review"] if checked else None,
                conflicts=[dict(op_id=r["op_id"], **r["content"]) for r in conflicts],
                findings=findings)


def active(records):
    roots = {k for k, row in records.items() if row["kind"] == KIND}
    if not roots:
        return None
    prior = {_load(records, key)["supersedes"] for key in roots}
    tips = roots - prior
    require(len(tips) == 1, "COVERAGE_DIVERGED", candidates=sorted(tips))
    return next(iter(tips))


def verify(records, repo, key, base):
    body = _load(records, key)
    findings, analysis, audit, business = _inspect(records, repo, base, body)
    carried = set(_prior(records, body["supersedes"]))
    expected = carried | {identity("conflict", p) for p in business}
    require(body["conflicts"] == sorted(expected) and digest(findings) == body["findings"],
            "COVERAGE_MISMATCH", op=key)
    decisions = [r for r in records.values() if r["kind"] == "decision"]
    checks = [r for r in records.values() if r["kind"] == "recheck"]
    errors, resolved, excluded = [], [], set()
    for uid in body["conflicts"]:
        issue = dict(op_id=uid, **get(records, uid, "conflict")["content"])
        result, reason = resolution(records, issue, decisions, checks)
        if reason:
            errors.append(dict(issue, code="COVERAGE_UNRESOLVED", reason=reason))
        else:
            resolved.append(result)
            for side in ("history", "baseline"):
                point = issue[side]["value"]
                if point not in result["kept"] and point == analysis["knowledge"].get(point["id"]):
                    excluded.add(point["id"])
    for issue in findings["blocking"]:
        if issue["kind"] != "conflict":
            errors.append(dict(issue, code="COVERAGE_BLOCKED", version=base["commit"]))
    grants = [g for g in body["grants"] if g["point"] not in excluded]
    links = []
    accepted = {(g["point"], g["owner"]) for g in grants}
    for name, point in sorted(analysis["knowledge"].items()):
        sources = []
        for ref in analysis["sources"][name]:
            row = analysis["items"][ref]
            source = {k: row[k] for k in ("path", "version", "start", "end")}
            sources.append(dict(source, commit=base["commit"], fragment=ref))
        for owner in sorted(point["requirements"]):
            status = "excluded" if name in excluded else "approved" if (name, owner) in accepted else "pending"
            links.append(dict(owner=owner, point=name, status=status, knowledge=point, sources=sources))
    return dict(id=key, rule=RULE, findings_rule=FINDINGS, history=body["history"],
                review=audit["review"] if audit else None, analysis=analysis["analysis_id"],
                grants=grants, resolved=resolved, links=links, warnings=findings["warnings"]), errors


def command(book, raw):
    data = loads(raw)
    require(fields(data, ("review", "history", "note", "audit"), ("supersedes", "grants", "relations")),
            "INVALID_COVERAGE_INPUT")
    try:
        return attach(book, **data)
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise LoreactorError("INVALID_COVERAGE_INPUT") from exc
