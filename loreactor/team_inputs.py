"""Resolve one receiving history without opening a working journal or consulting old output."""
from functools import cached_property

from . import cross
from .analysis import require
from .codec import canonical, digest, text
from .context import _related
from .effective import effective, overlaps, scopes
from .eligibility import eligibility
from .errors import LoreactorError
from .merge_state import pending
from .projection import requirements
from .query_snapshot import snapshot
from .retention import _history_gaps
from .snapshot import git, pin
from .trace import catalog
from .tree_bindings import bindings


def pairs(frame, identifiers, scope):
    """Enumerate candidate-only and retired areas, without using a source section as a scope."""
    values = {}
    def add(owner, area):
        if text(owner):
            values.setdefault(owner,set()).update(scopes(area))
    for r in requirements(frame).values():
        if not r["history"] or r.get("status")=="retired":
            add(r["id"],r.get("scope"))
    for row in frame["operations"].values():
        data = row["content"]
        if row["kind"] in ("proposal","merge.case") and data.get("id")!="*":
            add(data.get("id"),data.get("scope"))
    for owner in sorted(identifiers or values):
        areas = values.get(owner,set())
        areas = (areas - {"*"}) | ({"project"} if "*" in areas else set())
        for area in sorted((areas or {"project"}) if scope=="*" else {scope}):
            if scope!="*" and areas and not identifiers and not overlaps(sorted(areas),scope):
                continue
            yield owner,area


def _state(frame, owner, area):
    state = effective(frame,owner,area)
    # The default row covers the remainder. Overrides have their own pages.
    if area=="project":
        for key in ("effective","disputes","inactive"):
            state[key] = [v for v in state[key] if v.get("area",area)==area]
        state["gaps"] = [v for v in state["gaps"] if v.get("scope") in (None,area,"*")]
    replaced = {u for r in state["effective"]+state["inactive"] for u in r.get("supersedes",[])}
    retired = sorted(r["ref"] for r in state["inactive"] if r.get("status")=="retired"
                     and r.get("area")==area and r["ref"] not in replaced)
    if retired and not state["disputes"]:
        # A tombstone must be visible, without turning the prior revision back on.
        state["gaps"] = [v for v in state["gaps"] if v["code"] not in
                         ("NO_EFFECTIVE_VALUE","INCOMPLETE_SCOPE")]
    return state,retired


def _load(repo, sha):
    frame = snapshot(repo,ref=sha)
    problems = _history_gaps(repo,sha)
    bindings(repo,frame["operations"],problems)
    for gap in frame["gaps"]:
        if gap["code"] not in ("SOURCE_CHANGED","SOURCE_MISSING"):
            problems.append(gap)
    require(not problems,"TEAM_RECORDS_INVALID",commit=sha,problems=problems)
    return frame


class Receiver:
    """All mutable gates belong to this read. Only immutable Git snapshots are reused."""
    def __init__(self, repo, ref):
        self.repo = repo
        self.root = cross.directory(repo)
        self.config = cross.config(self.root)
        require(self.config is not None,"CROSS_POLICY_REQUIRED")
        self.parent = self.config["parent"]
        self.tip = pin(self.parent,repo)
        self.commit = self.tip if ref is None else pin(ref,repo)
        require(cross._anchor(repo,self.parent,self.commit)==(self.tip,self.commit),
                "NOT_RECEIVING_COMMIT")
        self.frame = _load(repo,self.commit)
        self.nodes = catalog(self.frame)
        self.source = cross._input(self.root,self.config)
        self.cache = {}
        self.checks = []

    @cached_property
    def _tip_frame(self):
        return self.frame if self.tip==self.commit else cross.snapshot(self.repo,ref=self.tip)

    def _read_parent(self,repo,*,ref):
        require(repo==self.repo and ref==self.tip,"CHECK_INPUT_CHANGED")
        return self._tip_frame

    def verify(self):
        require(self.root==cross.directory(self.repo) and self.tip==pin(self.parent,self.repo)
                and canonical(self.config)==canonical(cross.config(self.root))
                and canonical(self.source)==canonical(cross._input(self.root,self.config)),
                "CHECK_INPUT_CHANGED")
        for spec,request,affected,expected in self.checks:
            require(cross._run(spec,request,affected,self.source)==expected,"CHECK_INPUT_CHANGED")

    def _checks(self,frame,state):
        affected = cross._dependencies(frame,state)
        checks = []
        for spec in self.config["checks"]:
            request = dict(repository=self.config["repository"],project=frame["repository"],
                           commit=frame["commit"],name=spec["name"],rule=spec["rule"])
            check = cross._run(spec,request,affected,self.source)
            checks.append(check)
            self.checks.append((spec,request,affected,check))
        return checks

    def examine(self, owner, area):
        state,retired = _state(self.frame,owner,area)
        _,impacts = _related(self.frame,state,self.nodes)
        gate = cross._guarded(self.frame,owner,area,state=state,repo=self.repo,required=True,
                              impacts=impacts,read_parent=self._read_parent)
        info = gate["cross"]
        require(info.get("tip")==self.tip and info.get("commit")==self.commit
                and info.get("config")==digest(self.config)
                and info["checks"]==self._checks(self.frame,state),"CHECK_INPUT_CHANGED")
        if not state["effective"] and not retired:
            gate["allowed"]["publish"] = False
        if retired and not state["effective"]:
            gate["allowed"].update(implement=False,accept=False)
        return state,retired,gate

    @cached_property
    def earlier(self):
        return git(self.repo,"rev-list","--first-parent","--skip=1",self.commit).decode().splitlines()

    def _prior(self, sha):
        if sha not in self.cache:
            try:
                self.cache[sha] = _load(self.repo,sha)
            except LoreactorError:
                self.cache[sha] = None
        return self.cache[sha]

    def previous(self,state,gate):
        """Only an independently verified receiving value can be displayed as held.

        Its own policy is checked under today's rules. A current veto still prevents use.
        A first-parent winner in a dispute is not necessarily the common version.
        """
        owner,area = state["id"],state["scope"]
        if any(not d.get("last") for d in state["disputes"]):
            return None
        common = {d["last"]["ref"] for d in state["disputes"]}
        unsettled = [r for r in pending(self.frame["operations"])
                     if r.get("id") in (owner,"*") and overlaps(r["scope"],area)
                     and area not in r.get("except_scopes",[])]
        blocked = {r.get("version") for r in unsettled}
        if blocked and None in blocked:
            return None
        past = self.earlier
        # A later restriction can prevent acting on a historical commit. Its
        # own, still valid contents remain readable under that restriction.
        if (self.commit!=self.tip and gate["reasons"]
                and all(r["code"]=="PARENT_RESTRICTION" for r in gate["reasons"])):
            past = [self.commit,*past]
        if blocked:
            # Do not take an already affected merge as the last good version.
            cut = max((i for i,key in enumerate(past) if key in blocked),default=-1)
            past = past[cut+1:]
        for sha in past:
            old = self.frame if sha==self.commit else self._prior(sha)
            if not old or old["repository"]!=self.frame["repository"] or old["gaps"]:
                continue
            if not old["operations"]:
                break
            prev,retired = _state(old,owner,area)
            if not (retired or prev["effective"]):
                continue
            _,impacts = _related(old,prev,catalog(old))
            stamp = eligibility(old,owner,area,state=prev,impacts=impacts)
            if not stamp["allowed"]["publish"]:
                continue
            checks = self._checks(old,prev)
            if not all(c["accepted"] for c in checks):
                continue
            # Only a checked retirement can cut off history. A different
            # target on the same page may still have an approved value.
            if retired and not prev["effective"]:
                break
            if common <= {r["ref"] for r in prev["effective"]}:
                return old,prev["effective"],checks
        return None
