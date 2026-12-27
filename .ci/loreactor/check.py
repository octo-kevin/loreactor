import hashlib
import os


RULE = "check/3"


def tree_oid(entries, algorithm):
    """Compute Git's tree ID from stage zero entries without writing cache-tree data."""
    root = {}
    for entry in entries:
        *folders, name = os.fsencode(entry.path).split(b"/")
        parent = root
        for folder in folders:
            parent = parent.setdefault(folder, {})
        parent[name] = entry

    def subtree(items):
        blobs = []
        for name, child in items.items():
            directory = isinstance(child, dict)
            mode = b"40000" if directory else child.mode.encode("ascii")
            oid = subtree(child) if directory else bytes.fromhex(child.oid)
            blobs.append((name + (b"/" if directory else b""), mode + b" " + name + b"\0" + oid))
        body = b"".join(value for _, value in sorted(blobs))
        return hashlib.new(algorithm, b"tree %d\0" % len(body) + body).digest()

    return subtree(root).hex()
