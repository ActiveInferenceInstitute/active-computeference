"""Guest-only finite request worker. No arbitrary commands or source evaluation."""

import json
import platform
import sys
from pathlib import Path


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate worker request field")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError("worker requests require finite JSON numbers")


def read_request(path: Path) -> dict:
    from .files import read_regular

    if path.is_symlink() or not path.is_file():
        raise ValueError("worker request must be a regular file")
    if path.stat().st_size > 4_000_000:
        raise ValueError("request exceeds 4 MB")
    request = json.loads(
        read_regular(path, 4_000_000), object_pairs_hook=_unique_object, parse_constant=_nonfinite
    )
    if not isinstance(request, dict) or set(request) - {"operation", "parameters", "compiled"}:
        raise ValueError("unknown worker request fields or non-object request")
    if not isinstance(request.get("operation"), str):
        raise ValueError("worker request requires an operation name")
    if not isinstance(request.get("parameters", {}), dict) or not isinstance(
        request.get("compiled", {}), (dict, type(None))
    ):
        raise ValueError("worker parameters and compiled models must be JSON objects")
    return request


def main():
    lock = None
    try:
        from .lab import is_guest

        if not is_guest():
            raise PermissionError("worker execution requires the dedicated Linux lab guest")
        import fcntl
        import os

        descriptor = os.open(
            "/tmp/active-computeference-source.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
        )
        lock = os.fdopen(descriptor, "a+")
        fcntl.flock(lock, fcntl.LOCK_SH)
        from .operations import execute_local

        request = read_request(Path(sys.argv[1]))
        from .provenance import source_identity

        before = source_identity()
        response = execute_local(request["operation"], request.get("parameters", {}), request.get("compiled"))
        response["target"] = {
            "kind": "virtual",
            "system": platform.system(),
            "machine": platform.machine(),
            "kernel": platform.release(),
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        }
        after = source_identity()
        response["target"]["execution_source"] = before
        response["target"]["source_stable_during_run"] = before["sha256"] == after["sha256"]
        if before["sha256"] != after["sha256"]:
            response["status"] = "inconclusive"
            response["source_changed_during_run"] = True
        from .paths import project_root

        bundle = project_root() / ".source-bundle-sha256"
        response["target"]["source_bundle_sha256"] = bundle.read_text().strip() if bundle.exists() else None
    except Exception as error:
        response = {
            "status": "failed",
            "executed": False,
            "error": {"type": type(error).__name__, "message": str(error)},
        }
    finally:
        if lock is not None:
            lock.close()
    print(json.dumps(response, allow_nan=False))


if __name__ == "__main__":
    main()
