"""Offline analysis and review inputs for the coverage contracts."""
from coverage_fixture import point, item
from loreactor.analysis import analyze
from loreactor.coverage_history import track
from loreactor.fragments import inventory
from loreactor.semantic import isolate, freeze, compare


def policy(case, *, second="stop", role="rule", scope="checkout", path="policy.md",
           conditions="always", attachment=None):
    case.put(path,"Unverified action: stop\n\nDuring checkout: "+second)
    if attachment:
        case.put(attachment+".bin",b"\x00\xff")
    ref=case.commit()
    snap=inventory(ref,case.repo)
    observations, entries, points, answers = [], [], [], []
    for f in snap["files"]:
        for p in f["fragments"]:
            current=f["path"] == path
            is_bin=f["path"] == str(attachment)+".bin"
            key="global" if p["start"] == 1 else "local"
            refs=[key] if current else []
            if current:
                value="stop" if key=="global" else second
                fact=point(key,value,["R10"],value=value) if value in ("stop","warn") else point(key,value,["R10"])
                fact.update(target="gate")
                if key=="local":
                    fact.update(conditions=conditions,scope=scope,role=role)
                points.append(fact)
            level=attachment if is_bin else "critical" if current else "reference"
            entries.append(item(p["id"],*refs,disposition="extract" if current else "reference",
                                importance=level))
            obs="obs-"+p["id"]
            observations.append(dict(id=obs,path=f["path"],start=p["start"],end=p["end"],
                                     scope="project",meaning="check policy" if current else "source only",
                                     kind="constraint" if current and (key=="global" or role=="rule")
                                     else "reference"))
            answers.append(dict(observation=obs,fragment=p["id"],points=refs,reason="checked in scope",
                                impact=["R10"] if current else [],verdict="match" if current else "reference"))
    note=dict(commit=ref,actor="extractor",items=entries,knowledge=points)
    history=track(ref,case.repo,notes=[note],write=False)
    analysis=analyze(ref,note,case.repo)
    blind=freeze(isolate(ref,case.repo),"reader",observations)
    responses=dict(actor="reader",seal=blind["seal"],analysis_id=analysis["analysis_id"],results=answers)
    review=compare(blind,analysis,responses)
    return [snap,history,analysis,review], note, dict(blind=blind,answers=responses)
