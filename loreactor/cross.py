"""Observe shared project policy, the receiving ref and fresh CI evidence per action."""
import os
from pathlib import Path
import re

from .analysis import names, require
from .codec import digest, fields, loads, text
from .effective import effective, scopes, overlaps
from .eligibility import CONTROLLED, eligibility
from .errors import LoreactorError
from .identity import head
from .impact import UNKNOWN
from .merge_state import inspect_cases
from .query_snapshot import snapshot
from .snapshot import git, pin
from .status_source import observations
from .trace import catalog

SCHEMA = "cross/1"


def directory(repo):
    """All linked worktrees in one clone share the same trusted, local adapter state."""
    raw = git(repo,"rev-parse","--path-format=absolute","--git-common-dir").rstrip(b"\n")
    return Path(os.fsdecode(raw))/"loreactor"


def _known(value):
    return text(value) and value.strip().lower() not in UNKNOWN


def config(root):
    try:
        root.lstat()
    except FileNotFoundError:
        return None
    require(root.is_dir() and not root.is_symlink(),"INVALID_CHECK_DIRECTORY")
    data = _read(root/"checks.json")
    require(fields(data,("schema","parent","repository","checks")) and data["schema"]==SCHEMA
            and text(data["parent"]) and data["parent"].startswith(("refs/heads/","refs/remotes/"))
            and text(data["repository"]) and isinstance(data["checks"],list),"INVALID_CROSS_POLICY")
    for check in data["checks"]:
        require(fields(check,("name","rule","max_age"),("targets",))
                and text(check["name"]) and text(check["rule"])
                and re.fullmatch("[0-9a-f]{64}",check["rule"])
                and type(check["max_age"]) is int and check["max_age"]>0,"INVALID_CROSS_POLICY")
        if "targets" in check:
            groups = check["targets"]
            require(isinstance(groups,list) and groups and all(
                fields(r,("id","scope")) and all(map(_known,r.values())) for r in groups),
                "INVALID_CHECK_TARGET")
    require(names([r["name"] for r in data["checks"]]),"DUPLICATE_CHECK")
    return data


def _read(path):
    require(path.is_file() and not path.is_symlink(),"CHECK_SOURCE_UNAVAILABLE")
    return loads(path.read_bytes())


def _input(root, policy):
    if not policy["checks"]:
        return None
    try:
        return _read(root/"status.json")
    except (OSError,LoreactorError):
        return None


def _anchor(repo, parent, commit):
    # A merged topic tip can be the merge-base without ever being a receiving commit.
    git(repo,"check-ref-format",parent,error="INVALID_RECEIVING_REF")
    tip = pin(parent,repo)
    require(commit and git(repo,"rev-parse","--is-shallow-repository").strip()==b"false",
            "HISTORY_REQUIRED")
    count = int(git(repo,"rev-list","--count","--first-parent",tip,"^"+commit))
    base = pin(tip+"~"+str(count),repo) if count else tip
    git(repo,"merge-base","--is-ancestor",base,commit,error="BASE_UNAVAILABLE")
    return tip,base


def _dependencies(frame, state):
    """Carry the consumer area through a shared fact, retaining explicit cross-area links."""
    nodes = catalog(frame)
    affected = {(state["id"],area) for area in scopes(state["scope"])}
    todo = [(r["ref"],r["area"]) for r in state["effective"]]
    seen = set()
    while todo:
        ref,area = todo.pop()
        if (ref,area) in seen or ref not in nodes:
            continue
        seen.add((ref,area))
        node = nodes[ref]
        for key,role in node["links"].items():
            if role not in ("refs","depends") or key not in nodes:
                continue
            dep = nodes[key]
            body = dep["content"]
            areas = scopes(body.get("scope"))
            if not areas or areas & {"project","*"} or area in areas:
                areas = {area}
            for linked in areas:
                if dep["kind"] in ("fact","revision") and text(body.get("id")):
                    affected.add((body["id"],linked))
                todo.append((key,linked))
    return affected


def _older_rule(repo, frame, tip, case):
    """A notice on a distinct later value must not revoke an earlier verified baseline."""
    if case["type"] not in ("unknown","bypass"):
        return False
    version = case["version"]
    for key in ("id","target","scope"):
        if not _known(case.get(key)) or case[key] in ("*","project"):
            return False
    require(pin(version,repo)==version,"INVALID_NOTICE_VERSION")
    git(repo,"merge-base","--is-ancestor",version,tip,error="UNRELATED_NOTICE")
    if version==frame["commit"] or git(repo,"merge-base",version,frame["commit"]).decode().strip()==version:
        return False
    later = snapshot(repo,ref=version)
    def active(snap):
        state = effective(snap,case["id"],case["scope"])
        if state["disputes"] or state["gaps"]:
            return set()
        return {r["ref"] for r in state["effective"] if (r.get("target") or r["id"])==case["target"]}
    old,new = active(frame),active(later)
    if not old or not new or not old.isdisjoint(new):
        return False
    # Distinct IDs alone do not show that a newer branch replaced an older rule.
    from .projection import requirements
    facts = requirements(later)
    sources,stack = set(),list(new)
    while stack:
        key = stack.pop()
        if key not in sources and key in facts:
            sources.add(key)
            stack.extend(facts[key].get("supersedes",[]))
    return old<=sources and not (new & frame["operations"].keys())


def _matches(record, affected):
    owner,area = record.get("id"),record.get("scope")
    if not _known(owner) or not scopes(area) or not all(map(_known,scopes(area))):
        return True
    return any((owner in ("*",key) or key=="*") and overlaps(area,s)
               and s not in record.get("except_scopes",[]) for key,s in affected)


def _parent(repo, frame, affected, tip, read_parent):
    from .resolution import verify_notice
    from .retention import _history_gaps
    parent = read_parent(repo,ref=tip)
    require(parent["repository"]==frame["repository"],"PARENT_PROJECT_MISMATCH")
    for gap in parent["gaps"]+_history_gaps(repo,tip):
        yield dict(code="PARENT_GAP",problem=gap)
    for ref,case in inspect_cases(parent["operations"]).items():
        if not _matches(case,affected):
            continue
        if case["type"]=="bypass":
            verify_notice(repo,case)
        if case["missing"] and not _older_rule(repo,frame,tip,case):
            yield dict(code="PARENT_REVIEW_REQUIRED",ref=ref,version=case["version"],area=case["scope"],
                       id=case["id"],missing=case["missing"],status=case["type"])
    for owner,scope in sorted(affected):
        verdict = eligibility(parent,owner,scope)
        for reason in verdict["reasons"]:
            if reason["code"] in ("DISPUTE","REVIEW_REQUIRED","ISSUE_PENDING","MISSING_DEPENDENCY",
                                  "UNKNOWN_TARGET","UNKNOWN_SCOPE_OR_LINEAGE","UNREVIEWED_DEPENDENCY"):
                yield dict(code="PARENT_RESTRICTION",id=owner,area=scope,detail=reason,
                           actions=reason["actions"])


def _run(record, request, affected, data):
    if "targets" in record and not any(_matches(r,affected) for r in record["targets"]):
        return dict(request,status="independent",reason="OUTSIDE_POLICY",accepted=True)
    result = observations(data,request,record["max_age"])
    # Only positively located failures allow another action to continue.
    separate = (result["status"]=="failed" and result["verified"] and result["problems"]
                and not any(_matches(p,affected) for p in result["problems"]))
    accepted = result["status"]=="passed" and result["verified"]
    return dict(request,**result,independent=bool(separate),accepted=bool(accepted or separate))


def _stop(answer, detail, evidence):
    actions = detail.get("actions",CONTROLLED)
    answer["allowed"].update(dict.fromkeys(actions,False))
    answer["reasons"].append(dict(detail,actions=list(actions),checked_commit=evidence.get("commit"),
                                   parent_tip=evidence.get("tip"),
                                   remedy="refresh the exact check or review the affected version"))


def guarded(frame, identifier, scope="*", *, repo=None, policy=None, impacts=(), state=None, required=False):
    """Keep M2's local decision, then intersect it with mandatory shared checks."""
    return _guarded(frame,identifier,scope,repo=repo,policy=policy,impacts=impacts,state=state,
                    required=required,read_parent=snapshot)


def _guarded(frame, identifier, scope, *, repo, read_parent, policy=None, impacts=(), state=None, required=False):
    """A single team render can share its immutable receiver read across scopes."""
    if state is None:
        state = effective(frame,identifier,scope)
    answer = eligibility(frame,identifier,scope,policy=policy,impacts=impacts,state=state)
    repo = repo or frame.get("worktree") or frame.get("_root")
    info = dict(schema=SCHEMA,local=frame["commit"],checks=[],required=required)
    if not repo and not required:
        return answer
    try:
        require(repo,"REPOSITORY_REQUIRED")
        root = directory(repo)
        settings = config(root)
        if settings is None:
            require(not required,"CROSS_POLICY_REQUIRED")
            return answer
        info.update(parent=settings["parent"],repository=settings["repository"],config=digest(settings))
        tip,commit = _anchor(repo,settings["parent"],frame["commit"])
        info.update(tip=tip,commit=commit,project=frame["repository"])
        require(_known(identifier) and all(map(_known,scopes(scope))),"UNKNOWN_ACTION_SCOPE")
        affected = _dependencies(frame,state)
        require(all(_known(owner) and _known(area) for owner,area in affected),"UNKNOWN_DEPENDENCY_SCOPE")
        info["affected"] = sorted([dict(id=i,scope=s) for i,s in affected],key=lambda r:(r["id"],r["scope"]))
        for block in _parent(repo,frame,affected,tip,read_parent):
            _stop(answer,block,info)
        data = _input(root,settings)
        required_checks,results = {},[]
        for spec in settings["checks"]:
            request = dict(repository=settings["repository"],project=frame["repository"],commit=commit,
                           name=spec["name"],rule=spec["rule"])
            result = _run(spec,request,affected,data)
            info["checks"].append(result)
            if result.get("independent") or result["status"]=="independent":
                continue
            required_checks[spec["name"]] = spec["rule"]
            results.append(dict(name=spec["name"],rule=spec["rule"],repository=frame["repository"],
                                scope=scope,id=identifier,version=frame["version"],status=result["status"]))
        if required_checks:
            resolved = eligibility(frame,identifier,scope,state=state,
                                   policy=dict(required=required_checks,results=results))
            for problem in resolved["reasons"]:
                if problem["code"]=="CHECK_NOT_PASSED":
                    source = next(c for c in info["checks"] if c["name"]==problem["check"])
                    _stop(answer,dict(problem,source_reason=source.get("reason"),
                                      mismatch=problem["mismatch"] or source["status"]=="mismatch"),info)
        require(tip==pin(settings["parent"],repo) and settings==config(root)
                and data==_input(root,settings) and (not frame["current"] or frame["commit"]==head(repo)),
                "CHECK_INPUT_CHANGED")
    except (OSError,ValueError,TypeError,RecursionError,KeyError,AttributeError,IndexError,LoreactorError) as exc:
        code = exc.code if isinstance(exc,LoreactorError) else "CHECK_UNAVAILABLE"
        _stop(answer,dict(code=code),info)
    return dict(answer,cross=info)


def inspect(repo, identifier, scope="*", *, ref=None):
    return guarded(snapshot(repo,ref=ref),identifier,scope,repo=repo,required=True)


def install(commands):
    check = commands.add_parser("cross-check",help="inspect the receiving baseline and required check results")
    check.add_argument("id")
    check.add_argument("--scope",default="*")
    check.add_argument("--ref")
    check.add_argument("--action",choices=CONTROLLED)
    def run(args):
        result = inspect(".",args.id,args.scope,ref=args.ref)
        if args.action:
            require(result["allowed"][args.action],"ACTION_RESTRICTED",action=args.action,report=result)
        return result
    check.set_defaults(run=run)
