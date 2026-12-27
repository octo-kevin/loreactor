"""Explicit local reconciliation. No checkouts, branch updates or remote access."""
from collections import defaultdict
import sys

from .analysis import require
from .codec import canonical, digest, fields, loads, text
from .materials import instant
from .merge_candidates import compare
from .merge_state import (ACTIONS, POSITION, RULE, ref_of, result_body, status, valid_choices)
from .projection import requirements
from .proposal import value
from .query_snapshot import snapshot
from .snapshot import Snapshot, git, pin
from .workspace import Workspace, event


def _frame(work, data, keys, *, extra=(), optional=()):
    keys = ("expect","actor","at",*keys)
    require(fields(data,(*keys,*extra),optional) and all(text(data[k]) for k in keys),"INVALID_RESOLUTION")
    instant(data["at"])
    return work.frame(data["expect"])


def _reachable(work, frame, commit):
    require(frame["commit"] and pin(commit,work.repo)==commit,"PINNED_INPUT_REQUIRED")
    git(work.repo,"merge-base","--is-ancestor",commit,frame["commit"],error="UNRELATED_INPUT")


def _source(row):
    values = value(row)
    if row.get("status")=="retired":
        values["status"]="retired"
    return values


def _bindings(rows, heads, prior):
    """Pin the basis too. A stable operation name alone does not prove its bytes."""
    inputs = {}
    todo = list(heads)
    if prior in rows:
        todo.append(prior)
    while todo:
        key = todo.pop()
        if key in inputs:
            continue
        require(key in rows,"MISSING_REFERENCE",op_id=key)
        item = rows[key]
        inputs[key] = digest(item)
        todo.extend(item["refs"])
        todo.extend(k for k in item["content"].get("supersedes",[]) if k in rows)
    return dict(sorted(inputs.items()))


def _grouped(page, frame):
    rows = frame["operations"]
    facts = requirements(frame)
    groups = defaultdict(list)
    for item in page.get("reconciliation",page["conflicts"]+page["independent"]):
        groups[item["id"],item["target"],item["scope"]].append(item)
    for (rid,target,area),items in sorted(groups.items()):
        claims = {c["op_id"]:c for item in items for c in item["claims"]+item.get("unchanged",[])}
        inputs = {k:c["version"] for k,c in sorted(claims.items())}
        require(all(k in facts and k in rows and digest(rows[k])==v for k,v in inputs.items()),
                "CLAIM_CHANGED",claims=list(inputs))
        bases = {c["base"] for c in claims.values()}
        prior = next(iter(bases)) if len(bases)==1 else None
        kind = "conflict" if any(p.get("code")=="COMPETING_VALUES" for p in items) else "independent"
        if len(bases)>1 or (prior and prior not in facts):
            kind = "uncertain"
        yield dict(id=rid,target=target,scope=area,except_scopes=items[0]["except_scopes"],
                   keys=sorted(p["key"] for p in items),base=prior,
                   last=_source(facts[prior]) if prior in facts else {},
                   inputs=_bindings(rows,inputs,prior),path=sorted(inputs),fields=items,type=kind,
                   values={k:_source(facts[k]) for k in inputs})
    for label,kind in (("uncertain","uncertain"),("materials","material")):
        for item in page[label]:
            key = item.get("op_id")
            inputs = {key:digest(rows[key])} if key in rows else {}
            owner = item.get("id")
            unknown = item.get("unknown") or not text(owner) or not text(item.get("scope"))
            yield dict(id="*" if unknown else owner,scope="*" if unknown else item["scope"],
                       unknown=unknown,target=item.get("target") or "*",keys=[item["key"]],
                       last=None,base=None,path=list(inputs),inputs=inputs,type=kind,detail=item)


def _revision(rows, ref, case, vote=None, choices=None):
    final = result_body(ref,case,vote,choices or {})
    links = [ref,*case["path"]]
    sources = {}
    for uid in case["path"]:
        for src in rows[uid]["sources"]:
            sources[canonical(src)] = src
    if vote:
        links.extend([vote,ref+"#review"])
    return event(ref+"#revision","revision",final,refs=links,change=ref,baseline=case["version"],
                 sources=[sources[k] for k in sorted(sources)])


def _store(work, frame, data, details):
    rows = frame["operations"]
    incoming, refs = [], []
    # A merge of another scope must not duplicate a still open pair of identical tips.
    existing = {digest([r["type"],r.get("keys"),r.get("inputs")]):ref
                for ref,r in status(frame)["cases"].items()
                if r["type"] in ("conflict","independent") and "source" not in r["missing"]}
    for body in details:
        same = digest([body["type"],body.get("keys"),body["inputs"]])
        if same in existing:
            refs.append(existing[same])
            continue
        case = dict(body,actor=data["actor"],at=data["at"],rule=RULE,actions=ACTIONS)
        ref = ref_of(case)
        refs.append(ref)
        if ref in rows:
            require(rows[ref]["kind"]=="merge.case" and ref_of(rows[ref]["content"])==ref,
                    "OP_ID_CONFLICT",op_id=ref)
            continue
        sources = [case["proof"]] if case["type"]=="bypass" else []
        incoming.append(event(ref,"merge.case",case,refs=sorted(case["inputs"]),sources=sources,change=ref,
                              baseline=case["version"]))
        if case["type"]=="independent" and len(case["path"])>1:
            incoming.append(_revision(rows,ref,case))
    saved = work.append(incoming,expect=frame["version"]) if incoming else dict(version=frame["version"],written=0)
    return dict(saved,cases=refs)


def register(work, data):
    frame = _frame(work,data,("merge","version","analysis"))
    _reachable(work,frame,data["merge"])
    page = compare(work.repo,data["merge"],reconcile=True)
    require(page["version"]==data["version"],"COMPARISON_CHANGED",actual=page["version"])
    details = [dict(part,analysis=data["analysis"],merge=page["merge"],common=page["base"],
                    version=page["version"],versions=page["versions"]) for part in _grouped(page,frame)]
    return _store(work,frame,data,details)


def verify_notice(repo, body):
    src = body["proof"]
    require(fields(src,("commit","path","version")) and all(text(v) for v in src.values()),
            "INVALID_BYPASS_PROOF")
    tree = Snapshot.scan(src["commit"],repo)
    require(tree.commit==src["commit"],"PINNED_INPUT_REQUIRED")
    git(repo,"merge-base","--is-ancestor",body["version"],tree.commit,error="UNRELATED_INPUT")
    required = {k:body[k] for k in (*POSITION,"check","bypassed_by")}
    require(loads(tree.read(src["path"],src["version"]))==required,"BYPASS_MISMATCH")


def notice(work, data):
    frame = _frame(work,data,(*POSITION,"check","kind"),extra=("proof",),optional=("bypassed_by",))
    _reachable(work,frame,data["version"])
    body = {k:data[k] for k in (*POSITION,"check","proof")}
    if data["kind"]=="bypass":
        require(text(data.get("bypassed_by")),"BYPASS_EVIDENCE_REQUIRED")
        body["bypassed_by"] = data["bypassed_by"]
        verify_notice(work.repo,body)
        _reachable(work,frame,body["proof"]["commit"])
    else:
        require(data["kind"]=="unknown" and text(data["proof"]) and "bypassed_by" not in data,
                "INVALID_CHECK_NOTICE")
    body.update(type=data["kind"],path=[],inputs={},last=None)
    result = _store(work,frame,data,[body])
    return dict(result,ref=result["cases"][0])


def _open(frame, data, needs):
    ref = data["ref"]
    case = status(frame)["cases"].get(ref)
    require(case and all(case.get(k)==data[k] for k in ("version","scope")),"CASE_MISMATCH")
    require(needs in case["missing"] and set(case["missing"]) <= {"decision","review"},
            "CANNOT_RESOLVE",missing=case["missing"])
    body = {k:case[k] for k in POSITION}
    body.update(case=ref,actor=data["actor"],at=data["at"])
    return ref,frame["operations"][ref]["content"],body


def decide(work, data):
    frame = _frame(work,data,("ref","scope","version","role","reply","evidence"),extra=("choices",))
    ref,case,body = _open(frame,data,"decision")
    require(data["role"]=="human" and valid_choices(case,data["choices"]),"HUMAN_DECISION_REQUIRED")
    body.update(role=data["role"],reply=data["reply"],choices=data["choices"],evidence=data["evidence"],
                binding=digest(frame["operations"][ref]))
    op = ref+"#decision"
    row = event(op,"merge.decision",body,refs=[ref],change=ref,baseline=case["version"])
    return dict(work.append([row],expect=frame["version"]),decision=op)


def review(work, data):
    frame = _frame(work,data,("ref","scope","version","decision","proof"))
    ref,case,body = _open(frame,data,"review")
    info = status(frame)["cases"][ref]
    vote = info["decision"]
    require(vote and vote==data["decision"],"DECISION_MISMATCH")
    rows = frame["operations"]
    body.update(proof=data["proof"],decision=vote,binding=digest(rows[vote]))
    body["owner"] = [frame["commit"],frame["branch"]]
    body["receipt"] = digest(body)
    op = ref+"#review"
    incoming = [event(op,"merge.review",body,refs=[ref,vote],change=ref,baseline=case["version"])]
    revision = None
    if case["type"]=="conflict":
        row = _revision(rows,ref,case,vote,rows[vote]["content"]["choices"])
        revision = row["op_id"]
        incoming.append(row)
    return dict(work.append(incoming,expect=frame["version"]),review=op,revision=revision)


def install(commands):
    menu = commands.add_parser("resolution",help="record and review scoped restrictions").add_subparsers(required=True)
    show = menu.add_parser("status")
    show.add_argument("--ref")
    show.set_defaults(run=lambda args:status(snapshot(".",ref=args.ref)))
    for name,fn in (("register",register),("notice",notice),("decide",decide),("review",review)):
        menu.add_parser(name).set_defaults(handler=fn,run=lambda args:args.handler(Workspace(),loads(sys.stdin.buffer.read())))
