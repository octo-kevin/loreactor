"""Derive a reviewable local team view from receiving commits only."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .analysis import names, require
from .codec import canonical, digest, loads, text
from .errors import LoreactorError
from .snapshot import git
from .team_details import candidates, describe
from .team_inputs import Receiver, pairs

RULE = "team/1"


def _page(receiver, owner, area):
    frame = receiver.frame
    state,retired,gate = receiver.examine(owner,area)
    permitted = gate["allowed"]["publish"]
    choice = frame if permitted else None
    facts = state["effective"] if permitted else []
    prior_checks = []
    if not permitted:
        old = receiver.previous(state,gate)
        if old:
            choice,facts,prior_checks = old
    if permitted:
        status = "current" if facts else "retired"
    else:
        status = "held" if choice else "gap"
    info = describe(choice or frame,owner,area,facts)
    return dict(info,id=owner,scope=area,status=status,retired=retired,
                selected=choice["commit"] if choice else None,
                selected_checks=prior_checks if not permitted else gate["cross"]["checks"],
                candidates=candidates(frame,owner,area),disputes=state["disputes"],
                withheld=[] if permitted else [r["ref"] for r in state["effective"]],
                allowed=gate["allowed"],reasons=gate["reasons"],gaps=state["gaps"],
                checks=gate["cross"]["checks"])


def _literal(value):
    # No terminal controls or embedded lines from the source document.
    return json.dumps(value,ensure_ascii=False,sort_keys=True)


def reading(view):
    title = {"current":"现行","retired":"已废弃","held":"受限，仅展示最后核准版本","gap":"受限，缺可信值"}
    lines = [f'接收版本 {view["commit"]} · {view["rule"]} · {view["version"]}']
    for page in view["pages"]:
        lines.extend(["",f'{_literal(page["id"])} · {_literal(page["scope"])} · {title[page["status"]]}'])
        if page["selected"]:
            lines.append("依据提交 " + page["selected"])
        for fact in page["facts"]:
            if fact.get("role") == "technical-conditions" and fact.get("plan_basis"):
                lines.append("技术计划条件，产品终验另行记录。依据 "+_literal(fact["plan_basis"]))
            lines.append("规则 " + _literal(fact["ref"]) + " " + _literal(fact.get("rules",[])))
            for field,label in (("title","目标"),("constraints","约束"),("exceptions","例外"),
                                ("forbidden","禁止"),("missing","缺证")):
                if fact.get(field):
                    lines.append(label+" "+_literal(fact[field]))
            origin = fact["origin"]
            for item in origin["sources"]:
                lines.append("原件 "+_literal(item))
            if origin["decisions"]:
                lines.append("确认 "+_literal([r["op"] for r in origin["decisions"]]))
            if origin.get("review"):
                lines.append("复核 "+_literal(origin["review"]))
            for item in fact.get("conditions",[]):
                lines.append("条件 "+_literal(item["criterion"])+" "+item["status"]+" "+_literal(item["evidence"]))
            if not fact.get("criteria"):
                lines.append("未登记验收条件，不能据此认定交付。")
        for op in page["tasks"]:
            lines.append("任务 "+_literal(op["op"])+" "+_literal(op.get("boundary")))
        for item in page["scenarios"]:
            lines.append("待核场景 "+_literal(item))
        intake = 0
        for item in page["candidates"]:
            if item["origin"].get("coverage"):
                intake += 1
                continue
            lines.append("待核 "+_literal(item["op"])+" "+_literal(item.get("after")))
            if item.get("conditions"):
                lines.append("适用条件 "+_literal(item["conditions"]))
            if item.get("exceptions"):
                lines.append("候选例外 "+_literal(item["exceptions"]))
        if intake:
            lines.append(f"接管时尚待核对的关联 {intake} 条。详见本页 JSON 的 candidates 和 origin.point。")
        for dispute in page["disputes"]:
            lines.append("争议 "+_literal([dict(ref=r["ref"],rules=r.get("rules")) for r in dispute["candidates"]]))
        if page["retired"]:
            label = "废弃记录 " if page["allowed"]["publish"] else "受限版本中的废弃记录 "
            lines.append(label+_literal(page["retired"]))
        for reason in page["reasons"]:
            lines.append("限制 "+_literal(reason))
    return "\n".join(lines)


def _path(repo, view):
    # Each linked worktree has its own private git directory. No tracked or intake path.
    root = Path(os.fsdecode(git(repo,"rev-parse","--absolute-git-dir").rstrip(b"\n")))
    folder = root/"loreactor-views"
    key = digest([view[k] for k in ("project","parent","ids","scope")])
    path = folder/(key+".json")
    require(not folder.is_symlink() and not path.is_symlink()
            and (not path.exists() or path.is_file()),"UNSAFE_OUTPUT")
    return path


def _publish(repo, receiver, path, record):
    path.parent.mkdir(mode=0o700,exist_ok=True)
    previous = path.read_bytes() if path.exists() else None
    if previous is not None:
        prior = loads(previous)
        require(isinstance(prior,dict) and isinstance(prior.get("view"),dict)
                and prior["view"].get("rule")==RULE and prior.get("digest")==digest(prior["view"]),
                "UNSAFE_OUTPUT")
    temp = NamedTemporaryFile(dir=path.parent,delete=False)
    try:
        with temp:
            temp.write(canonical(record)+b"\n")
            temp.flush()
            os.fsync(temp.fileno())
        receiver.verify()
        require(_path(repo,record["view"])==path
                and previous==(path.read_bytes() if path.exists() else None),"TEAM_VIEW_CHANGED")
        os.replace(temp.name,path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _build(repo, identifiers, scope, ref, publish, rule):
    require(rule==RULE,"UNSUPPORTED_TEAM_RULE",requested=rule,supported=RULE)
    require(isinstance(identifiers,(list,tuple)) and names(list(identifiers)) and text(scope)
            and (ref is None or text(ref)) and type(publish) is bool,"INVALID_REQUEST")
    receiver = Receiver(repo,ref)
    require(not publish or receiver.commit==receiver.tip,"NOT_RECEIVING_TIP")
    frame = receiver.frame
    pages = [_page(receiver,owner,area) for owner,area in pairs(frame,identifiers,scope)]
    require(pages,"NO_TEAM_REQUIREMENTS")
    index = {}
    for n,p in enumerate(pages):
        index.setdefault(p["id"],{})[p["scope"]] = n
    view = dict(rule=rule,query_rule=frame["rule"],check_rule=frame["check_rule"],
                project=frame["repository"],parent=receiver.parent,tip=receiver.tip,
                commit=receiver.commit,version=frame["version"],policy=digest(receiver.config),
                ids=sorted(identifiers),scope=scope,pages=pages,index=index,
                restricted=sum(not p["allowed"]["publish"] for p in pages))
    record = dict(view=view,digest=digest(view),reading=reading(view))
    path = _path(repo,view)
    published = publish and view["restricted"]<len(pages)
    if published:
        _publish(repo,receiver,path,record)
    else:
        receiver.verify()
    return dict(record,published=published,path=str(path))


def rebuild(repo=".", *, identifiers=(), scope="*", ref=None, publish=False, rule=RULE):
    """Reconstruct the index, structured evidence and plain reading from the same selection."""
    try:
        return _build(repo,identifiers,scope,ref,publish,rule)
    except (TypeError,KeyError,AttributeError,ValueError,IndexError,RecursionError) as exc:
        raise LoreactorError("TEAM_INPUT_INVALID",reason=type(exc).__name__) from exc


def install(commands):
    cmd = commands.add_parser("team-view",help="rebuild the receiving branch's committed team view")
    cmd.add_argument("--id",action="append",default=[])
    cmd.add_argument("--scope",default="*")
    cmd.add_argument("--ref",help="inspect this receiving commit without switching trees")
    cmd.add_argument("--rule",default=RULE)
    cmd.add_argument("--publish",action="store_true",help="atomically store the local receiving view")
    cmd.add_argument("--read",action="store_true",help="show a plain reading")
    def run(args):
        result = rebuild(identifiers=args.id,scope=args.scope,ref=args.ref,publish=args.publish,rule=args.rule)
        require(not args.publish or result["published"],"TEAM_VIEW_RESTRICTED",report=result)
        return result
    cmd.set_defaults(run=run)
