"""One version boundary shared by the read-only query commands."""
from .query_snapshot import snapshot, describe


def command(args):
    frame=snapshot(ref=args.ref,expect=args.expect)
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
