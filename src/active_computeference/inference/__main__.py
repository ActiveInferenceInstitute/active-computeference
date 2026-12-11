"""A single bounded JSON inference request on stdin, one JSON response on stdout."""

import json
import sys

from . import infer
from .json_protocol import loads


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("request exceeds size limit")
        request = loads(raw)
        response = infer(
            request["family"],
            request["parameters"],
            request.get("data", request.get("observations", [])),
            backend=request.get("backend", "analytic"),
            seed=request.get("seed", 0),
            **request.get("config", {}),
        )
    except (ValueError, KeyError, TypeError) as exc:
        response = {
            "status": "invalid",
            "executed": False,
            "error": {"code": "invalid_request", "message": str(exc)},
        }
    print(json.dumps(response, allow_nan=False))
    return 0 if response["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
