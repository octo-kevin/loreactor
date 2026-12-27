"""Check the structured citations of a proposed answer, independent of its prose."""
from .analysis import require
from .codec import canonical, text


def card(question, page, brief=None, *, action, selection=None):
    """Consume actual lookup and context responses; never execute the cited materials."""
    require(text(question) and isinstance(page, dict) and text(page.get("version"))
            and isinstance(page.get("current"), list), "MISSING_LOOKUP")
    if brief is not None:
        require(brief.get("version") == page["version"], "SNAPSHOT_CHANGED")
    candidates = [{k: row[k] for k in ("id", "scope", "title", "status", "ref", "sources")}
                  for row in page["current"]]
    base = dict(question=question, version=page["version"], action=action)
    identities = {r["id"] for r in candidates}
    if not candidates or page.get("next"):
        return dict(base, decision="search", candidates=candidates, cursor=page.get("next"))
    if len(identities) > 1 and selection is None:
        return dict(base, decision="clarify", candidates=candidates)
    if selection is not None:
        require(isinstance(selection, dict) and selection.get("id") in identities
                and text(selection.get("reason")), "UNEXPLAINED_SELECTION")
    target = selection["id"] if selection else candidates[0]["id"]
    require(brief and brief["id"] == target and action in brief["allowed"], "CONTEXT_REQUIRED")
    facts = brief["facts"]
    material = [row for row in candidates if row["ref"] not in {fact["ref"] for fact in facts}]
    missing = [[fact["ref"], key] for fact in facts for key in fact["missing"]]
    claims = [claim for fact in facts for claim in fact["claims"]]
    return dict(base, decision="answer", id=target, scope=brief["scope"], purpose=brief["purpose"],
                selection=selection, facts=facts, material=material, missing=missing, claims=claims,
                delivery="unverified" if missing or not facts or not any(r["evidence"] for r in facts)
                else "inspect_proofs", allowed=brief["allowed"][action], reasons=brief["reasons"],
                expand=["effective", target, "--expect", brief["version"]]
                + (["--scope", brief["scope"]] if text(brief["scope"]) else [])
                + (["--ref", brief["expand"]["git_ref"]] if brief["expand"]["git_ref"] else []))


def valid(expected, answer):
    """Compare only the structured receipt. Natural-language quality needs separate review."""
    if not isinstance(answer, dict) or not isinstance(expected, dict):
        return False
    return canonical(expected) == canonical(answer)
