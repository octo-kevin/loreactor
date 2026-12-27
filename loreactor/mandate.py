"""Append version-bound delegations and technical opinions. Human decisions stay separate."""
from hashlib import sha256
import re

from .analysis import names, require
from .codec import fields, text
from .errors import LoreactorError
from .materials import instant
from .planning import plan_status
from .snapshot import Snapshot
from .workspace import event, get


DELEGABLE = {"implement", "test", "technical_review"}
RESERVED = {"merge", "business_decision", "requirement_change", "final_acceptance"}
_GRANT = ("op", "expect", "plan", "plan_version", "batch", "grantor", "delegate",
          "quote", "mode", "at", "start", "end")
_REQUEST = ("expect", "plan", "plan_version", "batch", "mandate", "task",
            "task_version", "spec", "action", "actor", "role", "at")
_REVIEW = (*_REQUEST, "op", "revision", "verdict")
_REVOKE = ("op", "expect", "mandate", "actor", "quote", "at")


def _strings(data, keys, extra=()):
    return fields(data, (*keys, *extra)) and all(text(data[k]) for k in keys)


def _scope(data, page, *, stored=False):
    require(text(data.get("quote")), "MISSING_GRANT_TEXT")
    extra = ("tasks", "actions", "exclude") + (("status", "missing") if stored else ())
    require(_strings(data, _GRANT, extra) and data["mode"] in ("grant", "intent")
            and data["grantor"] != data["delegate"], "INVALID_MANDATE")
    end = instant(data["end"])
    require(instant(data["start"]) < end and instant(data["at"]) < end, "INVALID_INTERVAL")
    actions, tasks = data["actions"], data["tasks"]
    require(names(actions) and actions and set(actions) <= DELEGABLE, "NON_DELEGABLE",
            allowed=sorted(DELEGABLE), reserved=sorted(RESERVED))
    require(all(data[k] == page[k] for k in ("plan_version", "batch"))
            and page["op"] == data["plan"] and isinstance(tasks, dict) and tasks
            and tasks.keys() <= page["tasks"].keys() and names(data["exclude"])
            and set(data["exclude"]) <= page["tasks"].keys(), "MANDATE_SCOPE")
    for key, bound in tasks.items():
        require(fields(bound, ("task_version", "path", "spec"))
                and bound["task_version"] == page["tasks"][key]["task_version"]
                and text(bound["path"]) and (bound["spec"] is None or
                (text(bound["spec"]) and re.fullmatch("[a-f0-9]{64}", bound["spec"]))),
                "MANDATE_SCOPE", task=key)


def _source(tree, key, bound):
    """Resolve only a regular blob in the pinned commit, never a worktree path."""
    path = bound["path"]
    entry = next((e for e in tree.files if e.path == path), None)
    if not entry or entry.mode not in ("100644", "100755") or not bound["spec"]:
        return None
    raw = tree.read(path, entry.oid)
    if not raw.strip():
        return None
    actual = sha256(raw).hexdigest()
    require(actual == bound["spec"], "SPEC_MISMATCH", task=key, observed=actual)
    return dict(task=key, path=path, commit=tree.commit, version=entry.oid, spec=actual)


def _recorded_blob(row, key, bound):
    proof = [s for s in row["sources"] if s.get("task") == key]
    require(len(proof) == 1 and proof[0].get("path") == bound["path"]
            and proof[0].get("spec") == bound["spec"] and text(row["head"])
            and proof[0].get("commit") == row["head"] and text(proof[0].get("version")),
            "MISSING_SPEC", task=key)
    return proof[0]["version"]


def grant(work, data):
    require(text(data.get("quote")), "MISSING_GRANT_TEXT")
    require(text(data.get("expect")) and text(data.get("plan")), "INVALID_MANDATE")
    frame = work.frame(data["expect"])
    page = plan_status(frame, data["plan"])
    _scope(data, page)
    tree = Snapshot.scan(frame["commit"], work.repo)
    sources, missing, refs = [], [], [data["plan"]]
    for key in sorted(data["tasks"].keys() - set(data["exclude"])):
        task = page["tasks"][key]
        refs.append(page["op"] + "#" + key)
        proof = _source(tree, key, data["tasks"][key])
        if not proof or not task["ready"]:
            missing.append(dict(task=key, code="MISSING_SPEC" if not proof else "PLAN_NOT_READY"))
        else:
            sources.append(proof)
            refs.append(task["review"])
    status = "granted" if data["mode"] == "grant" and sources and not missing else "intent"
    body = dict(data, status=status, missing=missing)
    row = event(data["op"], "mandate", body, refs=refs, sources=sources, change=data["batch"])
    result = work.append([row], expect=data["expect"])
    return dict(result, status=status, missing=missing)


def _revocations(frame, op):
    def linked(row):
        return row["kind"] == "mandate.revoke" and (
            row["content"].get("mandate") == op or op in row["refs"])

    require(not any(linked(row) for pair in frame.get("conflicts", {}).values() for row in pair),
            "OP_ID_CONFLICT", mandate=op)
    return [row["content"] for _, row in sorted(frame["operations"].items()) if linked(row)]


def revoke(work, data):
    require(_strings(data, _REVOKE), "INVALID_REVOCATION")
    frame = work.frame(data["expect"])
    original = get(frame, data["mandate"], "mandate")["content"]
    require(data["actor"] == original.get("grantor")
            and instant(data["at"]) >= instant(original.get("at")),
            "INVALID_REVOCATION")
    row = event(data["op"], "mandate.revoke", data, refs=[data["mandate"]], change=original["batch"])
    return work.append([row], expect=data["expect"])


def _applicable(data, original, stops, page, *, historical):
    _scope(original, page, stored=True)
    require(original["status"] == "granted" and original["mode"] == "grant"
            and original["missing"] == [], "INTENT_ONLY", missing=original["missing"])
    require(data["actor"] == original["delegate"] and data["role"] == "delegated_agent",
            "INVALID_DELEGATE")
    require(data["action"] in DELEGABLE, "NON_DELEGABLE", reserved=sorted(RESERVED))
    key = data["task"]
    require(data["mandate"] == original["op"] and data["action"] in original["actions"]
            and all(data[k] == original[k] for k in ("plan", "plan_version", "batch"))
            and key in original["tasks"] and key not in original["exclude"]
            and data["task_version"] == original["tasks"][key]["task_version"], "MANDATE_SCOPE")
    bound = original["tasks"][key]
    require(data["spec"] == bound["spec"], "SPEC_MISMATCH", task=key)
    when = instant(data["at"])
    require(max(instant(original["at"]), instant(original["start"])) <= when < instant(original["end"]),
            "OUTSIDE_MANDATE")
    for stop in stops:
        require(_strings(stop, _REVOKE) and stop["actor"] == original["grantor"]
                and stop["mandate"] == original["op"],
                "INVALID_REVOCATION")
        # An existing withdrawal always stops new writes, including backdated ones.
        require(historical and when < instant(stop["at"]), "MANDATE_REVOKED", op=stop["op"])
    return bound


def _opinions(data, task):
    require(data["action"] == "technical_review" and data["verdict"] in ("accepted", "rework"),
            "INVALID_REVIEW")
    inputs, opinions = data["inputs"], data["opinions"]
    require(isinstance(inputs, dict) and inputs.keys() == task["inputs"].keys()
            and all(map(text, inputs.values())), "INVALID_REVIEW_INPUTS")
    require(isinstance(opinions, dict) and opinions and all(map(text, opinions))
            and all(map(text, opinions.values())), "INVALID_OPINIONS")


def _current(work, data):
    frame = work.frame(data["expect"])
    grant_row = get(frame, data["mandate"], "mandate")
    original = grant_row["content"]
    page = plan_status(frame, original.get("plan"))
    stops = _revocations(frame, data["mandate"])
    bound = _applicable(data, original, stops, page, historical=False)
    task = page["tasks"][data["task"]]
    require(task["ready"], "PLAN_NOT_READY", task=data["task"])
    source = _source(Snapshot.scan(frame["commit"], work.repo), data["task"], bound)
    require(source and source["version"] == _recorded_blob(grant_row, data["task"], bound),
            "SPEC_MISMATCH", task=data["task"])
    return task, source


def check_mandate(work, data):
    require(_strings(data, _REQUEST), "INVALID_REQUEST")
    _, source = _current(work, data)
    return dict(valid=True, version=data["expect"], source=source)


def record_review(work, data):
    require(_strings(data, _REVIEW, ("inputs", "opinions")), "INVALID_REVIEW")
    task, source = _current(work, data)
    _opinions(data, task)
    refs = [data["mandate"], data["plan"], data["plan"] + "#" + data["task"], task["review"]]
    row = event(data["op"], "mandate.review", data, refs=refs, sources=[source], change=data["batch"])
    return work.append([row], expect=data["expect"])


def review_status(frame, op, *, expected=None):
    """Validate the recorded scope and evidence as of the review, independent of today's plan."""
    result = dict(valid=False, reasons=[], review=None, mandate=None, revocations=[])
    try:
        review = get(frame, op, "mandate.review")
        data = result["review"] = review["content"]
        require(_strings(data, _REVIEW, ("inputs", "opinions")) and data["op"] == op,
                "INVALID_REVIEW")
        grant_row = get(frame, data["mandate"], "mandate")
        original = result["mandate"] = grant_row["content"]
        stops = result["revocations"] = _revocations(frame, data["mandate"])
        page = get(frame, data["plan"], "plan")["content"]
        bound = _applicable(data, original, stops, page, historical=True)
        _opinions(data, page["tasks"][data["task"]])
        require(_recorded_blob(grant_row, data["task"], bound)
                == _recorded_blob(review, data["task"], bound), "SPEC_MISMATCH")
        if expected is not None:
            require(isinstance(expected, dict) and expected.items() <= data.items(), "REVIEW_MISMATCH")
        result["valid"] = True
    except LoreactorError as error:
        result["reasons"].append(error.as_dict())
    except (KeyError, TypeError, AttributeError):
        result["reasons"].append(dict(code="INCOMPLETE_HISTORY"))
    return result


def mandate_query(work, data):
    require(fields(data, ("op",), ("expect",)), "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    op = data["op"]
    row = get(frame, op)
    if row["kind"] == "mandate":
        return dict(mandate=row["content"], revocations=_revocations(frame, op), sources=row["sources"])
    require(row["kind"] == "mandate.review", "WRONG_KIND")
    return review_status(frame, op)
