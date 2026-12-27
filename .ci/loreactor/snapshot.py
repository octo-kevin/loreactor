from dataclasses import dataclass
import os
import subprocess
from .errors import LoreactorError


def git(repo, *args, error="GIT_READ_FAILED"):
    result = subprocess.run(
        ["git", "--no-replace-objects", *args], cwd=repo,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if result.returncode:
        raise LoreactorError(error)
    return result.stdout


def pin(ref, repo="."):
    return git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}",
               error="REF_NOT_FOUND").decode("ascii").strip()


@dataclass(frozen=True)
class Entry:
    path: str
    oid: str
    mode: str

    @classmethod
    def parse(cls, raw):
        meta, name = raw.split(b"\t", 1)
        mode, _, oid = meta.decode("ascii").split()
        return cls(os.fsdecode(name), oid, mode)
