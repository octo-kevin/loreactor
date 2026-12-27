"""Export a read-only, revision-only subset of a single accepted loreactor.ci tree.

Usage: python3 -P -S -B source_subset.py /path/to/loreactor-m4 /new/output/tool
The source is read with Git plumbing. Never import or execute source during export.
Only <output>/loreactor/*.py is eligible for the isolated test branch.
"""
import argparse
import ast
import builtins
import symtable
from hashlib import sha256
import os
from pathlib import Path
import subprocess

PIN = "e32b9e2f6584b24ac56d8b227df05c7ef53989595d3760f505bad7f9e2b52c5d"

# Every item is a top-level definition from PIN. Imports are reduced by actual use.
# A colon means the complete file is part of the read-only call graph.
KEEP = {
    "__init__": ":",
    "analysis": "require names",
    "batches": "SCHEMA prefix",
    "check": "RULE tree_oid",
    "ci": "SCHEMA DEFAULT EXIT object_id policy _identity _replay _checked _UNAVAILABLE "
          "_consistent _report check_commit main",
    "codec": ":",
    "effective": ":",
    "errors": ":",
    "fragments": "RULE HEAD ITEM FENCE SEPARATOR SLOTS _header markdown spans partition",
    "identity": "PROJECT FORMAT decode_marker marker repository_id",
    "journal": "_REQUIRED _OPTIONAL identifier validate",
    "legacy": "_files _pairs _info _parts _anchors _outstanding _evidence compare_entries",
    "legacy_links": "RULE identity proposal_uses reviews unresolved",
    "lineage": "_revision _groups _pairs advance",
    "merge_candidates": "registered material_findings",
    "projection": "requirements cleaned_drafts attachments",
    "restore": "DIRECTORY manifest read_part",
    "snapshot": "git pin Entry",
    "tree_check": "RULE _tree _parents _watch _prior_objects _read _actions _reference "
                  "_materials _guard evaluate committed",
    "tree_records": ":",
}

# Restrict the inputs before any omitted general-purpose checks can be reached.
# Decisions, merges, links, historical authority, review, evidence and source
# registrations cannot occur in this profile. Values, operation IDs, lineage,
# watched content, repository identity and outcomes are never fixtures here.
PROFILE = '''    # Isolated CI profile. Reject anything needing the full checker.
    require(base is None and watch == ["docs"], "UNSUPPORTED_CHECK_POLICY")
    for row in rows.values():
        body = row["content"]
        require(row["kind"] == "revision" and not row["refs"] and not row["sources"]
                and set(body) == {"id", "scope", "target", "status", "rules", "supersedes"}
                and body["status"] == "confirmed" and text(body["id"]) and text(body["scope"])
                and text(body["target"]) and names(body["rules"]) and body["rules"]
                and names(body["supersedes"]), "UNSUPPORTED_CHECK_RECORD")
    checked, before = None, base'''

# Inclusive original source lines in PIN. Replacements are restricted to the
# input boundary and to branches ruled out above. Retain the full dispute and
# fragment algorithms, validation, Git object checks and CI reporting code.
EDITS = {
    "identity": [(56,58,'    raise LoreactorError("PINNED_INPUT_REQUIRED")')],
    "tree_check": [
        (140,141,""),     # no merge cases or legacy reviews
        (151,156,""), (165,176,""),
        (201,201,'    require(before is None, "UNSUPPORTED_CHECK_POLICY")\n    prior = []'),
        (204,206,""),     # no intake baseline
        (249,256,PROFILE),
        (258,259,""),     # no producer-specific bindings or reviews
    ],
    "projection": [(14,17,""),(19,22,""),(26,27,""),(30,34,"")],
    "legacy": [
        # No prior entries and no source links means no reverse-impact seeds.
        (180,187,'    require(not old and before is None, "UNSUPPORTED_CHECK_POLICY")'),
        (197,203,'        require(a is None and not origins, "UNSUPPORTED_MATERIAL_CHANGE")\n        basis = set()'),
        (208,208,'                    affected=[])'),
    ],
}

def source(repo,module):
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0")
    return subprocess.check_output(
        ["git","--no-replace-objects","-C",str(repo),"cat-file","blob",
         f"{PIN}:loreactor/{module}.py"],env=env).decode("utf-8")

def render(repo,module,names):
    text = source(repo,module)
    if names == ":":
        return text
    lines = text.splitlines(keepends=True)
    for start,end,replacement in reversed(EDITS.get(module,())):
        lines[start-1:end] = [replacement+"\n"] if replacement else []
    code = "".join(lines)
    lines = code.splitlines(keepends=True)
    body = ast.parse(code).body
    selected = []
    remaining = set(names.split())
    for node in body:
        if isinstance(node, (ast.FunctionDef,ast.ClassDef)):
            name = node.name
        elif isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name):
            name = node.targets[0].id
        elif module == "ci" and isinstance(node,ast.If):
            selected.append(node)
            continue
        else:
            continue
        if name in remaining:
            selected.append(node)
            remaining.remove(name)
    if remaining:
        raise ValueError((module,remaining))
    used = {n.id for root in selected for n in ast.walk(root)
            if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
    header = [ast.get_source_segment(code,body[0])] if module=="ci" else []
    for node in body:
        if isinstance(node,(ast.Import,ast.ImportFrom)):
            node.names = [n for n in node.names if (n.asname or n.name) in used]
            if node.names:
                header.append(ast.unparse(node))
    result = "\n".join(header)
    previous = None
    for node in selected:
        first = min([node.lineno]+[dec.lineno for dec in getattr(node,"decorator_list",())])
        if result:
            result += "\n" if isinstance(previous,ast.Assign) and isinstance(node,ast.Assign) else "\n\n\n"
        result += "".join(lines[first-1:node.end_lineno]).rstrip()
        previous = node
    return result+"\n"

def references(node):
    for sym in node.get_symbols():
        if sym.is_referenced() and sym.is_global():
            yield sym.get_name()
    for sub in node.get_children():
        yield from references(sub)

def build(repo,out):
    files = {module:render(repo,module,names) for module,names in KEEP.items()}
    for module,code in files.items():
        compile(code,module,"exec")
        symbols = symtable.symtable(code,module,"exec")
        missing = set(references(symbols)) - set(dir(builtins)) - set(symbols.get_identifiers())
        if missing:
            raise ValueError((module,sorted(missing)))
        for node in ast.walk(ast.parse(code)):
            if isinstance(node,ast.ImportFrom) and node.level and node.module not in files:
                raise ValueError((module,node.module))
    pkg = out / "loreactor"
    pkg.mkdir(parents=True,exist_ok=False)
    digest = sha256()
    for module,code in sorted(files.items()):
        data=code.encode("utf-8")
        (pkg/(module+".py")).write_bytes(data)
        digest.update(module.encode("ascii")+b"\0"+data+b"\0")
    print(len(files),"modules",sum(len(t.encode("utf-8")) for t in files.values()),"bytes",digest.hexdigest())

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo",type=Path)
    p.add_argument("out",type=Path)
    opts=p.parse_args()
    build(opts.repo,opts.out)
