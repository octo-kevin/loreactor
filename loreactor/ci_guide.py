"""Suggest a reviewable CI addition from a trusted, normalized project description.

The project supplies the meaning of event fields and identifies existing checks.
This module neither interprets platform syntax nor runs the suggested command.
"""
import re
import sys

from . import ci
from .codec import digest, loads, text
from .cross import SCHEMA as CROSS_SCHEMA
from .errors import LoreactorError
from .status_source import _IDENTITY


def _public(value):
    """Public labels and relative locations only, never URLs or expressions."""
    return (text(value) and re.fullmatch(r"[\w.][\w. /-]{0,255}", value)
            and all(p == p.strip() and p not in ("", ".", "..", ".git") for p in value.split("/")))


def _branch(value):
    return (text(value) and re.fullmatch(r"[\w][\w./+-]*", value)
            and value != "HEAD" and not value.startswith("refs/") and ".." not in value
            and all(p and not p.startswith(".") and not p.endswith((".", ".lock"))
                    for p in value.split("/")))


def _parent(ref, branch):
    if not _branch(branch) or not text(ref):
        return False
    if ref == "refs/heads/" + branch:
        return True
    if not ref.startswith("refs/remotes/"):
        return False
    remote, _, target = ref.removeprefix("refs/remotes/").partition("/")
    return _branch(remote) and target == branch


def _selector(value):
    return (text(value) and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", value)
            and not ci.object_id(value.lower())
            and not {"head", "source", "before"}.intersection(value.lower().split(".")))


def _pinned(value):
    return ci.object_id(value) and bool(value.strip("0"))


def _validate(data):
    missing = set()

    def check(key, valid):
        if not valid:
            missing.add(key)

    def group(key, *allowed):
        value = data.get(key)
        if not isinstance(value, dict):
            return {}
        check(key, value.keys() <= set(allowed))
        return value

    check("schema", data.get("schema") == "ci-input/1" and data.keys() <= {
        "schema", "repository", "name", "branch", "parent", "event", "runtime",
        "history", "workflow", "permissions", "reader", "watch", "base"})
    for key in ("repository", "name"):
        check(key, _public(data.get(key)))
    branch = data.get("branch")
    check("branch", _branch(branch))
    check("parent", _parent(data.get("parent"), branch))
    base = data.get("base")
    if "base" in data and not _pinned(base):
        missing.add("base")
        base = None  # Still validate the watch list independently.
    watch = data.get("watch")
    check("watch", isinstance(watch, list) and all(map(_public, watch)))
    try:
        policy = ci.policy(base=base, watch=watch)
    except LoreactorError:
        missing.add("watch")
        policy = None

    event = group("event", "kind", "branch", "commit", "meaning")
    kind = event.get("kind")
    check("event.kind", text(kind) and re.fullmatch(r"[\w][\w.-]*", kind))
    check("event.branch", _selector(event.get("branch")))
    check("event.commit", _selector(event.get("commit")) and event["commit"] != event.get("branch"))
    check("event.meaning", event.get("meaning") == "received")

    runtime = group("runtime", "runner", "python", "git", "tool")
    version = runtime.get("python")
    check("runtime.runner", _public(runtime.get("runner")))
    check("runtime.python", text(version) and re.fullmatch(r"3\.(?:1[1-9]|[2-9][0-9])(?:\.[0-9]+)?", version))
    check("runtime.git", runtime.get("git") is True)
    check("runtime.tool", _pinned(runtime.get("tool")))
    history = group("history", "full", "originals")
    for key in ("full", "originals"):
        check("history." + key, history.get(key) is True)

    workflow = group("workflow", "site", "branches", "jobs")
    check("workflow.site", _public(workflow.get("site")))
    branches = workflow.get("branches")
    check("workflow.branches", isinstance(branches, list) and all(map(_branch, branches))
          and len(branches) == len(set(branches)) and (not branches or branch in branches))
    jobs = workflow.get("jobs")
    check("workflow.jobs", isinstance(jobs, dict)
          and all(text(k) and isinstance(v, dict) for k, v in jobs.items()))

    permissions = group("permissions", "contents", "status")
    for key in ("contents", "status"):
        check("permissions." + key, permissions.get(key) == "read")
    reader = group("reader", "source", "report", "max_age")
    for key in ("source", "report"):
        check("reader." + key, _public(reader.get(key)))
    age = reader.get("max_age")
    check("reader.max_age", type(age) is int and age > 0)
    return sorted(missing), policy


def suggest(data):
    missing, policy = _validate(data if isinstance(data, dict) else {})
    if missing:
        return dict(status="incomplete", missing=missing, patch=[], remove=[])

    repository, name = data["repository"], data["name"]
    workflow, reader = data["workflow"], data["reader"]
    job = dict(schema=ci.SCHEMA, repository=repository, name=name,
               when=dict(data["event"], target=data["branch"]), runtime=dict(data["runtime"]),
               history=dict(data["history"]), permissions=dict(contents="read"),
               command=ci._replay(repository, name, "{received}", policy), report=reader["report"])
    existing = [v for k, v in workflow["jobs"].items()
                if k == name or v.get("name") == name or v.get("command") == job["command"]]
    expected = digest(job)
    if existing and (len(existing) != 1 or digest(existing[0]) != expected):
        return dict(status="conflict", patch=[], remove=[])

    check = dict(name=name, rule=digest(policy), max_age=reader["max_age"])
    return dict(status="unchanged" if existing else "proposed", site=workflow["site"],
                patch=[] if existing else [dict(add=name, job=job)],
                remove=[] if existing else [dict(remove=name, expect=expected)],
                reader=dict(reader, schema="observations/1", identity=list(_IDENTITY),
                            permissions=dict(status="read")),
                checks=dict(schema=CROSS_SCHEMA, repository=repository, parent=data["parent"],
                            checks=[check]))


def install(commands):
    guide = commands.add_parser("ci-guide", help="propose a read-only CI check from a project description")
    guide.set_defaults(run=lambda args: suggest(loads(sys.stdin.buffer.read())))
