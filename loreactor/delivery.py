"""Check one task's claims and read pinned historical handoffs without executing attachments."""
from hashlib import sha256
from pathlib import PurePosixPath
import re

from .analysis import names, require
from .codec import fields, loads, text
from .errors import LoreactorError
from .materials import instant
from .snapshot import Snapshot
from .receipts import check_import
from .specification import parse_spec


def _sha(value):
    return text(value) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _rows(rows, ids, allowed, errors, reasons):
    rows = rows if isinstance(rows, dict) else {}
    errors.extend(f"{k}: unexpected" for k in sorted(rows.keys() - set(ids), key=str))
    states = set()
    for key in ids:
        row = rows.get(key)
        if not isinstance(row, dict) or row.get("status") not in allowed:
            errors.append(f"{key}: missing or invalid status")
            continue
        status = row["status"]
        states.add(status)
        if status != "pending" and not text(row.get("evidence")):
            errors.append(f"{key}: missing evidence")
        if status != allowed[-1]:
            reasons.append(f"{key}: {status}")
    return states


def evaluate(decl, inputs, report, *, authorized=False):
    """Evaluate the report separately from the caller's observations and authorization records."""
    if not isinstance(report, dict):
        return dict(status="BLOCKED", reasons=["report"])
    errors, reasons = [], []
    for field, expected in (("task", decl["task"]), ("spec", decl["version"])):
        if report.get(field) != expected:
            errors.append(field)
    if (not isinstance(inputs, dict) or set(inputs) != set(decl["needs"])
            or not all(map(_sha, inputs.values())) or report.get("inputs") != inputs):
        errors.append("inputs")
    tests = _rows(report.get("tdd"), decl["tests"], ("pending", "red", "green"), errors, reasons)
    checks = _rows(report.get("acceptance"), decl["criteria"], ("pending", "failed", "passed"),
                   errors, reasons)
    verdict = report.get("verdict")
    if verdict not in ("pending", "rejected", "accepted"):
        errors.append("verdict")
    elif verdict != "accepted":
        reasons.append("verdict: " + verdict)
    if report.get("final", "pending_user") != "pending_user":
        errors.append("final")
    if tests != {"pending"} or checks != {"pending"}:
        errors.extend(k for k in ("command", "revision") if not text(report.get(k)))
    if "red" in tests:
        state = "RED"
    elif "pending" in tests:
        state = "PENDING"
    elif "failed" in checks or verdict == "rejected":
        state = "REJECTED"
    elif checks != {"passed"} or verdict != "accepted":
        state = "GREEN"
    else:
        state = "DONE"
        role = report.get("reviewer_type")
        if not text(report.get("reviewer")):
            errors.append("reviewer")
        if role == "delegated_agent":
            if authorized is not True:
                errors.append("delegated_agent: missing authorization")
        elif (role != "human" and (role != "tool" or decl["human"])
              or "mandate" in report or "review" in report):
            errors.append("reviewer_type")
        handoff = report.get("handoff")
        handoff = handoff if isinstance(handoff, dict) else {}
        if not text(handoff.get("result")):
            errors.append("handoff.result")
        if not names(handoff.get("limits")):
            errors.append("handoff.limits")
        outputs = handoff.get("outputs")
        outputs = outputs if isinstance(outputs, dict) else {}
        errors.extend(f"outputs.{k}" for k in decl["outputs"] if not text(outputs.get(k)))
        errors.extend(f"outputs.{k}: unexpected" for k in sorted(outputs.keys()-set(decl["outputs"]), key=str))
    return dict(status="BLOCKED" if errors else state, reasons=errors+reasons)


def _authorized(read, root, paths, decl, report):
    key = decl["task"]
    fingerprint = report.get("mandate")
    require(_sha(fingerprint) and _sha(report.get("review")), "MISSING_REVIEW")
    scoped = root / "mandates" / (fingerprint+".json")
    old = str(scoped) not in paths
    grant = loads(read(root / "reviews/mandate.json" if old else scoped, fingerprint))
    review = loads(read(root / "reviews" / (key+".json"), report["review"]))
    require(decl["human"] and isinstance(grant, dict) and grant.get("author") == "user"
            and text(grant.get("instruction")) and isinstance(grant.get("tasks"), dict)
            and grant["tasks"].get(key) == decl["version"]
            and grant.get("final", "pending_user") == "pending_user", "INVALID_MANDATE")
    if not old or "delegate" in grant or "actions" in grant:
        actor = grant.get("delegate")
        reviewer = report.get("reviewer")
        require(text(actor) and text(reviewer) and (reviewer == actor or reviewer.startswith(actor+" ("))
                and names(grant.get("actions")) and "technical_acceptance" in grant["actions"],
                "MANDATE_SCOPE")
    require(isinstance(review, dict) and review.get("final") == "pending_user"
            and review.get("reviewer_type", "delegated_agent") == "delegated_agent"
            and all(review.get(k) == report.get(k) for k in
                    ("task", "reviewer", "revision", "inputs", "spec", "verdict")), "REVIEW_MISMATCH")
    require(instant(grant.get("starts")) <= instant(review.get("reviewed_at"))
            < instant(grant.get("ends")), "INVALID_INTERVAL")
    findings = review.get("findings")
    require(isinstance(findings, dict) and set(findings) == set(decl["criteria"])
            and all(map(text, findings.values())), "INVALID_FINDINGS")
    return True


def legacy(tree, path, *, report_path=None, inputs=None, expected=None, pins=None):
    """With a pinned report digest, do not fetch its ancestors. Otherwise require independent inputs."""
    paths = {entry.path: entry.oid for entry in tree.files}

    def read(source, fingerprint=None):
        name = str(source)
        require(name in paths, "MISSING_FILE", path=name)
        raw = tree.read(name, paths[name])
        if pins is not None:
            pins[name] = paths[name]
        require(fingerprint is None or sha256(raw).hexdigest() == fingerprint, "DIGEST_MISMATCH", path=name)
        return raw

    try:
        require(text(path) and path.endswith(".md") and (report_path is None or
                (text(report_path) and report_path.endswith(".json"))), "INVALID_PATH")
        require(_sha(expected) if expected is not None else isinstance(inputs, dict), "MISSING_BINDING")
        key = PurePosixPath(path).stem
        root = PurePosixPath(path).parent.parent
        decl = parse_spec(read(path), key)
        raw = read(report_path or root / "reports" / (key+".json"), expected)
        report = loads(raw)
        require(isinstance(report, dict), "INVALID_REPORT")
        delegated = report.get("reviewer_type") == "delegated_agent"
        authorized = delegated and _authorized(read, root, paths, decl, report)
        check = evaluate(decl, report.get("inputs") if inputs is None else inputs, report,
                         authorized=authorized)
        require(check["status"] == "DONE", "INVALID_REPORT", **check)
        result = {k: report["handoff"][k] for k in ("result", "outputs", "limits")}
        return dict(task=key, spec=decl["version"], digest=sha256(raw).hexdigest(),
                    revision=report["revision"], **result)
    except LoreactorError as error:
        raise LoreactorError("INVALID_HANDOFF", source=path, reason=error.as_dict()) from error


def handoff(work, data):
    require(fields(data, ("path",), ("report_path", "inputs", "expected", "expect")), "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    args = {k: v for k, v in data.items() if k != "expect"}
    tree = Snapshot.scan(frame["commit"], work.repo)
    result = legacy(tree, **args)
    key = result["task"]
    root = PurePosixPath(args["path"]).parent.parent
    path = args.get("report_path") or str(root / "reports" / (key+".json"))
    files = {entry.path:entry.oid for entry in tree.files if entry.mode in ("100644","100755")}
    require(path in files, "INVALID_HANDOFF", source=path)
    check_import(frame, files, key, loads(tree.read(path, files[path])))
    return dict(version=frame["version"], **result)
