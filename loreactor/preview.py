"""Read the current tree without opening a writer, changing refs or publishing."""
import json

from .analysis import require
from .codec import text
from .context import context
from .effective import effective


def _show(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _proposal(frame, item):
    op = frame["operations"][item["op"]]
    origins = []
    for ref in op["refs"]:
        row = frame["operations"].get(ref, {})
        if row.get("kind") == "interpretation":
            origins.extend(row["content"].get("sources", []))
        else:
            origins.append(ref)
    body = op["content"]
    return dict(item, after=item["after"] or body.get("rules"), keep=body.get("keep", []),
                sources=origins or op["sources"], proposal=body.get("proposal"))


def _reading(view):
    lines = [f"{view['id']} · {view['scope']} · {view['branch'] or '分离 HEAD'}",
             f"提交 {view['commit']} · 快照 {view['version']}"]
    for group, label in (("current", "已确认"), ("last_trusted", "最后共同版本，仅供核对")):
        for fact in view[group]:
            local = "，未提交" if fact["uncommitted"] else ""
            lines.append(f"{label}{local} [{fact['area']}] {fact['ref']} {_show(fact.get('rules', []))}")
            for field, title in (("constraints", "约束"), ("exceptions", "例外"),
                                 ("forbidden", "禁止"), ("missing", "缺证")):
                if fact.get(field):
                    lines.append(title + " " + _show(fact[field]))
    for row in view["pending"]:
        lines.append(f"待确认 {row['op']} {_show(row['after'])} 依据 {_show(row['sources'])}")
    for row in view["boundaries"]:
        lines.append(f"边界 {row['op']} {_show(row['boundary'])}")
    for dispute in view["disputes"]:
        lines.append(f"争议 {dispute['area']} {_show(dispute['heads'])}")
        if not dispute["last"]:
            lines.append("没有可确定的共同版本。")
    for reason in view["reasons"]:
        lines.append("受限 " + _show(reason))
    lines.append("动作 " + _show(view["allowed"]))
    return "\n".join(lines)


def preview(frame, identifier, scope="*", *, policy=None):
    require(frame["current"], "CURRENT_TREE_ONLY")
    brief = context(frame, identifier, scope=scope, policy=policy)
    local = set(frame["local"])
    active = brief["active"]
    pending = [_proposal(frame, r) for r in active if r["kind"] in ("proposal", "revision")]
    current = [dict(r, uncommitted=r["ref"] in local) for r in brief["facts"]]
    previous = []
    for dispute in brief["disputes"]:
        last = dispute.get("last")
        if last:
            previous.append(dict(last, area=dispute["area"], uncommitted=last["ref"] in local))
    related = {r["op"] for r in active + brief["uncertain"]}
    related.update(r["ref"] for r in current + previous)
    related.update(uid for d in brief["disputes"] for uid in d["heads"])
    view = {k:brief[k] for k in ("id","scope","version","commit","allowed","reasons",
                                  "disputes","gaps","review","uncertain","expand")}
    view.update(branch=frame["branch"], current=current, last_trusted=previous,
                pending=pending, local=sorted(local & related),
                boundaries=[r for r in active if r.get("boundary")],
                materials=effective(frame,identifier,scope)["pending"])
    return dict(view, reading=_reading(view))


def rehearsal(sample):
    """Check the shape of an offline exercise, never grant real approval."""
    require(isinstance(sample, dict), "INVALID_REHEARSAL")
    def part(name):
        value = sample.get(name)
        return value if isinstance(value, dict) else {}

    task = sample.get("task")
    plan, prep, isolation = (part(k) for k in ("plan","prepare","isolation"))
    missing = []
    if not (text(task) and isinstance(plan.get("approve"), list) and task in plan["approve"]
            and text(plan.get("plan_version"))):
        missing.append("plan")
    if not (text(prep.get("op")) and prep.get("task") == task and prep.get("status") == "READY"
            and prep.get("plan_version") == plan.get("plan_version")):
        missing.append("prepare")
    for phase in ("red", "green"):
        light = part(phase)
        tests = light.get("tests")
        code = light.get("exit")
        valid = (light.get("phase") == phase and text(light.get("revision"))
                 and text(light.get("preparation")) and (not prep or light["preparation"] == prep.get("op"))
                 and type(code) is int and isinstance(tests, dict) and tests)
        if phase == "red":
            valid = valid and code != 0 and "fail" in tests.values()
        else:
            valid = valid and code == 0 and all(s == "pass" for s in tests.values())
            red = part("red")
            if red and isinstance(red.get("tests"), dict):
                valid = valid and red["tests"].keys() <= tests.keys()
        if not valid:
            missing.append(phase)
    trees = isolation.get("trees")
    if not (isinstance(trees,list) and len(trees)==2 and all(map(text,trees)) and trees[0]!=trees[1]
            and text(isolation.get("before")) and isolation["before"] == isolation.get("after")
            and isolation.get("different") is True):
        missing.append("isolation")
    return missing
