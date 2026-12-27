"""Check the M3 single-worktree package without invoking any project command."""
from pathlib import Path

from .codec import fields, loads, text
from .errors import LoreactorError


_WORK = """resume save get seal collect learn materials propose change clarify decide
assess resolve rechecks plan plan-review plan-status spec lint-spec attach artifacts
mandate mandate-check mandate-review mandate-status mandate-revoke handoff prepare
observe report gate criterion outcome outcomes issue issues retention cleanup audit review-path package"""
_QUERY = "snapshot lookup effective trace diff activity impact eligibility context preview"
_COMMANDS = {name: prefix + name for prefix, names in (
    ("", "scan fragments extract inspect restore journal export check"),
    ("query ", _QUERY), ("work ", _WORK)) for name in names.split()}
_SKILLS = {name: f"skills/loreactor-{name}/SKILL.md"
           for name in ("collect", "extract", "review", "propose", "query", "plan", "sdd")}
_GUIDES = dict(records="docs/m1/cli.md", reports="docs/m1/README.md",
               extraction="skills/loreactor-extract/references/format.md",
               analysis="skills/loreactor-extract/references/analysis.md",
               queries="docs/m2/query.md", workflow="docs/m3/work.md")
_LIMITS = dict(scope="single_worktree", history="complete_git", identity="trusted_git",
               checks="caller_supplied", delegation="separate_grant", final="pending_user",
               merge="out_of_scope")
_RECOVERY = dict(commit="26e22ec186f8f8fdef53ec6d03c11f747596f23a6f7b1e2f1a7714ad7a44fcab",
                 restore="restore --ref HEAD", audit=dict(plan="M3-plan", task="M3-13"),
                 context="query context R07 --scope M3-technical --purpose review",
                 preview="query preview R07 --scope M3-technical",
                 policy=dict(required={}, results=[]))
_PRACTICE = "docs/m3/practice.json"


def _read(root, relative):
    """Only called with package constants. Reject symlinks at every path component."""
    path = Path(root).absolute() / relative
    if path.resolve(strict=True) != path or not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def _practice(raw):
    # A complete request for a fictitious plan. The caller supplies the current expect.
    common = dict(plan="practice-unapproved", task="PRACTICE-01", at="2026-12-27T00:00:00Z")
    zero = "0" * 64
    return loads(raw) == dict(
        intent=dict(common, mandate="practice-no-grant", batch="practice", actor="practice-agent",
                    action="technical_review", role="delegated_agent", plan_version=zero,
                    task_version=zero, spec=zero),
        prepare=dict(common, op="practice-prepare", path="docs/m3/practice/PRACTICE-01.md"))


def _issues(items):
    tasks = (3, 4, 5, 6, 8, 9, 10, 13, 14, 14)
    if not isinstance(items, dict) or len(items) != len(tasks):
        return False
    for index, task in enumerate(tasks, 1):
        item = items.get(f"M3-I{index:02d}")
        if not (fields(item, ("owner", "task", "impact", "next"))
                and item["owner"] == ("M2" if index == 8 else "M3")
                and item["task"] == f"M3-{task:02d}"
                and text(item["impact"]) and text(item["next"])):
            return False
    return True


def _skill(raw, name):
    header, closing, body = raw.partition("\n---\n")
    return (header.startswith(f"---\nname: loreactor-{name}\ndescription: ")
            and text(header.split("description: ",1)[1]) and bool(closing) and _body(body))


def _body(raw):
    return any(line.strip() and not line.lstrip().startswith(("#","<!--","```"))
               for line in raw.splitlines())


def _guide(raw):
    return raw.startswith("# ") and _body(raw)


def inventory(manifest, root):
    """Return missing or invalid sections. A clean inventory grants no authority."""
    if not isinstance(manifest, dict):
        return ["manifest"]
    checks = {
        "commands": lambda value: value == _COMMANDS,
        "skills": lambda value: value == _SKILLS and all(
            _skill(_read(root, path),name)
            for name, path in _SKILLS.items()),
        "guides": lambda value: value == _GUIDES and all(
            _guide(_read(root, path)) for path in _GUIDES.values()),
        "limits": lambda value: value == _LIMITS,
        "issues": _issues,
        "recovery": lambda value: value == _RECOVERY,
        "practice": lambda value: value == _PRACTICE and _practice(_read(root, _PRACTICE)),
    }
    gaps = ["manifest"] if manifest.keys() - checks.keys() else []
    for key, check in checks.items():
        try:
            if check(manifest.get(key)):
                continue
        except (OSError, ValueError, RuntimeError, LoreactorError):
            pass
        gaps.append(key)
    return gaps
