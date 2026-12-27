"""Two separate scopes with synthetic reviewers. Not real business decisions."""
from coverage_case import policy
from loreactor.analysis import analyze
from loreactor.baseline import baseline
from loreactor.batches import export
from loreactor.codec import digest
from loreactor.coverage_history import track
from loreactor.journal import Journal
from loreactor.replay import replay
from loreactor.review import begin
from loreactor.semantic import compare


def setup_case(case, *, warning=False, twice=False, attachment=False):
    case.put("goals.md", "### R10 Gate\n\nVerify scope\n\n### R03 Review\n\nKeep records\n")
    args,note,audit = policy(case, second="warn" if warning else "stop",
                             attachment="reference" if attachment else None)
    first = note["knowledge"][0]
    first["requirements"].append("R03")
    if twice:
        extra = []
        for p in note["knowledge"]:
            clone = dict(p,id=p["id"]+"-two",target="secondary")
            extra.append(clone)
        note["knowledge"].extend(extra)
        for row in note["items"]+audit["answers"]["results"]:
            if row["points"]:
                row["points"].append(row["points"][0]+"-two")
    ref = note["commit"]
    analysis = analyze(ref,note,case.repo)
    audit["answers"]["analysis_id"] = analysis["analysis_id"]
    compare(audit["blind"], analysis, audit["answers"])
    book = Journal(case.repo)
    review = begin(book, replay(ref,case.repo),baseline(ref,case.repo))
    history = track(ref,case.repo,notes=[note])
    body = dict(review=review,history=history["id"],note=note,audit=audit)
    return book,body


def seal(case,book):
    if book.pending():
        export(book)
    case.git("add","--",".loreactor/records")


def scoped_grant(body):
    return dict(point="global",owner="R10",scope="project",version=digest(body["note"]["knowledge"][0]),
                confirmation=dict(type="human",by="fixture",source="case#2",quote="only for R10"))
