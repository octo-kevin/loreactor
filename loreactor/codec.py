"""Strict JSON at the CLI boundary and stable bytes for recorded values."""

import hashlib
import json

from .errors import LoreactorError


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      allow_nan=False, separators=(",", ":")).encode("ascii")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def loads(raw):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise LoreactorError("INVALID_JSON")
        return data

    def finite(value):
        raise LoreactorError("INVALID_JSON")

    try:
        value = json.loads(raw, object_pairs_hook=unique, parse_constant=finite)
        canonical(value)  # Also reject numeric overflow, e.g. 1e500.
        return value
    except (ValueError, RecursionError) as exc:
        raise LoreactorError("INVALID_JSON") from exc


def text(value):
    return isinstance(value, str) and bool(value.strip())


def fields(value, required, optional=()):
    return (isinstance(value, dict) and set(required) <= value.keys()
            and value.keys() <= set(required).union(optional))
