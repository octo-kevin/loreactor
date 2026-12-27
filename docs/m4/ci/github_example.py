"""Offline GitHub Actions adapter example. Only trusted API callers supply runs and job logs."""
import hashlib
import json
from pathlib import Path
import re
import shlex

from loreactor import ci
from loreactor.analysis import require
from loreactor.ci_guide import suggest
from loreactor.codec import canonical, loads
from loreactor.errors import LoreactorError

PATH = ".github/workflows/loreactor-example.yml"
NAME = "Loreactor isolated check"
CHECKOUT = "actions/checkout@df4cb1c069e1874edd31b4311f1884172cec0e10"
FIELDS = {"push": ("ref", "after"), "pull_request": ("pull_request.base.ref", "pull_request.merge_commit_sha")}
IDENTITY = ("repository", "project", "commit", "name", "rule")
PREFIX = "LOREACTOR_REPORT "


def _plan(data):
    plan = suggest(data)
    require(plan["status"] in ("proposed", "unchanged"), "UNREVIEWED_INPUT")
    event = data["event"]
    require((event["branch"], event["commit"]) == FIELDS.get(event["kind"]), "UNKNOWN_EVENT_BINDING")
    return plan


def _pinned(value):
    return ci.object_id(value) and bool(value.strip("0"))


def _name(data):
    # Bind the visible workflow to the configured checker, not just a reusable job name.
    return NAME + " " + data["runtime"]["tool"]


def select(data, kind, payload):
    """Return None for irrelevant events. Missing evidence cannot select a commit."""
    _plan(data)
    if kind != data["event"]["kind"]:
        return None
    require(isinstance(payload, dict) and isinstance(payload.get("repository"), dict)
            and payload["repository"].get("full_name") == data["repository"], "WRONG_REPOSITORY")
    if kind == "push":
        require(isinstance(payload.get("ref"), str) and payload["ref"], "NO_RECEIVING_REF")
        if payload["ref"] != "refs/heads/" + data["branch"]:
            return None
        require(payload.get("deleted") is False, "DELETED_OR_UNKNOWN")
        commit = payload.get("after")
    else:
        if payload.get("action") != "closed":
            return None
        pr = payload.get("pull_request")
        require(isinstance(pr, dict) and type(pr.get("merged")) is bool
                and isinstance(pr.get("base"), dict) and pr["base"].get("ref"), "NO_MERGE_EVIDENCE")
        if not pr["merged"] or pr["base"]["ref"] != data["branch"]:
            return None
        if "repo" in pr["base"]:
            target = pr["base"]["repo"]
            require(isinstance(target, dict) and target.get("full_name") == data["repository"],
                    "WRONG_RECEIVER")
        commit = pr.get("merge_commit_sha")
    require(_pinned(commit), "NO_RECEIVED_COMMIT")
    return commit


def bundle_digest(root):
    """Hash just the flat subset of approved Python modules used in the isolated fixture."""
    entries = sorted((p.name, hashlib.sha256(p.read_bytes()).hexdigest())
                     for p in (Path(root)/"loreactor").glob("*.py"))
    require(entries, "EMPTY_BUNDLE")
    return hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


# Copy only the exact reviewed bytes to a fresh import path outside the checkout.
_COPY = """from pathlib import Path
import hashlib, json, os, re
origin = Path(".ci/loreactor")
dest = Path(os.environ["RUNNER_TEMP"])/"fixed"/"loreactor"
dest.mkdir(parents=True)
rows = []
if origin.is_symlink() or origin.parent.is_symlink():
    raise SystemExit(2)
for p in sorted(origin.glob("*.py")):
    if p.is_symlink() or not re.fullmatch(r"[a-zA-Z0-9_]+[.]py",p.name):
        raise SystemExit(2)
    b = p.read_bytes()
    rows.append((p.name,hashlib.sha256(b).hexdigest()))
    (dest/p.name).write_bytes(b)
if not rows or hashlib.sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()!=os.environ["BUNDLE"]:
    raise SystemExit(2)
"""


def generate(data, tool_digest):
    """Generate one new, separate workflow. Existing workflows stay untouched."""
    proposal = _plan(data)
    if not proposal["patch"]:
        return None
    require(isinstance(tool_digest, str) and re.fullmatch("[0-9a-f]{64}", tool_digest)
            and tool_digest.strip("0"), "INVALID_BUNDLE")
    task = proposal["patch"][0]["job"]
    kind = data["event"]["kind"]
    branch = data["branch"]
    ref = "refs/heads/" + branch
    trigger = dict(branches=[branch.replace("+", "\\+")])
    condition = "github.repository == '" + data["repository"] + "'"
    if kind == "push":
        condition += " && github.event.deleted == false && github.ref == '" + ref + "'"
    else:
        trigger.update(types=["closed"])
        condition += " && github.event.pull_request.merged == true && github.base_ref == '" + branch + "'"
    expression = "github.event." + data["event"]["commit"]
    received = "$" + "{{ " + expression + " }}"
    checkout = {"uses": CHECKOUT, "with": {"ref": received, "persist-credentials": False, "fetch-depth": 0}}
    command = " ".join('"$RECEIVED"' if x == "{received}" else shlex.quote(x) for x in task["command"])
    script = ("set -eu\n"
              'test "$(git rev-parse HEAD)" = "$RECEIVED"\n'
              "python3 -I -B -S - <<'PY'\n" + _COPY + "PY\n"
              'export PYTHONPATH="$RUNNER_TEMP/fixed"\n'
              'result="$RUNNER_TEMP/report.json"\n'
              "rc=0\n" + command + ' > "$result" || rc=$?\n'
              'printf "LOREACTOR_REPORT "\ncat "$result"\nexit "$rc"\n')
    step = dict(name="Inspect received commit", env=dict(RECEIVED=received, BUNDLE=tool_digest),
                shell="bash", run=script)
    job = {"name": task["name"], "if": condition, "runs-on": task["runtime"]["runner"],
           "timeout-minutes": 5, "steps": [checkout, step]}
    return {"name": _name(data), "on": {kind: trigger}, "permissions": task["permissions"], "jobs": {"inspect": job}}


def yaml(workflow):
    """Serialize the fixed mapping. Quote all strings, including the 'on' key."""
    def emit(obj, n):
        prefix = " " * n
        for key, value in obj.items():
            heading = prefix + json.dumps(key) + ":"
            if isinstance(value, dict):
                yield heading
                yield from emit(value, n+2)
            elif isinstance(value, list) and all(isinstance(r, dict) for r in value):
                yield heading
                for item in value:
                    yield prefix + "  -"
                    yield from emit(item, n+4)
            elif isinstance(value, str) and "\n" in value:
                yield heading + " |"
                yield from (prefix + "  " + line for line in value.splitlines())
            else:
                yield heading + " " + json.dumps(value)
    return "\n".join(emit(workflow, 0)) + "\n"


def extract(log):
    """Require one output line, allowing a runner timestamp but no shell command prefix."""
    records = []
    for line in log.splitlines():
        line = re.sub(r"^[0-9-]+T[0-9:.]+Z +", "", line)
        if line.startswith(PREFIX):
            records.append(loads(line.removeprefix(PREFIX)))
    require(len(records) == 1 and ci.valid(records[0]), "INVALID_ACTIONS_LOG")
    return records[0]


def _positive(n):
    return type(n) is int and n > 0


def _latest(data, binding, runs):
    options = {}
    for r in runs:
        if r["name"] != _name(data) or r["path"] != PATH or r["event"] != data["event"]["kind"]:
            continue
        if r["repository"]["full_name"] != binding["repository"]:
            continue
        if "workflow_id" in binding:
            require(_positive(binding["workflow_id"]) and _positive(r["workflow_id"])
                    and binding["workflow_id"] == r["workflow_id"], "WRONG_WORKFLOW")
        branch, origin = data["branch"], data["repository"]
        if r["event"] == "push":
            if r["head_sha"] != binding["commit"] or r["head_branch"] != branch:
                continue
        else:
            # A PR run's head can be the topic. Require the actual accepted event receipt.
            payload = r["event_payload"]
            if select(data, "pull_request", payload) != binding["commit"]:
                continue
            source = payload["pull_request"]["head"]
            require(_pinned(source["sha"]) and _pinned(r["head_sha"])
                    and len(source["sha"]) == len(binding["commit"])
                    and r["head_sha"] in (binding["commit"], source["sha"]), "ACTION_HEAD_MISMATCH")
            if r["head_sha"] != binding["commit"]:
                branch, origin = source["ref"], source["repo"]["full_name"]
                require(isinstance(branch, str) and branch and isinstance(origin, str) and origin,
                        "UNKNOWN_SOURCE")
        require(r["head_branch"] == branch, "WRONG_RUN_BRANCH")
        if "head_repository" in r:
            require(r["head_repository"]["full_name"] == origin, "WRONG_SOURCE")
        index = r["run_number"], r["run_attempt"]
        require(all(map(_positive, (*index, r["id"]))) and index not in options, "AMBIGUOUS_RUN")
        options[index] = r
    require(options, "MISSING_RUN")
    return options[max(options)]


def observe(data, binding, runs, job, report, at):
    """Translate a complete trusted API read. Refresh the source even on lookup failure."""
    if not isinstance(binding, dict) or any(k not in binding for k in IDENTITY):
        return dict(schema="observations/1", runs=[])
    record = {k: binding[k] for k in IDENTITY}
    record.update(observed_at=at, run="unknown", status="unavailable")
    result = dict(schema="observations/1", runs=[record])
    try:
        plan = _plan(data)
        require(binding["repository"] == data["repository"] and binding["name"] == data["name"]
                and plan["checks"]["checks"][0]["rule"] == binding["rule"]
                and _pinned(binding["commit"]), "UNEXPECTED_CHECK")
        run = _latest(data, binding, runs)
        record.update(run=str(run["id"]) + "/" + str(run["run_attempt"]),
                      location="https://github.com/" + binding["repository"] +
                               "/actions/runs/" + str(run["id"]) + "/attempts/" + str(run["run_attempt"]))
        if run["status"] in ("queued", "waiting", "requested", "pending", "in_progress"):
            record.update(status="pending")
            return result
        require(run["status"] == "completed", "INCOMPLETE_RUN")
        if run["conclusion"] == "cancelled":
            record.update(status="cancelled")
            return result
        require(_positive(job["id"]) and _positive(job["run_id"]) and _positive(job["run_attempt"])
                and job["run_id"] == run["id"] and job["run_attempt"] == run["run_attempt"]
                and job["head_sha"] == run["head_sha"] and job["name"] == data["name"]
                and job.get("head_branch", run["head_branch"]) == run["head_branch"]
                and job.get("workflow_name", run["name"]) == run["name"]
                and job["status"] == "completed" and job["conclusion"] == run["conclusion"], "WRONG_JOB")
        state = {"success": "passed", "failure": "failed"}.get(job["conclusion"])
        if state == "failed" and report is None:
            record.update(status="failed")
        elif (state and ci.valid(report) and all(report[k] == binding[k] for k in IDENTITY)
              and state == report["status"]):
            record.update(status=state, report=report)
    except (KeyError, TypeError, ValueError, AttributeError, LoreactorError):
        pass
    return result


def read_push(data, binding, get, at):
    """Project GET returns JSON or decoded job log text. No permission to modify the repo."""
    from urllib.parse import urlencode
    runs, job, report = None, None, None
    try:
        plan = _plan(data)
        repo, sha = data["repository"], binding["commit"]
        require(re.fullmatch(r"[\w.-]+/[\w.-]+", repo) and binding["repository"] == repo
                and binding["name"] == data["name"] and binding["rule"] == plan["checks"]["checks"][0]["rule"]
                and data["event"]["kind"] == "push" and _pinned(sha), "BAD_REQUEST")
        root = "/repos/" + repo + "/actions"
        query = urlencode(dict(event="push", head_sha=sha, branch=data["branch"], per_page=100))
        page = get(root + "/runs?" + query)
        require(type(page["total_count"]) is int and isinstance(page["workflow_runs"], list)
                and page["total_count"] == len(page["workflow_runs"]) < 100, "INCOMPLETE_RUNS")
        runs = page["workflow_runs"]
        run = _latest(data, binding, runs)
        if run["status"] == "completed" and run["conclusion"] in ("success", "failure"):
            url = root + "/runs/{id}/attempts/{run_attempt}/jobs?per_page=100".format(**run)
            jobs = get(url)
            require(type(jobs["total_count"]) is int and isinstance(jobs["jobs"], list)
                    and jobs["total_count"] == len(jobs["jobs"]) == 1, "AMBIGUOUS_JOB")
            job, = jobs["jobs"]
            require(_positive(job["id"]), "INVALID_JOB")
            report = extract(get(root + "/jobs/" + str(job["id"]) + "/logs"))
    except (OSError, TypeError, KeyError, ValueError, AttributeError, LoreactorError):
        runs = None
    return observe(data, binding, runs, job, report, at)


def read_filtered(data, binding, tool_digest, get, at):
    """For connectors that filter by exact push SHA but omit head/attempt columns.

    Require the reviewed workflow bytes and pinned workflow ID. Use the unique
    current job ID instead of guessing an attempt number. Never mix snapshots.
    """
    result = dict(schema="observations/1", runs=[])
    try:
        repo, sha = binding["repository"], binding["commit"]
        record = {key: binding[key] for key in IDENTITY}
        record.update(run="unknown", observed_at=at, status="unavailable")
        result["runs"].append(record)
        plan = _plan(data)
        require(repo == data["repository"] and _pinned(sha) and data["event"]["kind"] == "push"
                and binding["name"] == data["name"] and _positive(binding["workflow_id"])
                and binding["rule"] == plan["checks"]["checks"][0]["rule"], "BAD_REQUEST")
        requested = generate(data, tool_digest)
        require(requested and get("workflow", repo, PATH, sha) == yaml(requested), "WORKFLOW_CHANGED")
        # A connector can reuse its response objects. Compare frozen bytes, including
        # number types, and never use a mutable first response as evidence.
        run_bytes = canonical(get("runs", repo, sha, "push"))
        runs = loads(run_bytes)
        require(isinstance(runs, list) and len(runs) == 1, "UNBOUND_RUN")
        run, = runs
        require(_positive(run["id"]) and _positive(run["workflow_id"])
                and run["workflow_id"] == binding["workflow_id"] and run["name"] == _name(data)
                and run.get("head_sha", sha) == sha and run.get("event", "push") == "push"
                and run.get("head_branch", data["branch"]) == data["branch"]
                and run.get("path", PATH) == PATH
                and run.get("repository", {"full_name":repo})["full_name"] == repo
                and run.get("head_repository", {"full_name":repo})["full_name"] == repo, "WRONG_RUN")
        key = str(run["id"])
        url = "https://github.com/" + repo + "/actions/runs/" + key
        record.update(run=key, location=url)
        if run["status"] in ("queued", "waiting", "requested", "pending", "in_progress"):
            record.update(status="pending")
            return result
        require(run["status"] == "completed", "INCOMPLETE_RUN")
        if run["conclusion"] == "cancelled":
            record.update(status="cancelled")
            return result
        job_bytes = canonical(get("jobs", repo, run["id"]))
        jobs = loads(job_bytes)
        require(isinstance(jobs, list) and len(jobs) == 1, "UNBOUND_JOB")
        job, = jobs
        require(_positive(job["id"]) and _positive(job["run_id"]) and job["run_id"] == run["id"]
                and _positive(job.get("workflow_id", run["workflow_id"]))
                and job.get("workflow_id", run["workflow_id"]) == run["workflow_id"]
                and job.get("head_sha", sha) == sha and job["name"] == binding["name"]
                and job["status"] == "completed" and job["conclusion"] == run["conclusion"]
                and job.get("workflow_name", run["name"]) == run["name"]
                and job.get("head_branch", data["branch"]) == data["branch"], "WRONG_JOB")
        if "run_attempt" in run or "run_attempt" in job:
            require(_positive(run["run_attempt"]) and _positive(job["run_attempt"])
                    and job["run_attempt"] == run["run_attempt"], "WRONG_ATTEMPT")
        step, = [s for s in job["steps"] if s["name"] == "Inspect received commit"]
        require(step["status"] == "completed" and step["conclusion"] == job["conclusion"], "SKIPPED_CHECK")
        report = extract(get("logs", repo, job["id"]))
        require(job_bytes == canonical(get("jobs", repo, run["id"]))
                and run_bytes == canonical(get("runs", repo, sha, "push")),
                "PLATFORM_CHANGED")
        require(all(report[k] == binding[k] for k in IDENTITY)
                and {"success": "passed", "failure": "failed"}[run["conclusion"]] == report["status"],
                "WRONG_REPORT")
        suffix = "/job/" + str(job["id"])
        record.update(status=report["status"], run=key+suffix, location=url+suffix, report=report)
    except (OSError, TypeError, KeyError, ValueError, AttributeError, RecursionError, LoreactorError):
        pass
    return result
