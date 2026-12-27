"""Verify the M2 release inputs. Only sample() rebuilds a disposable local journal."""
import argparse
import shlex
from hashlib import sha256
from pathlib import Path

from .analysis import names, require
from .check import RULE as CHECK
from .codec import fields, loads
from .context import context
from .query_snapshot import RULE, snapshot
from .restore import restore_ref
from .trace import trace

INPUTS = ("M2-01", "M2-08", "M2-09")
SKILL = "skills/loreactor-query/SKILL.md"


def _commands(commands):
    """Parse the manifest without dispatching any command or consulting the target."""
    from .query_cli import install
    class Reader(argparse.ArgumentParser):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, add_help=False, allow_abbrev=False, **kwargs)

        def error(self, message):
            raise ValueError(message)

    parser = Reader()
    install(parser.add_subparsers(required=True))
    for line in commands:
        if line == "restore --ref HEAD":
            continue
        try:
            args = shlex.split(line)
            if not args or any(v in ("--help","-h") for v in args):
                return False
            parser.parse_args(args)
        except (SystemExit, ValueError):
            return False
    return True


def verify(packet, root):
    """Require exact input bytes as well as non-empty, opposing control cases."""
    root = Path(root)
    m2 = root / "docs/m2"
    fixed = loads((root / "docs/m1/evidence/coverage-trial.json").read_bytes())["fixed"]
    expected = {key: sha256((m2 / "reports" / (key+".json")).read_bytes()).hexdigest()
                for key in INPUTS}
    require(isinstance(packet, dict) and packet.get("commit") == fixed["commit"]
            and packet.get("snapshot_rule") == RULE and packet.get("check_rule") == CHECK == fixed["rule"]
            and packet.get("reports") == expected and packet.get("skill") == dict(
                path=SKILL, sha256=sha256((root / SKILL).read_bytes()).hexdigest()), "INVALID_HANDOFF")
    examples = packet.get("examples")
    commands = packet.get("commands")
    require(fields(examples, ("allowed", "blocked"))
            and examples["allowed"] == dict(required={}, results=[])
            and examples["blocked"] == dict(required={"ci": "gate/1"}, results=[])
            and names(commands) and "restore --ref HEAD" in commands and _commands(commands)
            and all(any(c.split()[:2] == ["query", key] for c in commands)
                    for key in ("snapshot", "context", "lookup", "activity", "trace", "diff",
                                "impact", "eligibility")), "INVALID_HANDOFF")
    return dict(commit=packet["commit"], reports=expected)


def sample(repo, policy=None):
    """Exercise the public interfaces on a copy, leaving its tracked files alone."""
    first = restore_ref("HEAD", repo)
    second = restore_ref(first["commit"], repo)
    frame = snapshot(repo)
    require(first["commit"] == frame["commit"] and not second["imported"], "RESTORE_CHANGED")
    r4 = context(frame, "R04", purpose="analyze", policy=policy)
    r7 = context(frame, "R07", purpose="review", policy=policy)
    require(r4["facts"] and r7["facts"], "NO_EFFECTIVE_VALUE")
    ref = r4["facts"][0]["ref"]
    path = trace(frame, ref, repo=repo, depth=0)
    sources = path["nodes"][ref]["originals"]
    require(not path["breaks"] and sources and "text" in sources[0], "MISSING_ORIGINAL")
    return dict(restored=first["imported"], second_import=second["imported"], version=frame["version"],
                commit=frame["commit"], original=sources[0]["text"], facts=r4["facts"],
                preview_candidates=r7["pending_total"], preview_rules=[r["rules"] for r in r7["facts"]],
                review=[r["path"] for r in r4["review"]], allowed=r4["allowed"],
                reasons=r4["reasons"], chars=r4["chars"])
