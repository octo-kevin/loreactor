"""Inventory and read immutable Git objects without checking out their tree."""

from dataclasses import asdict, dataclass
import os
from pathlib import Path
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


@dataclass(frozen=True)
class Snapshot:
    repo: Path
    commit: str
    files: tuple[Entry, ...]

    @classmethod
    def scan(cls, ref, repo="."):
        repo = Path(repo).resolve()
        commit = pin(ref, repo)
        raw = git(repo, "ls-tree", "-rz", "--full-tree", commit)
        entries = (Entry.parse(row) for row in raw.split(b"\0") if row)
        files = sorted((item for item in entries if not item.path.startswith(".loreactor/")),
                       key=lambda item: item.path)
        return cls(repo, commit, tuple(files))

    def read(self, path, oid):
        """Only read a regular file with matching name and ID in this snapshot."""
        entry = next((row for row in self.files if row.path == path and row.oid == oid), None)
        if entry is None:
            raise LoreactorError("ENTRY_MISMATCH", path=path)
        if entry.mode not in ("100644", "100755"):
            raise LoreactorError("NOT_REGULAR", path=path)
        return git(self.repo, "cat-file", "blob", entry.oid, error="BLOB_UNAVAILABLE")

    def as_dict(self):
        return {"commit": self.commit, "files": [asdict(row) for row in self.files]}
