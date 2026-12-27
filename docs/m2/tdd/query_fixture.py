"""Minimal generic operations. Approvals here are fictional test inputs."""
from loreactor.batches import export


def save(book, op, *, kind="revision", refs=(), sources=(), change_id=None, **data):
    body=dict(id="R01",scope="project",status="confirmed")
    body.update(data)
    row=book.operation(op,kind,body,refs=refs,sources=sources,change_id=change_id)
    book.append([row])
    return row


def seal(case, book):
    manifest=export(book)
    case.git("add","--",".loreactor/records")
    return manifest
