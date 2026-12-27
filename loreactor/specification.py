"""One approved task per specification. Store attachments by Git identity without running them."""
import hashlib
import json
from pathlib import PurePosixPath
import re
import posixpath

from .analysis import names, require
from .codec import digest, fields, loads, text
from .errors import LoreactorError
from .planning import plan_status
from .snapshot import Snapshot, git
from .workspace import event

SECTIONS = ["上文", "任务边界", "TDD", "验收", "下文"]
PURPOSES = {"sdd", "test", "red", "green", "review", "mandate", "report", "observation", "result"}


def _single(value):
    return text(value) and "\n" not in value and "\r" not in value


def _link(task, path):
    return (_single(path) and not any(ch in path for ch in "\\():?#")
            and not PurePosixPath(path).is_absolute() and PurePosixPath(path).name == task+".md")


def _test_rows(tests):
    require(isinstance(tests, list) and tests, "SPEC_TDD")
    for i,row in enumerate(tests, 1):
        require(fields(row, ("id","red","green")) and all(_single(v) and "|" not in v for v in row.values())
                and re.fullmatch(r"T\d{2,}", row["id"]), "SPEC_TDD", row=i)
    require(names([r["id"] for r in tests]), "SPEC_TDD", detail="duplicate")


def _acceptance(rows):
    require(isinstance(rows, list) and rows, "SPEC_ACCEPTANCE")
    for i,row in enumerate(rows,1):
        require(fields(row, ("id","condition")) and _single(row["condition"])
                and text(row["id"]) and re.fullmatch(r"A\d{2,}", row["id"]), "SPEC_ACCEPTANCE", row=i)
    require(names([r["id"] for r in rows]), "SPEC_ACCEPTANCE", detail="duplicate")


def _boundary(task):
    lines = ["- 可改 " + item for item in task["allow"]]
    lines.extend("- 保持 " + item for item in task["keep"])
    lines.extend("- {id} [{scope}] `{revision}` {criterion}".format(**c) for c in task["criteria"])
    require(all(map(_single, lines)) and _single(task["goal"]), "INVALID_TASK", task=task["id"])
    return lines


def _previously_bound(frame, plan, task, sha, path):
    """Older handwritten specs kept the common restrictions in the signed-off plan.

    Require the identical reviewed task, attachment and prior preparation. A new
    attachment or the shape of a document alone cannot establish this exception.
    """
    if not frame or not plan or not task.get("review"):
        return False
    label = plan + "#" + task["id"]
    attached, prepared = set(), set()
    for row in frame["operations"].values():
        data = row["content"]
        if row["kind"] not in ("attachment", "task.prepare") or not {label, task["review"]} <= set(row["refs"]):
            continue
        if path is not None and data.get("path") != path:
            continue
        if row["kind"] == "attachment" and data.get("purpose") == "sdd" and data["sha256"] == sha:
            uses = [dict(c, plan=plan, task=task["id"]) for c in task["criteria"]]
            if (data["bindings"].get(label) == task["task_version"]
                    and all(use in data["uses"] for use in uses)):
                attached.add(data["path"])
        if (row["kind"] == "task.prepare" and data["plan"] == plan and data["task"] == task["id"]
                and data["task_version"] == task["task_version"] and data["spec"] == sha):
            prepared.add(data["path"])
    return bool(attached & prepared)


def parse_spec(raw, key, task=None, *, frame=None, plan=None, path=None):
    """Validate structure and, when supplied, the plan's explicit resource contract."""
    require(isinstance(raw, bytes) and text(key), "SPEC_TASK")
    try:
        body = raw.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise LoreactorError("SPEC_ENCODING") from None
    require(body.startswith("# "+key+" ") and len(re.findall(r"^# ",body,re.M)) == 1,
            "SPEC_TASK", task=key)
    parts = re.split(r"^## (.+)$", body, flags=re.M)
    require(parts[1::2] == SECTIONS and all(map(text, parts[2::2])), "SPEC_SECTIONS", task=key)
    blocks = re.findall(r"^```json\n(.*?)\n```$", body, re.M | re.S)
    require(len(blocks) == 1 and blocks[0] in parts[0], "SPEC_TASK", task=key)
    meta = loads(blocks[0])
    require(fields(meta, ("needs","outputs"), ("human",)) and names(meta["needs"])
            and names(meta["outputs"]) and meta["outputs"] and key not in meta["needs"]
            and type(meta.get("human",False)) is bool, "SPEC_TASK", task=key)
    upstream, boundary, table, accepts, handoff = parts[2::2]
    inputs = {}
    for name, link in re.findall(r"\[([^\]\n]+)\]\(([^)\n]+)\)", upstream):
        if name in meta["needs"] or re.fullmatch(r"M\d+(?:\.\d+)?-\d+", name):
            require(_link(name,link) and name not in inputs, "SPEC_INPUT", source=name, link=path)
            inputs[name] = link
    require(set(inputs) == set(meta["needs"]), "SPEC_INPUT", task=key, found=sorted(inputs))
    declared = re.findall(r"^- `([^`]+)` \S", handoff, re.M)
    require(declared == meta["outputs"], "SPEC_OUTPUT", task=key, declared=declared)
    if task is not None:
        require(task["id"] == key and task["human"] == meta.get("human",False), "SPEC_TASK", task=key)
        require(set(task["inputs"]) == set(inputs), "SPEC_INPUT", task=key)
        require(declared == task["outputs"], "SPEC_OUTPUT", task=key)
        for source, wanted in task["inputs"].items():
            marker = "["+source+"]("+inputs[source]+")"
            clause = re.split(r"\[[^\]\n]+\]\(", upstream.split(marker, 1)[1], maxsplit=1)[0]
            for item in wanted:
                require("`"+item+"`" in clause, "SPEC_INPUT", source=source, output=item)
        expected = _boundary(task)
        actual = [line.strip() for line in boundary.splitlines() if line.strip()]
        goal = body.splitlines()[0][len(key)+3:]
        if actual != expected and actual == ["- " + item for item in task["allow"]]:
            if _previously_bound(frame, plan, task, hashlib.sha256(raw).hexdigest(), path):
                expected = actual
        require(actual == expected and goal == task["goal"], "SPEC_BOUNDARY", task=key,
                expected=[task["goal"], *expected], actual=[goal, *actual])
    lines = [l.strip() for l in table.splitlines() if l.strip()]
    require(len(lines) >= 3 and lines[0].startswith("|") and lines[1].startswith("|"), "SPEC_TDD")
    tests = []
    for i,line in enumerate(lines[2:],1):
        parts = line.split("|")
        require(len(parts) == 5 and not parts[0] and not parts[-1], "SPEC_TDD", row=i)
        tests.append(dict(zip(("id","red","green"), [s.strip() for s in parts[1:4]])))
    _test_rows(tests)
    conditions = []
    for line in accepts.strip().splitlines():
        if line.strip():
            found = re.fullmatch(r"- (A\d+) (.+)",line)
            require(found is not None, "SPEC_ACCEPTANCE", line=line)
            conditions.append(dict(id=found[1],condition=found[2]))
    _acceptance(conditions)
    return dict(task=key, version=hashlib.sha256(raw).hexdigest(), needs=meta["needs"],
                outputs=declared, human=meta.get("human",False), links=inputs,
                tests=[x["id"] for x in tests], criteria=[x["id"] for x in conditions],
                boundary=boundary.strip(), red_green=tests, acceptance=conditions, state="pending")


def _approved(frame, op, key):
    plan = plan_status(frame, op)
    require(text(key) and key in plan["tasks"], "UNKNOWN_TASK")
    task = plan["tasks"][key]
    require(task["ready"], "PLAN_NOT_APPROVED", task=key, gaps=task["gaps"])
    return task


def spec(work, data):
    require(fields(data, ("plan","task","red_green","acceptance","outputs","links"), ("expect",)),
            "INVALID_REQUEST")
    key = data["task"]
    task = _approved(work.frame(data.get("expect")), data["plan"], key)
    _test_rows(data["red_green"])
    _acceptance(data["acceptance"])
    links = data["links"]
    require(isinstance(links,dict) and links.keys() == task["inputs"].keys()
            and all(_link(k,v) for k,v in links.items()), "SPEC_INPUT", task=key)
    outputs = data["outputs"]
    require(isinstance(outputs,dict) and set(outputs) == set(task["outputs"])
            and all(map(_single,outputs.values())), "SPEC_OUTPUT", task=key)
    meta = dict(needs=list(task["inputs"]), outputs=task["outputs"], human=task["human"])
    lines = ["# "+key+" "+task["goal"], "", "```json", json.dumps(meta, ensure_ascii=False), "```",
             "", "## 上文", ""]
    for parent, resources in task["inputs"].items():
        lines.append(f"- [{parent}]({links[parent]}) 提供 "+"、".join("`"+r+"`" for r in resources))
    if not links:
        lines.append("起点无前驱，依据已审计划和下列需求版本。")
    lines.extend(["", "## 任务边界", ""])
    lines.extend(_boundary(task))
    lines.extend(["", "## TDD", "", "| 用例 | 输入与红灯判据 | 绿灯断言 |", "| --- | --- | --- |"])
    lines.extend("| {id} | {red} | {green} |".format(**t) for t in data["red_green"])
    lines.extend(["", "## 验收", ""])
    lines.extend("- {id} {condition}".format(**a) for a in data["acceptance"])
    lines.extend(["", "## 下文", ""])
    lines.extend(f"- `{k}` {outputs[k]}" for k in task["outputs"])
    markdown = "\n".join(lines)+"\n"
    return dict(parse_spec(markdown.encode(), key, task), markdown=markdown)


def lint_spec(work, data):
    require(fields(data, ("plan","task","markdown"), ("expect",)) and text(data["markdown"]),
            "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    task = _approved(frame, data["plan"], data["task"])
    return parse_spec(data["markdown"].encode(), data["task"], task, frame=frame, plan=data["plan"])


def artifact_bytes(repo, frame, path, ref):
    require(text(path) and text(ref), "INVALID_ARTIFACT")
    tree = Snapshot.scan(ref, repo)
    git(repo, "merge-base", "--is-ancestor", tree.commit, frame["commit"], error="UNREACHABLE_SOURCE")
    entry = next((e for e in tree.files if e.path == path), None)
    require(entry is not None, "UNAVAILABLE_ARTIFACT", path=path)
    raw = tree.read(path, entry.oid)
    return dict(path=path, version=entry.oid, commit=tree.commit), raw


def attach(work, data):
    keys = ("op","expect","commit","path","purpose")
    require(fields(data, (*keys,"uses"), ("version",)) and all(text(data[k]) for k in keys)
            and data["purpose"] in PURPOSES and isinstance(data["uses"],list) and data["uses"],
            "INVALID_ARTIFACT")
    frame = work.frame(data["expect"])
    source, raw = artifact_bytes(work.repo, frame, data["path"], data["commit"])
    require(data.get("version", source["version"]) == source["version"], "ARTIFACT_CHANGED")
    sha = hashlib.sha256(raw).hexdigest()
    blob = "artifact-"+sha
    rows = []
    if blob not in frame["operations"]:
        rows.append(event(blob,"artifact",dict(sha256=sha, size=len(raw))))
    else:
        stored = frame["operations"][blob]
        require(stored["kind"] == "artifact" and stored["content"] == dict(sha256=sha, size=len(raw)),
                "ARTIFACT_CHANGED")
    refs, bindings, uses = [blob], {}, data["uses"]
    require(len(set(map(digest,uses))) == len(uses), "INVALID_USE")
    for use in uses:
        require(fields(use, ("plan","task","id","scope","revision","criterion"))
                and all(map(text,use.values())), "INVALID_USE")
        key, op = use["task"], use["plan"]
        plan = plan_status(frame, op)
        task = plan["tasks"].get(key)
        require(task and task["status"] == "approved", "PLAN_NOT_APPROVED", task=key)
        condition = {k:v for k,v in use.items() if k not in ("plan","task")}
        require(condition in task["criteria"], "INVALID_USE", task=key)
        if data["purpose"] == "sdd":
            require(task["ready"] and PurePosixPath(source["path"]).name == key+".md",
                    "SPEC_TASK", task=key)
            parsed = parse_spec(raw, key, task, frame=frame, plan=op, path=source["path"])
            tree = Snapshot.scan(source["commit"], work.repo)
            files = {f.path: f.oid for f in tree.files if f.mode in ("100644","100755")}
            for parent, link in parsed["links"].items():
                path = posixpath.normpath(posixpath.join(posixpath.dirname(source["path"]), link))
                require(path in files, "SPEC_INPUT", source=parent, path=path)
                upstream = parse_spec(tree.read(path, files[path]), parent)
                require(set(task["inputs"][parent]) <= set(upstream["outputs"]),
                        "SPEC_INPUT", source=parent, path=path)
        refs.extend([op+"#"+key, task["review"]])
        bindings[op+"#"+key] = task["task_version"]
        if use["revision"] in frame["operations"]:
            refs.append(use["revision"])
    body = dict(artifact=blob, sha256=sha, version_id=source["version"], commit=source["commit"],
                path=source["path"], purpose=data["purpose"], bindings=bindings, uses=uses,
                scope=sorted({u["scope"] for u in uses}),
                depends=sorted({u["revision"] for u in uses}))
    rows.append(event(data["op"], "attachment", body, refs=refs, sources=[source]))
    result = work.append(rows, expect=data["expect"])
    return dict(result, **body)


def artifacts(work, data):
    filters = ("task","plan","id","scope","revision","criterion")
    require(fields(data, (), (*filters, "expect", "purpose", "path"))
            and all(map(text, data.values())), "INVALID_QUERY")
    frame = work.frame(data.get("expect"))
    links = []
    for key,row in sorted(frame["operations"].items()):
        body = row["content"]
        if row["kind"] != "attachment" or any(k in data and body[k] != data[k] for k in ("path","purpose")):
            continue
        uses = [u for u in body["uses"] if all(k not in data or u[k] == data[k] for k in filters)]
        if uses:
            links.append(dict(body, op=key, uses=uses))
    return dict(version=frame["version"], links=links)
