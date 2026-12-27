"""Run exactly one immutable check. No staging, local database, network or checkout."""
import argparse
import os
import re
import sys

from .analysis import require
from .codec import canonical, digest, fields, text
from .errors import LoreactorError
from .identity import repository_id
from .snapshot import git, pin
from .tree_check import RULE as TREE_RULE, INTAKE, committed, _watch

SCHEMA = "ci/1"
DEFAULT = "loreactor"
EXIT = {"passed": 0, "failed": 1, "unavailable": 2}


def object_id(value):
    return text(value) and bool(re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?",value))


def policy(*, base=None, watch=()):
    require(base is None or object_id(base),"PINNED_INPUT_REQUIRED")
    require(isinstance(watch, (list,tuple)),"INVALID_WATCH")
    return dict(schema=SCHEMA,tree=TREE_RULE,intake=INTAKE,base=base,watch=_watch(list(watch)))


def _identity(repository, name):
    # A public repository key, never a remote URL, local path or credential.
    for label in (repository,name):
        require(text(label) and len(label)<=256 and label==label.strip()
                and all(c.isalnum() or c in "._/ -@" for c in label)
                and not label.startswith(("-","/")) and ".." not in label.split("/"),
                "INVALID_CHECK_IDENTITY")


def _replay(repository, name, commit, rules):
    result = ["python3","-P","-B","-S","-m","loreactor.ci","--repository",repository,
              "--commit",commit,"--name",name]
    if rules["base"]:
        result.extend(["--base",rules["base"]])
    for path in rules["watch"]:
        result.append("--watch="+path)
    return result


def _checked(tree, watch, tree_rule=TREE_RULE):
    require(fields(tree,("tree","rule","parents","watch","project","base","operations","passed","problems"))
            and object_id(tree["tree"]) and tree["rule"]==tree_rule and tree["watch"]==watch
            and isinstance(tree["parents"],list) and all(map(object_id,tree["parents"]))
            and (tree["project"] is None or text(tree["project"]))
            and (tree["base"] is None or object_id(tree["base"]))
            and type(tree["operations"]) is int and tree["operations"]>=0
            and isinstance(tree["problems"],list) and all(isinstance(p,dict) and text(p.get("code"))
                                                          for p in tree["problems"])
            and tree["passed"] is (not tree["problems"]),"MISSING_TREE_RESULT")


_UNAVAILABLE = {"GIT_READ_FAILED","BLOB_UNAVAILABLE","REF_NOT_FOUND","SHALLOW_HISTORY",
                "CHECK_INDETERMINATE","BYPASS_PROOF_UNAVAILABLE","INVALID_TREE_INPUT"}


def _consistent(binding, tree):
    commit,project,rules = binding["commit"],binding["project"],binding["policy"]
    ids = [tree["tree"], *tree["parents"]]
    if tree["base"]:
        ids.append(tree["base"])
    return (text(project) and (bool(re.fullmatch("[0-9a-f]{64}",project)) if tree["project"] is None
            else tree["project"]==project and bool(re.fullmatch("[0-9a-f]{32}",project)))
            and all(len(k)==len(commit) for k in ids) and commit not in tree["parents"]
            and (not rules["base"] or bool(tree["parents"] and tree["base"]))
            and not any(p["code"] in _UNAVAILABLE for p in tree["problems"]))


def _report(binding, status, problems, tree=None):
    data = dict(binding, status=status, problems=problems, tree_check=tree)
    return dict(data, digest=digest(data))


def check_commit(repo, *, repository, commit, name=DEFAULT, base=None, watch=()):
    """Use event identity supplied by the project, plus a separately observed Git identity."""
    binding = dict(schema=SCHEMA,scope="*",repository=None,project=None,commit=None,
                   name=None,rule=None,policy=None,reproduce=[])
    try:
        _identity(repository,name)
        binding.update(repository=repository,name=name)
        require(object_id(commit),"PINNED_INPUT_REQUIRED")
        binding["commit"] = commit
        rules = policy(base=base,watch=watch)
        binding.update(policy=rules,rule=digest(rules),reproduce=_replay(repository,name,commit,rules))
        require(pin(commit,repo)==commit,"PINNED_INPUT_REQUIRED")
        require(git(repo,"rev-parse","--is-shallow-repository").strip()==b"false","SHALLOW_HISTORY")
        binding["project"] = repository_id(repo,commit)
        tree = committed(repo,commit,base=base,watch=watch)
        require(not tree.get("pending_updates"),"UPDATE_REVIEW_REQUIRED",
                paths=tree.get("pending_updates",[]))
        _checked(tree,rules["watch"])
        require(tree["tree"]==git(repo,"rev-parse",commit+"^{tree}").decode().strip(),"TREE_MISMATCH")
        if any(p["code"] in _UNAVAILABLE for p in tree["problems"]):
            return _report(binding,"unavailable",tree["problems"])
        require(_consistent(binding,tree),"INCONSISTENT_TREE_RESULT")
        if tree["passed"]:
            require(tree["project"] or tree["operations"],"PROJECT_NOT_INITIALIZED")
        return _report(binding,"passed" if tree["passed"] else "failed",tree["problems"],tree)
    except LoreactorError as exc:
        fault = exc.as_dict()
    except Exception as exc:
        # The command is a trust boundary. Do not expose raw OS errors, paths or source bytes.
        fault = dict(code="CHECK_EXECUTION_FAILED",reason=type(exc).__name__)
    return _report(binding,"unavailable",[dict(fault,scope="*")])


def valid(report, *, historical=False):
    """Verify the current contract. Only archive readers may request the frozen M4 contract."""
    try:
        if not fields(report,("schema","scope","repository","project","commit","name","policy","rule",
                              "reproduce","status","problems","tree_check","digest")):
            return False
        _identity(report["repository"],report["name"])
        rules = report["policy"]
        expected = policy(base=rules["base"], watch=rules["watch"])
        if historical:
            expected.update(schema="ci/1", tree="tree-check/2", intake="check/3")
        if (report["schema"]!=expected["schema"] or report["scope"]!="*" or not object_id(report["commit"])
                or rules!=expected or report["rule"]!=digest(rules)
                or report["reproduce"]!=_replay(report["repository"],report["name"],report["commit"],rules)
                or report["digest"]!=digest({k:v for k,v in report.items() if k!="digest"})):
            return False
        tree = report["tree_check"]
        if report["status"]=="unavailable":
            return tree is None and isinstance(report["problems"],list) and bool(report["problems"]) and all(
                isinstance(p,dict) and text(p.get("code")) for p in report["problems"])
        _checked(tree,rules["watch"],expected["tree"])
        return (_consistent(report,tree)
                and (not tree["passed"] or bool(tree["operations"] or tree["project"]))
                and report["status"]==("passed" if tree["passed"] else "failed")
                and report["problems"]==tree["problems"])
    except (KeyError,TypeError,ValueError,AttributeError,RecursionError,LoreactorError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--commit",required=True)
    parser.add_argument("--repository",required=True)
    parser.add_argument("--name",default=DEFAULT)
    parser.add_argument("--base")
    parser.add_argument("--watch",action="append",default=[])
    # A partial clone must not fetch on demand or populate the object database.
    os.environ.update(GIT_NO_LAZY_FETCH="1",GIT_ALLOW_PROTOCOL="",GIT_OPTIONAL_LOCKS="0")
    result = check_commit(".",**vars(parser.parse_args()))
    sys.stdout.buffer.write(canonical(result)+b"\n")
    return EXIT[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
