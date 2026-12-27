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
from .workspace import Workspace, get, save, resume


def _get(work, data):
    require(fields(data, ("op",), ("expect",)), "INVALID_REQUEST")
    return get(work.frame(data.get("expect")), data["op"])


def _seal(work, data):
    require(not data, "INVALID_REQUEST")
    return work.seal()


ACTIONS = {"save": save, "resume": resume, "get": _get, "seal": _seal}

ACTIONS.update({"collect": collect, "learn": learn, "materials": materials})

ACTIONS.update({"propose": propose, "change": change, "clarify": clarify})

ACTIONS.update({"decide": decide})

ACTIONS.update({"assess": assess, "resolve": resolve, "rechecks": rechecks})

ACTIONS.update({"plan": plan, "plan-review": review_plan, "plan-status": plan_query})

ACTIONS.update({"spec": spec, "lint-spec": lint_spec, "attach": attach, "artifacts": artifacts})


def command(args):
    data = loads(sys.stdin.buffer.read() or b"{}")
    require(isinstance(data, dict), "INVALID_REQUEST")
    return ACTIONS[args.action](Workspace(), data)


def install(commands):
    parser = commands.add_parser("work", help="single-worktree commands, JSON object on stdin")
    parser.add_argument("action", choices=sorted(ACTIONS))
    parser.set_defaults(run=command)
