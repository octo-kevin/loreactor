"""Rebuild scoped restrictions from original cases, votes, reviews and derived revisions."""
from datetime import datetime

from .analysis import names
from .codec import digest, text

RULE = "resolution/1"
ACTIONS = ["implement","accept","publish"]
POSITION = ("id","scope","target","version")


def ref_of(body):
    return "case-"+digest([RULE,{k:v for k,v in body.items() if k not in ("actor","at","analysis")}])


def _stamp(body):
    if not all(text(body.get(k)) for k in ("at","actor")):
        return False
    try:
        return datetime.fromisoformat(body["at"]).utcoffset() is not None
    except ValueError:
        return False


def valid_choices(case, choices):
    if not isinstance(choices,dict):
        return False
    if case["type"] in ("bypass","unknown","uncertain","material"):
        return choices == {"action":"recheck"}
    disputed = {p["field"]:{r["op_id"] for r in p["claims"]}
                for p in case["fields"] if p.get("code")=="COMPETING_VALUES"}
    return (choices.keys()==disputed.keys()
            and all(text(v) and v in disputed[k] for k,v in choices.items()))


def result_body(ref, case, vote, choices):
    """Apply independent changes and only the disputed fields expressly decided."""
    result = dict(case["last"])
    for item in case["fields"]:
        field = item["field"]
        if field is None:
            continue
        claim = next(c for c in item["claims"] if field not in choices or c["op_id"]==choices[field])
        if field == "status" and field in choices:
            result = dict(case["values"][claim["op_id"]])
            break
        if claim["present"]:
            result[field] = claim["value"]
        else:
            result.pop(field,None)
    result.setdefault("status","confirmed")
    return dict(result,id=case["id"],scope=case["scope"],target=case["target"],
                supersedes=case["path"],merge_case=ref,merge_base=case["base"],
                except_scopes=case["except_scopes"],merge_vote=vote)


def _item(rows, ref, key, kind, case, binding):
    row = rows.get(key,{})
    data = row.get("content",{})
    if (row.get("kind") == "merge."+kind and data.get("case")==ref
            and all(data.get(k)==case[k] for k in POSITION) and _stamp(data)
            and row["baseline"]==case["version"] and row["change_id"]==ref
            and data.get("binding")==binding and ref in row["refs"]):
        return data
    return {}


def _inspect(rows, ref, row):
    case = row["content"]
    if (ref != ref_of(case) or row["baseline"]!=case["version"] or row["change_id"]!=ref
            or not _stamp(case) or case["rule"] != RULE or case["actions"] != ACTIONS
            or not all(text(case.get(k)) for k in POSITION) or not names(case["path"])
            or case["type"] not in ("conflict","independent","bypass","unknown","material","uncertain")):
        raise ValueError("invalid case")
    info = dict(case,ref=ref,missing=[],status="pending",decision=None,review=None,revision=None)
    missing = info["missing"]
    if not all(k in rows and k in row["refs"] and digest(rows[k]) == v for k,v in case["inputs"].items()):
        missing.append("source")
    if any(k not in case["inputs"] for k in case["path"]):
        missing.append("source")
    if case["type"] == "bypass" and not (text(case.get("bypassed_by")) and row["sources"] == [case["proof"]]):
        missing.append("receipt")
    if case["type"] == "unknown" and ("bypassed_by" in case or not text(case.get("proof"))):
        missing.append("check")
    choices = {}
    if case["type"] != "independent":
        did, rid = ref+"#decision", ref+"#review"
        vote = _item(rows,ref,did,"decision",case,digest(row))
        if not (vote.get("role")=="human" and text(vote.get("reply")) and text(vote.get("evidence"))
                and valid_choices(case,vote.get("choices"))):
            missing.extend(["decision","review"])
            return info
        choices = vote["choices"]
        info["decision"] = did
        proof = _item(rows,ref,rid,"review",case,digest(rows[did]))
        if not (proof.get("decision")==did and text(proof.get("proof")) and did in rows[rid]["refs"]
                and proof.get("owner")==[rows[rid]["head"],rows[rid]["branch"]]
                and proof.get("receipt")==digest({k:v for k,v in proof.items() if k!="receipt"})):
            missing.append("review")
            return info
        info["review"] = rid
    if case["type"] in ("conflict","independent") and len(case["path"])>1:
        uid = ref+"#revision"
        update = rows.get(uid,{})
        expected = result_body(ref,case,info["decision"],choices)
        owner = rows[info["review"]] if info["review"] else row
        required = {ref,*case["path"]}
        if info["review"]:
            required.update([info["review"],info["decision"]])
        if (update.get("kind")!="revision" or update.get("content")!=expected
                or update["baseline"]!=case["version"] or update["change_id"]!=ref
                or any(update[k]!=owner[k] for k in ("head","branch"))
                or not required <= set(update["refs"])):
            missing.append("revision")
        else:
            info["revision"] = uid
    if not missing:
        info["status"] = "combined" if case["type"]=="independent" else "reviewed"
    return info


def inspect_cases(rows):
    cases = {}
    for ref,row in sorted(rows.items()):
        if row["kind"] != "merge.case":
            continue
        try:
            cases[ref] = _inspect(rows,ref,row)
        except (KeyError,TypeError,ValueError,StopIteration,AttributeError):
            cases[ref] = dict(ref=ref,id="*",scope="*",unknown=True,path=[],actions=ACTIONS,
                              status="invalid",missing=["case"],type="invalid",version=None)
    return cases


def valid_revisions(rows):
    return {p["revision"] for p in inspect_cases(rows).values()
            if not p["missing"] and p.get("revision")}


def pending(rows):
    return [p for p in inspect_cases(rows).values() if p["missing"]]


def status(frame):
    cases = inspect_cases(frame["operations"])
    return dict(rule=RULE, cases=cases, version=frame["version"], commit=frame["commit"],
                blocking=sorted(k for k,p in cases.items() if p["missing"]), gaps=frame["gaps"])
