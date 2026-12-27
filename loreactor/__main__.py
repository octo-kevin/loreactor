"""Command-line entry point. Emit one JSON document per invocation."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

from .codec import loads
from .query_cli import install as install_queries
from .work_cli import install as install_work
from .team_view import install as install_team_view
from .ci_guide import install as install_ci_guide
from .cross import install as install_cross
from .staged import install as install_staged
from .resolution import install as install_resolution
from .merge_candidates import install as install_merge_candidates
from .three_way import install as install_three_way
from .legacy import install as install_legacy
from .project import install as install_project
from .errors import LoreactorError
from .extract import extract
from .snapshot import Snapshot
from .fragments import inventory
from .analysis import analyze
from . import coverage_gate, findings, semantic
from .coverage_history import command as track_history
from .lineage import history as fragment_history
from .timeline import timeline
from .journal import Journal
from .batches import export
from .restore import inspect_ref, restore_ref
from .replay import replay, RULE as REPLAY_RULE
from .baseline import baseline
from .compare import compare
from .review import begin, read_local, select_review, submit
from .check import check as check_intake
from .render import render


def main():
    cli = argparse.ArgumentParser(prog="loreactor")
    commands = cli.add_subparsers(required=True)
    install_queries(commands)
    install_work(commands)
    install_team_view(commands)
    install_ci_guide(commands)
    install_cross(commands)
    install_staged(commands)
    install_resolution(commands)
    install_merge_candidates(commands)
    install_three_way(commands)
    install_legacy(commands)
    install_project(commands)
    scan = commands.add_parser("scan", help="list files in a committed snapshot")
    scan.add_argument("--ref", required=True)
    scan.set_defaults(run=lambda args: Snapshot.scan(args.ref).as_dict())

    pieces = commands.add_parser("fragments", help="partition an immutable source snapshot")
    pieces.add_argument("--ref", required=True)
    pieces.set_defaults(run=lambda args: inventory(args.ref))

    ancestry = commands.add_parser("lineage", help="query first-parent fragment changes")
    ancestry.add_argument("--ref", required=True)
    ancestry.add_argument("--path")
    ancestry.set_defaults(run=lambda args: {"steps": [
        {**frame, **{key: [p for p in frame[key] if not args.path or p["path"] == args.path]
                     for key in ("fragments", "removed")}}
        for frame in fragment_history(args.ref)]})

    annotations = commands.add_parser("analyze", help="check fragment annotations from stdin")
    annotations.add_argument("--ref", required=True)
    annotations.set_defaults(run=lambda args: analyze(args.ref, loads(sys.stdin.buffer.read())))

    blind = commands.add_parser("blind", help="export original sources without an inventory")
    blind.add_argument("--ref", required=True)
    blind.add_argument("--path", action="append")
    blind.set_defaults(run=lambda args: semantic.isolate(args.ref, paths=args.path))
    for name, fn in (("observe", semantic.freeze), ("semantic-review", semantic.compare)):
        action = commands.add_parser(name, help="bind independent observations or compare a sealed review")
        action.set_defaults(handler=fn, run=lambda args: semantic.command(args.handler, sys.stdin.buffer.read()))

    compare_coverage = commands.add_parser("coverage-findings", help="locate evidence and semantic gaps")
    compare_coverage.set_defaults(run=lambda args: findings.command(sys.stdin.buffer.read()))

    coverage = commands.add_parser("coverage-history", help="track coverage from stdin, by first parent")
    coverage.add_argument("--ref", required=True)
    coverage.set_defaults(run=lambda args: track_history(args.ref, sys.stdin.buffer.read()))

    check = commands.add_parser("extract", help="validate one Agent extraction from stdin")
    check.set_defaults(run=lambda args: extract(loads(sys.stdin.buffer.read())))

    history = commands.add_parser("timeline", help="list first-parent changes at a fixed tip")
    history.add_argument("--ref", required=True)
    history.set_defaults(run=lambda args: timeline(args.ref))

    add = commands.add_parser("append", help="append one local operation from stdin")
    add.set_defaults(run=lambda args: Journal().record(loads(sys.stdin.buffer.read())))

    query = commands.add_parser("journal", help="list local operations")
    subset = query.add_mutually_exclusive_group()
    subset.add_argument("--pending", dest="read", action="store_const", const=Journal.pending)
    subset.add_argument("--uncommitted", dest="read", action="store_const", const=Journal.uncommitted)
    query.set_defaults(read=Journal.all, run=lambda args: {"operations": args.read(Journal())})

    seal = commands.add_parser("export", help="seal selected operations as immutable JSONL")
    seal.add_argument("--op-id", action="append", help="repeat to select individual operations")
    seal.add_argument("--batch", help="resume or verify an existing export")
    seal.add_argument("--max-lines", type=int, default=1000)
    seal.add_argument("--max-bytes", type=int, default=1024 * 1024)
    seal.set_defaults(run=lambda args: export(Journal(), args.op_id, batch_id=args.batch,
                                              max_lines=args.max_lines, max_bytes=args.max_bytes))

    show = commands.add_parser("inspect", help="validate records in Git without opening SQLite")
    show.add_argument("--ref", required=True)
    show.set_defaults(run=lambda args: inspect_ref(args.ref))

    recover = commands.add_parser("restore", help="import all records from a fixed commit")
    recover.add_argument("--ref", required=True)
    recover.set_defaults(run=lambda args: restore_ref(args.ref))

    reconstruct = commands.add_parser("replay", help="replay visible changes into this worktree")
    reconstruct.add_argument("--ref", required=True)
    reconstruct.add_argument("--rule", default=REPLAY_RULE)
    reconstruct.add_argument("--notes", action="store_true", help="read per-commit Agent notes from stdin")
    reconstruct.set_defaults(run=lambda args: replay(
        args.ref, rule=args.rule, notes=loads(sys.stdin.buffer.read()) if args.notes else None))

    frozen = commands.add_parser("baseline", help="read a single stable-state tree independently")
    frozen.add_argument("--ref", required=True)
    frozen.add_argument("--supplements", action="store_true", help="read supplemental sources from stdin")
    frozen.set_defaults(run=lambda args: baseline(
        args.ref, supplements=loads(sys.stdin.buffer.read()) if args.supplements else ()))

    diff = commands.add_parser("compare", help="locate differences without resolving them")
    diff.add_argument("--history", type=Path, required=True)
    diff.add_argument("--baseline", type=Path, required=True)
    diff.add_argument("--explanations", type=Path)
    diff.set_defaults(run=lambda args: compare(
        loads(args.history.read_bytes()), loads(args.baseline.read_bytes()),
        explanations=loads(args.explanations.read_bytes()) if args.explanations else ()))

    reconcile = commands.add_parser("reconcile", help="record the comparison and its unresolved conflicts")
    reconcile.add_argument("--history", type=Path, required=True)
    reconcile.add_argument("--baseline", type=Path, required=True)
    reconcile.add_argument("--explanations", type=Path)
    reconcile.set_defaults(run=lambda args: {"review": begin(
        Journal(), loads(args.history.read_bytes()), loads(args.baseline.read_bytes()),
        explanations=loads(args.explanations.read_bytes()) if args.explanations else ())})

    for name in ("decide", "recheck"):
        action = commands.add_parser(name, help="append a documented review action from stdin")
        action.set_defaults(action=name, run=lambda args: submit(Journal(), args.action,
                                                                  loads(sys.stdin.buffer.read())))
    review = commands.add_parser("review", help="show approved content and pending decisions")
    review.add_argument("--id")
    review.set_defaults(run=lambda args: select_review(read_local(), args.id))

    seal_review = commands.add_parser("coverage-attach", help="record scoped coverage and conflicts")
    seal_review.set_defaults(run=lambda args: coverage_gate.command(Journal(), sys.stdin.buffer.read()))

    gate = commands.add_parser("check", help="verify a proposed or committed intake without writing")
    target = gate.add_mutually_exclusive_group(required=True)
    target.add_argument("--staged", action="store_true")
    target.add_argument("--ref")
    gate.add_argument("--batch", action="append", help="select a sealed local batch for staging")
    gate.add_argument("--legacy", action="store_true", help="reproduce historical check/2 only")
    gate.set_defaults(run=lambda args: check_intake(ref=args.ref, staged=args.staged,
                                                    batches=args.batch, legacy=args.legacy))

    view = commands.add_parser("render", help="write checked Markdown to a dedicated output directory")
    source = view.add_mutually_exclusive_group(required=True)
    source.add_argument("--ref")
    source.add_argument("--staged", action="store_true")
    view.add_argument("--output", type=Path, required=True)
    view.add_argument("--checked", type=Path, help="require the supplied check result to match")
    view.set_defaults(run=lambda args: render(
        args.output, ref=args.ref, staged=args.staged,
        checked=loads(args.checked.read_bytes()) if args.checked else None))

    args = cli.parse_args()
    try:
        result = args.run(args)
    except LoreactorError as error:
        print(json.dumps(error.as_dict()), file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as error:
        print(json.dumps({"code": "STORAGE_ERROR", "reason": type(error).__name__}), file=sys.stderr)
        return 1
    print(result["reading"] if getattr(args, "read", False) is True else json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
