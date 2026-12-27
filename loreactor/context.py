"""Build a versioned brief; the character budget never discards conditions."""
from collections import deque
import json

from .activity import activity
from .analysis import require
from .codec import text
from .effective import effective, overlaps
from .eligibility import eligibility
from .impact import ENDED, HISTORIC, impact, reverse
from .recheck import unregistered
from .trace import catalog

PURPOSES = {"plan": "目标与风险", "analyze": "原意与依据",
            "develop": "实施边界", "review": "验收证据"}
FIELDS = ("id", "ref", "area", "title", "target", "rules", "constraints", "exceptions",
          "forbidden", "criteria", "missing", "sources", "claims", "evidence", "shared", "status")


def _related(frame, state, nodes):
    users = reverse(nodes)
    roots = {}
    for item in state["effective"]:
        roots.setdefault(item["area"], set()).add(item["ref"])
    found, pages = {}, []
    for area, current in sorted(roots.items()):
        # Walk each area independently. An older ref can still be current elsewhere.
        pending = deque(sorted(current))
        visited = set()
        while pending:
            key = pending.popleft()
            if key in visited or key not in nodes:
                continue
            visited.add(key)
            for parent, relation in nodes[key]["links"].items():
                if relation in ("supersedes", "compared_history", "replay"):
                    pending.append(parent)
                if key in current and relation in ("refs", "depends") and parent in nodes:
                    found[parent] = dict(ref=parent, kind=nodes[parent]["kind"], via=key,
                                         scope=nodes[parent]["content"].get("scope"))
            relevant = []
            for ref, relation in users[key]:
                op = nodes[ref]
                data = op["content"]
                if (ref in current or relation in HISTORIC or data.get("status") in ENDED
                        or data.get("history") or relation == "display"):
                    continue
                if data.get("scope") and not overlaps(data["scope"], area):
                    continue
                if (area == "project" and text(data.get("scope")) and data["scope"] in roots
                        and data["scope"] != area):
                    continue
                relevant.append(ref)
                if key in current:
                    found[ref] = dict(ref=ref, kind=op["kind"], via=key, scope=data.get("scope"))
            if key not in current and relevant:
                pages.append(unregistered(frame, impact(frame, key, scope=area), current))
    return [found[k] for k in sorted(found)], pages


def _show(value):
    if isinstance(value, list):
        return "、".join(map(_show, value))
    return value if text(value) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def _reading(data, budget):
    mode = data["purpose"]
    lines = [f"{data['id']} · {PURPOSES[mode]} · {data['scope']} · {data['version']}"]
    for fact in data["facts"]:
        lines.append(f"[{fact['area']}] {fact.get('title') or fact['id']} ({fact['ref']})")
        for field, label in (("rules", "规则"), ("constraints", "约束"), ("exceptions", "例外"),
                             ("forbidden", "禁止"), ("missing", "缺证"), ("claims", "声明")):
            if fact.get(field):
                lines.append(label + " " + _show(fact[field]))
        if mode == "analyze":
            for src in fact["sources"]:
                lines.append(f"原件 {src['path']}@{src.get('version')} {src.get('start')}-{src.get('end')}")
        if mode == "review":
            lines.append("条件与同版凭证 " + _show(fact.get("evidence", {})))
    for item in data["active"]:
        if item["boundary"] or mode in ("plan", "develop"):
            lines.append(f"{item['kind']} {item['op']} [{item['scope']}] {_show(item['boundary'] or [])}")
    for issue in data["reasons"]:
        lines.append("限制 " + issue["code"] + " " + _show(issue["actions"]) + " " + issue["remedy"])
    if data["review"]:
        lines.append("需复查 " + _show([x["ref"] for x in data["review"]]))
    if data["uncertain"]:
        lines.append("范围待核 " + _show([x["op"] for x in data["uncertain"]]))
    if data["pending"]:
        lines.append(f"待核资料或提议 {data['pending_total']} 项，不能作为现行依据。")
    if mode == "plan":
        lines.append("关联对象 " + str(len(data["dependencies"])))
    extra = ["关联 " + x["kind"] + " " + x["ref"] for x in data["dependencies"]]
    used = len("\n".join(lines))
    for line in extra:
        if used + len(line) + 1 > budget:
            break
        lines.append(line)
        used += len(line) + 1
    if used > budget:
        lines.insert(0, "超出预算，已保留必要条件。")
    return "\n".join(lines)


def context(frame, identifier, *, scope="*", purpose="develop", budget=3200, policy=None):
    require(text(purpose) and purpose in PURPOSES and type(budget) is int and budget > 0,
            "INVALID_CONTEXT")
    state = effective(frame, identifier, scope)
    busy = activity(frame, identifier, scope)
    nodes = catalog(frame)
    deps, pages = _related(frame, state, nodes)
    gate = eligibility(frame, identifier, scope, policy=policy, state=state, impacts=pages)
    facts = [{k: r[k] for k in FIELDS if k in r} for r in state["effective"]]
    pending = [dict(ref=r["ref"], status=r.get("status")) for r in state["pending"][:4]]
    review = [x for page in pages for x in page["review"]]
    refs = {x["ref"] for x in facts + review + deps + pending}
    refs.update(x["op"] for x in busy["active"])
    refs.update(k for f in facts for k in f["claims"])
    refs.update(e["ref"] for f in facts for group in f["evidence"].values() for e in group)
    refs.update(k for d in state["disputes"] for k in d["heads"])
    brief = dict(id=identifier, scope=scope, purpose=purpose, version=frame["version"],
                 commit=frame["commit"], facts=facts, pending=pending, pending_total=len(state["pending"]),
                 active=busy["active"],
                 uncertain=busy["uncertain"], disputes=state["disputes"], gaps=state["gaps"],
                 allowed=gate["allowed"], reasons=gate["reasons"], dependencies=deps, review=review,
                 expand=dict(version=frame["version"], refs=sorted(refs), history=identifier,
                             pending_via="effective", git_ref=None if frame["current"] else frame["commit"]))
    reading = _reading(brief, budget)
    return dict(brief, reading=reading, chars=len(reading), budget=budget, over_budget=len(reading)>budget)
