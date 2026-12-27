"""One version boundary shared by the read-only query commands."""
from .lookup import lookup
from .preview import preview
from .effective import effective
from .trace import trace, diff
from .activity import activity
from .impact import impact
from .cross import guarded
from .eligibility import read_checks
from .context import context
from .query_snapshot import snapshot, describe


def command(args):
    frame=snapshot(ref=args.ref,expect=args.expect)
    frame["_root"]="."
    return args.query(frame,args)


def option(parsers,name,help_text,query):
    parser=parsers.add_parser(name,help=help_text)
    parser.add_argument("--ref",help="pin Git history and exclude local operations")
    parser.add_argument("--expect",help="refuse a different snapshot version")
    parser.set_defaults(run=command,query=query)
    return parser


def install(commands):
    query=commands.add_parser("query",help="read a pinned knowledge snapshot")
    actions=query.add_subparsers(required=True)
    option(actions,"snapshot","list operations and input gaps",lambda data,_: describe(data))
    find = option(actions, "lookup", "locate candidates without resolving them",
                  lambda data, a: lookup(data, identifier=a.id, query=a.text, tags=a.tag,
                                         source=a.source, fragment=a.fragment, line=a.line,
                                         limit=a.limit, cursor=a.cursor))
    for name in ("id", "text", "source", "fragment", "cursor"):
        find.add_argument("--" + name)
    find.add_argument("--tag", action="append", default=[])
    find.add_argument("--line", type=int)
    find.add_argument("--limit", type=int, default=30)
    view = option(actions, "preview", "show this tree's decisions, proposals and limits",
                  lambda data, a: preview(data, a.id, a.scope, policy=read_checks(a.checks)))
    view.add_argument("id")
    view.add_argument("--scope", default="*")
    view.add_argument("--checks", help="same policy input as eligibility")
    view.add_argument("--read", action="store_true", help="print the plain reading view")
    current = option(actions, "effective", "resolve confirmed rules and proof gaps",
                     lambda data, a: effective(data, a.id, a.scope))
    current.add_argument("id")
    current.add_argument("--scope", default="*")
    walk = option(actions, "trace", "expand pinned sources",
                  lambda data, a: trace(data, a.start, depth=a.depth))
    walk.add_argument("start")
    walk.add_argument("--depth", type=int, default=12)
    compare = option(actions, "diff", "compare file, fact and processing basis",
                     lambda data, a: diff(data, a.before, a.after))
    compare.add_argument("before")
    compare.add_argument("after")
    busy = option(actions, "activity", "inspect active changes and their owners",
                  lambda data, a: activity(data, a.id, a.scope))
    busy.add_argument("id")
    busy.add_argument("--scope", default="*")
    why = option(actions, "impact", "follow affected consumers",
                 lambda data, a: impact(data, a.before, a.after, scope=a.scope))
    why.add_argument("before")
    why.add_argument("after", nargs="?")
    why.add_argument("--scope", default="*")
    gate = option(actions, "eligibility", "explain restrictions and repair actions",
                  lambda data, a: guarded(data, a.id, a.scope, policy=read_checks(a.checks)))
    gate.add_argument("id")
    gate.add_argument("--scope", default="*")
    gate.add_argument("--checks", help="JSON input file, or - to read stdin")
    brief = option(actions, "context", "prepare a bounded role-specific brief",
                   lambda data, a: context(data, a.id, scope=a.scope, purpose=a.purpose,
                                           budget=a.budget, policy=read_checks(a.checks)))
    brief.add_argument("id")
    brief.add_argument("--scope", default="*")
    brief.add_argument("--purpose", choices=("plan", "analyze", "develop", "review"), default="develop")
    brief.add_argument("--budget", type=int, default=3200)
    brief.add_argument("--checks", help="same policy input as eligibility")
    brief.add_argument("--read", action="store_true", help="print the plain reading view")
