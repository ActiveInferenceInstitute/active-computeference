"""Strict finite UTF-8 native JSON with the original bounded nesting domain."""

from ..json_codec import loads as _json_loads


def loads(payload):
    result = _json_loads(payload)
    pending = [(result, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > 64:
            raise ValueError("native JSON nesting exceeds 64 levels")
        if isinstance(value, dict):
            pending.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
    return result
