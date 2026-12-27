"""Recognize the existing execution.input format from a checked tree.

Only derive a reading role. Never rewrite an operation, retire a requirement or
grant an approval. A failed witness leaves ordinary conflict detection intact.
"""
from collections import defaultdict
from functools import lru_cache
import re

from .analysis import require
from .codec import digest, text
from .errors import LoreactorError
from .snapshot import Snapshot, git

CONSTRAINT = "限本次已审技术计划，产品终验另行记录"


def _reader(repo, entries, tips):
    current = {e.path: e for e in entries}

    @lru_cache(None)
    def tree(commit):
        require(text(commit) and re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", commit),
                "UNPINNED_SOURCE")
        snap = Snapshot.scan(commit, repo)
        require(snap.commit == commit and tips, "UNREACHABLE_SOURCE")
        for tip in tips:
            try:
                git(repo, "merge-base", "--is-ancestor", commit, tip)
                return snap
            except LoreactorError:
                continue
        raise LoreactorError("UNREACHABLE_SOURCE")

    @lru_cache(None)
    def read(commit, path, version):
        entry = current.get(path)
        require(entry and entry.oid == version and entry.mode in ("100644", "100755"),
                "SOURCE_CHANGED")
        return tree(commit).read(path, version).decode().splitlines()

    return lambda src: read(src["commit"], src["path"], src["version"])


def _same_fact(row, fact, read):
    data, header = row["content"], fact["value"]
    rid = fact["id"]
    require(set(data) == {"id","target","scope","status","title","rules","criteria",
                          "constraints","supersedes"} and data["id"] == data["target"] == rid
            and data["status"] == "confirmed" and data["supersedes"] == []
            and data["constraints"] == [CONSTRAINT], "TECHNICAL_BOUNDARY")
    require(data["rules"] == header["rules"] and data["title"] == rid+" "+header["title"],
            "BUSINESS_DIFFERENCE")
    base = fact["source"]
    source = row["sources"][0]
    require(all(source[k] == base[k] for k in ("version","path","start"))
            and source["end"] in (base["end"], base["end"]+1), "SOURCE_RANGE")
    read(base)
    lines = read(source)
    start, end = source["start"], source["end"]
    require(1 <= start <= end <= len(lines) and lines[start-1].endswith(data["title"])
            and not any(x.strip() for x in lines[base["end"]:end]), "SOURCE_RANGE")


def _plan(row, records, plans, reviews, read):
    data, ref = row["content"], row["op_id"]
    origin, = row["refs"]
    entry = records[origin]
    request = entry["content"]
    require(entry["kind"] == "execution.input" and text(request["approved"])
            and request["scope"] == data["scope"] == request["id"]+"-technical", "EXECUTION_INPUT")
    plan, = plans[ref]
    body = plan["content"]
    key = plan["op_id"]
    require(body["op"] == key and digest({k:v for k,v in body.items() if k != "plan_version"})
            == body["plan_version"] and body["batch"] == request["id"]+"-execution",
            "PLAN_VERSION")
    linked = {}
    conditions = []
    for name, task in body["tasks"].items():
        links = [u for u in task["criteria"] if u["id"] == data["id"] or u["revision"] == ref]
        if not links:
            continue
        registered = records[key+"#"+name]
        use = registered["content"]
        require(registered["kind"] == "task" and registered["refs"] == [key]
                and use["task_version"] == task["task_version"] and use["uses"] == task["criteria"]
                and use["boundary"] == dict(allow=task["allow"], keep=task["keep"]),
                "TASK_VERSION")
        votes = [v for v in reviews[key] if name in v["content"]["approve"]+v["content"]["rework"]]
        require(len(votes) == 1, "PLAN_REVIEW")
        vote = votes[0]
        approval = vote["content"]
        require(name in approval["approve"] and name not in approval["rework"]
                and approval["plan_version"] == body["plan_version"]
                and all(text(approval[k]) for k in ("actor","at","reply"))
                and request["approved"] in approval["reply"]
                and key in vote["refs"] and registered["op_id"] in vote["refs"], "PLAN_REVIEW")
        linked[name] = vote["op_id"]
        for link in links:
            require(link["id"] == data["id"] and link["scope"] == data["scope"]
                    and link["revision"] == ref and link["criterion"].startswith(name+" "),
                    "PLAN_COVERAGE")
            conditions.append(link["criterion"])
    require(linked and sorted(conditions) == sorted(data["criteria"])
            and len(conditions) == len(set(conditions)), "PLAN_COVERAGE")
    for source in entry["sources"]:
        require(source["commit"] == request["approved_plan"], "PLAN_ORIGIN")
        read(source)
    specs = row["sources"][1:]
    require(len(specs) == len(linked), "SPEC_COVERAGE")
    seen = set()
    for source in specs:
        require(source in entry["sources"], "SPEC_ORIGIN")
        lines = read(source)
        name = lines[0].split()[1]
        require(name in linked and name not in seen and source["path"].endswith("/"+name+".md"),
                "SPEC_ORIGIN")
        seen.add(name)
        criteria = lines[lines.index("## 验收")+1:]
        for condition in conditions:
            if condition.startswith(name+" ") and condition != name+" scope":
                token = condition[len(name)+1:]
                require(any(line.startswith("- "+token+" ") for line in criteria), "SPEC_CRITERION")
    return dict(input=origin, plan=key, reviews=sorted(set(linked.values())))


def classify(repo, records, checked, *, tips, entries=None):
    """Resolve material once per pinned read, including a staged tree without a checkout."""
    if not checked:
        return {}
    facts = defaultdict(list)
    for item in checked["approved"]:
        if (item["kind"] == "requirement" and item["scope"] == "project"
                and item["status"] in ("recorded","confirmed","approved")):
            facts[item["id"]].append(item)
    plans, reviews = defaultdict(list), defaultdict(list)
    candidates = []
    for row in records.values():
        data = row["content"]
        if row["kind"] == "plan":
            for ref in set(row["refs"]):
                plans[ref].append(row)
        elif row["kind"] == "plan.review" and text(data.get("plan")):
            reviews[data["plan"]].append(row)
        elif (row["kind"] == "revision" and text(data.get("id")) and data["id"] in facts
              and any(records.get(r, {}).get("kind") == "execution.input" for r in row["refs"])):
            candidates.append(row)
    if not candidates:
        return {}
    if entries is None:
        entries = Snapshot.scan(tips[0], repo).files
    read = _reader(repo, entries, tips)
    result = {}
    for row in candidates:
        try:
            fact, = facts[row["content"]["id"]]
            _same_fact(row, fact, read)
            proof = _plan(row, records, plans, reviews, read)
            result[row["op_id"]] = dict(proof, business="fact-"+digest(fact))
        except LoreactorError as exc:
            result[row["op_id"]] = dict(error=exc.code)
        except (KeyError, IndexError, ValueError, TypeError, AttributeError):
            result[row["op_id"]] = dict(error="TECHNICAL_INPUT_INVALID")
    return result
