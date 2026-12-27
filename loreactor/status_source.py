"""Select one fresh platform observation for a pinned CI check."""
import re
from datetime import datetime, timezone

from . import ci
from .codec import fields, text

_IDENTITY = ("repository", "project", "commit", "name", "rule")
_REQUIRED = _IDENTITY + ("run", "observed_at", "status")
_STATES = ("passed", "failed", "pending", "unavailable", "cancelled")


def _result(status, reason=None, run=None, *, verified=False, problems=()):
    return dict(status=status, reason=reason or "CHECK_" + status.upper(),
                run=run, verified=verified, problems=list(problems))


def _problem(item):
    """Expose only bounded identifiers. Unknown scope must stay broad."""
    code = item["code"]
    result = dict(code=code if re.fullmatch(r"[A-Z][A-Z0-9_]{0,95}", code) else "CHECK_FAILED",
                  scope="unknown")
    for key in ("id", "target", "scope"):
        value = item.get(key)
        if text(value) and value.isprintable() and len(value)<=128:
            result[key] = value
    return result


def observations(data, expected, max_age):
    """Match by all five identity fields before considering freshness or status."""
    if (type(max_age) is not int or max_age <= 0 or not isinstance(expected, dict)
            or not all(text(expected.get(k)) for k in _IDENTITY)):
        return _result("invalid", "INVALID_CHECK")
    if data is None:
        return _result("missing")
    if (not fields(data, ("schema", "runs")) or data["schema"] != "observations/1"
            or not isinstance(data["runs"], list)):
        return _result("invalid", "INVALID_SOURCE")

    def matches(record):
        return all(record[k] == expected[k] for k in _IDENTITY)

    record = None
    for item in data["runs"]:
        if not isinstance(item, dict) or not all(text(item.get(k)) for k in _IDENTITY):
            return _result("invalid", "INVALID_IDENTITY")
        if matches(item):
            if record is not None:
                return _result("ambiguous")
            record = item
    if record is None:
        return _result("mismatch" if data["runs"] else "missing")
    if (not fields(record, _REQUIRED, ("report", "location"))
            or ("location" in record and not text(record["location"]))
            or record["status"] not in _STATES):
        return _result("invalid", "INVALID_OBSERVATION")
    run = record["run"]
    if (not text(run) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,255}", run)
            or ".." in run.split("/")):
        return _result("invalid", "INVALID_RUN")
    try:
        observed = datetime.fromisoformat(record["observed_at"])
        age = (datetime.now(timezone.utc) - observed).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return _result("invalid", "INVALID_OBSERVED_AT")
    if age < 0:
        return _result("invalid", "FUTURE_OBSERVATION")
    if age > max_age:
        return _result("stale", run=run)

    status = record["status"]
    if "report" not in record:
        if status == "passed":
            return _result("invalid", "MISSING_REPORT")
        return _result(status, run=run)
    report = record["report"]
    if not ci.valid(report):
        return _result("invalid", "INVALID_REPORT")
    if not matches(report) or report["status"] != status:
        return _result("mismatch", "REPORT_MISMATCH")
    if status == "failed":
        return _result(status, run=run, verified=True, problems=map(_problem, report["problems"]))
    return _result(status, run=run, verified=status == "passed")
