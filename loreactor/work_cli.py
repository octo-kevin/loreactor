"""Register narrow worktree operations with JSON input on stdin."""
import sys

from .analysis import require
from .codec import fields, loads
from .materials import collect, learn, materials
from .proposal import propose, change, clarify
from .revision import decide
from .recheck import assess, resolve, rechecks
from .planning import plan, review_plan, plan_query
from .specification import spec, lint_spec, attach, artifacts
from .mandate import grant, revoke, check_mandate, record_review, mandate_query
from .delivery import handoff
from .gate import prepare, observe, submit, gate
from .outcomes import criterion, outcome, outcomes
from .issues import issue, issues
from .retention import retention, cleanup
from .workflow import audit, review_path, package
from .workspace import Workspace, get, save, resume
from .update_review import review_update


def _get(work, data):
    require(fields(data, ("op",), ("expect",)), "INVALID_REQUEST")
    return get(work.frame(data.get("expect")), data["op"])


def _seal(work, data):
    require(not data, "INVALID_REQUEST")
    return work.seal()


ACTIONS = {"save": save, "resume": resume, "get": _get, "seal": _seal}

ACTIONS.update({"collect": collect, "learn": learn, "materials": materials,
                "review-update": review_update})

ACTIONS.update({"propose": propose, "change": change, "clarify": clarify})

ACTIONS.update({"decide": decide})

ACTIONS.update({"assess": assess, "resolve": resolve, "rechecks": rechecks})

ACTIONS.update({"plan": plan, "plan-review": review_plan, "plan-status": plan_query})

ACTIONS.update({"spec": spec, "lint-spec": lint_spec, "attach": attach, "artifacts": artifacts})

ACTIONS.update({"mandate": grant, "mandate-revoke": revoke, "mandate-check": check_mandate, "mandate-review": record_review, "mandate-status": mandate_query})

ACTIONS.update({"handoff": handoff, "prepare": prepare, "observe": observe, "report": submit, "gate": gate})

ACTIONS.update({"criterion": criterion, "outcome": outcome, "outcomes": outcomes})

ACTIONS.update({"issue": issue, "issues": issues})

ACTIONS.update({"retention": retention, "cleanup": cleanup})

ACTIONS.update({"audit": audit, "review-path": review_path, "package": package})


def command(args):
    data = loads(sys.stdin.buffer.read() or b"{}")
    require(isinstance(data, dict), "INVALID_REQUEST")
    check = args.action in ("resume","plan-status","prepare","observe","report","outcome","gate","audit")
    return ACTIONS[args.action](Workspace(defer=check), data)


def install(commands):
    parser = commands.add_parser("work", help="single-worktree commands, JSON object on stdin")
    parser.add_argument("action", choices=sorted(ACTIONS))
    parser.set_defaults(run=command)
