"""Small coverage inputs. No judgments about the repository under test."""
from loreactor.fragments import inventory


def sample(case, source="# Policy\n\nTwo duties\n\nClarification", path="policy.md"):
    case.put(path, source)
    ref = case.commit()
    snap = inventory(ref, case.repo)
    ids = [p["id"] for f in snap["files"] if f["path"] == path for p in f["fragments"]]
    return ref, ids, dict(commit=ref, actor="author", items=[], knowledge=[])


def point(key, claim, owners=None, **extra):
    return dict(id=key, target=key, scope="project", conditions="always", exceptions=[],
                claim=claim, role="rule", requirements=owners or ["R03"], **extra)


def item(fragment, *links, disposition=None, reason="policy", importance="critical", **extra):
    return dict(fragment=fragment, points=list(links), reason=reason, importance=importance,
                disposition=disposition or ("extract" if links else "none"), **extra)
