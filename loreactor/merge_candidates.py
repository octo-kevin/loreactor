"""Compare verified contributions, without resolving or publishing business values."""
from collections import defaultdict

from .analysis import require
from .codec import canonical, digest, text
from .effective import scopes
from .legacy import scan
from .legacy_links import pending_decisions
from .three_way import three_way

RULE = "merge-candidates/1"
GENERAL = {"*", "project"}
UNKNOWN = {"unknown", "?", "tbd", "待定", "待确认", "未知"}


def _claim(source, change, field):
    op = change["op_id"]
    row = source["operations"][op]
    # Never treat evidence for another revision as proof of this value.
    return dict(op_id=op,version=digest(row),change_id=row["change_id"],id=change["id"],
                base=change["base"],before=change["before"].get(field),value=change["after"].get(field),
                present=field in change["after"],status=change["status"],
                decision=row["content"].get("decision"),origins=source["origins"][op],
                **{k:change[k] for k in ("scope","lineage","related","sources","base_sources","evidence")})


def _key(row):
    # Location metadata may change when a branch is copied. Identity follows the versions.
    claims = sorted((c["op_id"], c["version"], c["base"], digest(c["value"])) for c in row["claims"])
    return digest([RULE,row["ids"],row["target"],row["scope"],row["except_scopes"],
                   row["field"],row["before"],claims])


def _fields(source, changes, scope, exclude):
    # Retirement competes with an edit even when they touch different fields.
    neutral = [r for r in changes if not r["fields"]]
    active = [r for r in changes if r["fields"]]
    retired = {r["status"] == "retired" for r in active}
    fields = {"status"} if len(retired)>1 else {k for c in changes for k in c["fields"]}
    if not fields and len(neutral)>1:
        fields = {None}
    for field in sorted(fields):
        selected = [c for c in active if len(retired)>1 or field in c["fields"]] or neutral
        claims = [_claim(source,c,field) for c in sorted(selected,key=lambda c:c["op_id"])]
        ids = sorted({c["id"] for c in changes})
        target = changes[0]["target"]
        origins = {digest([c["base"],c["before"]]) for c in claims}
        aligned = len(origins) == 1 and len(ids) == 1
        result = dict(id=ids[0] if len(ids)==1 else None,ids=ids,target=target,scope=scope,
                      except_scopes=exclude,field=field,base=claims[0]["base"] if aligned else None,
                      before=claims[0]["before"] if aligned else None,claims=claims)
        if field is not None and neutral:
            result["unchanged"] = [_claim(source,c,field) for c in neutral]
        result["key"] = _key(result)
        if not aligned:
            yield "uncertain", dict(result,code="UNALIGNED_CLAIMS",unknown=True)
        elif len({digest([c["present"],c["value"],c["status"]]) for c in claims})>1:
            yield "conflicts",dict(result,code="COMPETING_VALUES")
        else:
            yield "independent",result


def _slots(source, changes):
    """Partition finite intersections and leave a single, explicitly qualified remainder."""
    concrete = set()
    general = []
    for row in changes:
        domains = scopes(row["scope"])
        if domains & GENERAL:
            general.append(row)
            concrete.update(row["except_scopes"])
        else:
            concrete.update(domains)
    for area in sorted(concrete):
        selected = [r for r in changes if area in scopes(r["scope"])
                    or r in general and area not in r["except_scopes"]]
        if selected:
            yield from _fields(source,selected,area,[])
    if general:
        yield from _fields(source,general,"project",sorted(concrete))


def _unknown(source, problem):
    key = problem.get("op_id")
    row = source["operations"].get(key,{})
    body = row.get("content",{})
    scope = problem.get("scope") or body.get("scope")
    areas = scopes(scope)
    unknown = (not areas or any(n.strip().lower() in UNKNOWN for n in areas)
               or not text(body.get("id") or problem.get("id")))
    return {**problem, "id":problem.get("id") or body.get("id"),
            "target":problem.get("target") or body.get("target"),"scope":"*" if unknown else scope,
            "unknown":unknown,"origins":source["origins"].get(key,[]),
            "sources":row.get("sources",[]),"claim":body,
            "key":digest([RULE,problem,digest(row)])}


def registered(item, rows):
    """A file name alone does not establish coverage. Keep deletion and review obligations."""
    current = item["new"]
    if not current or item.get("use"):
        return []
    path, version = current["path"],current["version"]
    matches, points = [], {}
    for op,row in rows.items():
        data = row["content"]
        if row["kind"] == "attachment" and data.get("uses") and data.get("bindings"):
            if data.get("path")==path and data.get("version_id")==version:
                matches.append(op)
        if row["kind"] == "knowledge" and data.get("requirements") and data.get("fragment"):
            for src in row["sources"]:
                if src["path"]==path and src["version"]==version and src.get("fragment")==data["fragment"]:
                    use = rows.get(data.get("use"),{})
                    if (use.get("kind")=="source" and use["content"].get("origin")=="repo"
                            and use["content"].get("path")==path and use["content"].get("version")==version):
                        points[src["fragment"]] = op
    needed = {p["id"] for p in item["fragments"]}
    if needed and needed <= points.keys() and not item["removed"]:
        matches.extend(points[i] for i in needed)
    return sorted(set(matches))


def material_findings(report, rows):
    """Accept a legacy comparison of the actual documents and a matching operation set."""
    findings = []
    for item in report["items"]:
        if item["blocking"] and not registered(item,rows):
            findings.append(dict(item,code="UNREVIEWED_MATERIAL"))
    for key,code in (("mismatches","STALE_MATERIAL"),("carried","OUTSTANDING_MATERIAL")):
        findings.extend(dict(item,code=code) for item in report[key])
    return findings


def analyze(source, *, materials=()):
    """The input is an M4-04 comparison, never arbitrary CLI data."""
    rows = source["operations"]
    pending = pending_decisions(rows)
    grouped = defaultdict(list)
    result = dict(independent=[],conflicts=[],uncertain=[],materials=sorted(materials,key=canonical))
    proposals, evidence = {}, {}
    for key,row in sorted(rows.items()):
        if row["kind"] in ("proposal","proposal.set","interpretation","interpretation.review",
                           "clarification","note") or (row["kind"]=="revision"
                           and row["content"].get("status") not in ("confirmed","retired")):
            proposals[key] = row
        if row["kind"] in ("evidence","outcome","task.report","task.check","attachment","criterion"):
            evidence[key] = row
    for problem in source["gaps"]+source["conflicts"]:
        result["uncertain"].append(_unknown(source,problem))
    for side in ("left","right"):
        for change in source["changes"][side]:
            key = change["op_id"]
            if rows[key]["content"].get("decision") in pending:
                proposals[key] = rows[key]
                result["uncertain"].append(_unknown(source,dict(code="LEGACY_REVIEW_REQUIRED",op_id=key)))
                continue
            grouped[change["id"], change["target"]].append(change)
    for _,changes in sorted(grouped.items()):
        for group,item in _slots(source,changes):
            result[group].append(item)
    for group in ("independent","conflicts","uncertain"):
        result[group].sort(key=lambda r:r["key"])
    blockers = sorted({r["key"] for k in ("conflicts","uncertain","materials") for r in result[k]})
    versions = sorted([source["left"],source["right"]])
    return dict(result,rule=RULE,project=source["project"],base=source["base"],versions=versions,
                version=digest([RULE,source["base"],versions,source["merge"],result]),
                merge=source["merge"],blocking=blockers,proposals=proposals,evidence=evidence)


def _reconciliation(source):
    """Include equivalent tips as lineage, without treating retained old values as edits."""
    held = pending_decisions(source["operations"])
    groups = defaultdict(list)
    for items in [*source["changes"].values(), source.get("unchanged",[])]:
        for change in items:
            key = change["op_id"]
            if source["operations"][key]["content"].get("decision") not in held:
                groups[change["id"],change["target"]].append(change)
    return sorted((item for changes in groups.values() for group,item in _slots(source,changes)
                   if group in ("independent","conflicts")),key=lambda r:r["key"])


def compare(repo,left,right=None,*,base=None,reconcile=False):
    data = three_way(repo,left,right,base=base)
    start, findings = data["base"], []
    if start:
        commits = [data["merge"]] if data["merge"] else sorted({data["left"],data["right"]})
        for commit in commits:
            if commit==start:
                continue
            report = scan(repo,start,commit)
            rows = {k:v for k,v in data["operations"].items()
                    if data["merge"] or any(r["commit"]==commit for r in data["origins"][k])}
            findings.extend(dict(row,commit=commit) for row in material_findings(report,rows))
    page = analyze(data,materials=findings)
    if reconcile and data["unchanged"]:
        page["reconciliation"] = _reconciliation(data)
    return page


def install(commands):
    parser = commands.add_parser("compare-branches",help="identify competing versions and material gaps")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--left")
    mode.add_argument("--merge")
    parser.add_argument("--right")
    parser.add_argument("--base")

    def command(args):
        require(bool(args.left) == bool(args.right),"INVALID_COMPARISON")
        return compare(".",args.merge or args.left,args.right,base=args.base)

    parser.set_defaults(run=command)
