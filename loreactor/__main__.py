"""Command-line entry point. Emit one JSON document per invocation."""

import argparse
import json
import sys

from .codec import loads
from .errors import LoreactorError
from .extract import extract
from .snapshot import Snapshot
from .timeline import timeline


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

    args = cli.parse_args()
    try:
        result = args.run(args)
    except LoreactorError as error:
        print(json.dumps(error.as_dict()), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
