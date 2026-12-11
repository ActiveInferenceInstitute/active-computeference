"""One canonical JSON encoding and an unambiguous finite UTF-8 decoder.

The encoder deliberately retains the original Store byte representation. The
decoder rejects ambiguous keys and numeric tokens that cannot retain a finite,
nonzero floating value; integers keep Python's exact integer semantics.
"""

from __future__ import annotations

import hashlib
import json
import math
from itertools import chain


def canonical(value) -> bytes:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    # dumps has already checked for cycles. Its ASCII escape keeps old bytes
    # for valid text, including supplementary characters encoded as a pair.
    if b"\\ud" in encoded:
        _check_unicode_scalars(value)
    return encoded


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _pairs(values):
    result = {}
    for key, value in values:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _constant(value):
    raise ValueError("nonfinite JSON constant is forbidden")


def _float(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("JSON number exceeds the finite floating range")
    mantissa = token.lower().split("e", 1)[0]
    if value == 0 and any(character in "123456789" for character in mantissa):
        raise ValueError("nonzero JSON number underflows the floating range")
    return value


def _check_unicode_scalars(value):
    """Reject escaped lone surrogates in all decoded strings, including keys."""
    pending = [iter((value,))]
    while pending:
        for item in pending[-1]:
            if isinstance(item, str):
                if not item.isascii():
                    try:
                        item.encode("utf-8", errors="strict")
                    except UnicodeEncodeError:
                        raise ValueError("JSON string contains an unpaired surrogate") from None
            elif isinstance(item, (list, tuple)):
                pending.append(iter(item))
                break
            elif isinstance(item, dict):
                pending.append(chain.from_iterable(item.items()))
                break
        else:
            pending.pop()


def loads(payload: str | bytes | bytearray):
    """Decode UTF-8 JSON with scalar text, unique keys and finite retained numbers."""
    if isinstance(payload, (bytes, bytearray)):
        payload = bytes(payload).decode("utf-8", errors="strict")
    elif isinstance(payload, str):
        payload.encode("utf-8", errors="strict")
    else:
        raise TypeError("JSON input must be UTF-8 bytes or text")
    try:
        result = json.loads(payload, object_pairs_hook=_pairs, parse_constant=_constant, parse_float=_float)
    except RecursionError as error:
        raise ValueError("JSON nesting exceeds the decoder limit") from error
    # Strict UTF-8 already excludes raw surrogates. Only an escape can create one.
    if "\\ud" in payload or "\\uD" in payload:
        _check_unicode_scalars(result)
    return result
