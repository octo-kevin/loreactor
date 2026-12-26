"""Command-line entry point. Emit one JSON document per invocation."""

import argparse
import json
import sqlite3
import sys

from .codec import loads
from .errors import LoreactorError
from .extract import extract
from .snapshot import Snapshot
from .timeline import timeline
from .journal import Journal


def main():
    cli = argparse.ArgumentParser(prog="loreactor")
    commands = cli.add_subparsers(required=True)
    scan = commands.add_parser("scan", help="list files in a committed snapshot")
    scan.add_argument("--ref", required=True)
    scan.set_defaults(run=lambda args: Snapshot.scan(args.ref).as_dict())

    check = commands.add_parser("extract", help="validate one Agent extraction from stdin")
    check.set_defaults(run=lambda args: extract(loads(sys.stdin.buffer.read())))

    history = commands.add_parser("timeline", help="list first-parent changes at a fixed tip")
    history.add_argument("--ref", required=True)
    history.set_defaults(run=lambda args: timeline(args.ref))

    add = commands.add_parser("append", help="append one local operation from stdin")
    add.set_defaults(run=lambda args: Journal().record(loads(sys.stdin.buffer.read())))

    query = commands.add_parser("journal", help="list local operations")
    query.add_argument("--pending", action="store_true", help="only unexported operations")
    query.set_defaults(run=lambda args: {"operations": Journal().pending() if args.pending
                                          else Journal().all()})

    args = cli.parse_args()
    try:
        result = args.run(args)
    except LoreactorError as error:
        print(json.dumps(error.as_dict()), file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as error:
        print(json.dumps({"code": "STORAGE_ERROR", "reason": type(error).__name__}), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
