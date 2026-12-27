from .codec import text
from .errors import LoreactorError


def require(ok, code="INVALID_ANALYSIS", **details):
    if not ok:
        raise LoreactorError(code, **details)


def names(values):
    return isinstance(values, list) and all(map(text, values)) and len(values) == len(set(values))
