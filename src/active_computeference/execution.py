"""Fixed, UUID-addressed guest execution with retained cancellation evidence.

The CLI accepts one worker request or a cancellation UUID, never a command or
PID. Supervision always lives in a fresh process; its subreaper and signal state
must never be installed in the threaded API process.
"""

from __future__ import annotations

import ctypes
import fcntl
import json
import os
import selectors
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from .files import read_regular
from .store import canonical, now, process_start

STDOUT_LIMIT = 3_900_000  # Reserve space for the controller receipt in the 4 MB transport envelope.
STDERR_LIMIT = 64_000


def validate_execution_id(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("execution_id requires one canonical UUID")
    try:
        parsed = uuid.UUID(value)
    except ValueError as error:
        raise ValueError("execution_id requires one canonical UUID") from error
    if str(parsed) != value:
        raise ValueError("execution_id requires one canonical UUID")
    return value


def response_matches(response, execution_id: str) -> bool:
    """Require the controller receipt, including setup failure, to bind its UUID."""
    if not isinstance(response, dict):
        return False
    if "execution_id" in response and response["execution_id"] != execution_id:
        return False
    execution = response.get("execution")
    if isinstance(execution, dict) and execution.get("execution_id") == execution_id:
        return True
    return (
        response.get("status") == "failed"
        and response.get("executed") is False
        and response.get("execution_id") == execution_id
    )


def _guest() -> None:
    from .lab import is_guest

    if not is_guest():
        raise PermissionError("execution control requires the dedicated Linux lab guest")


def _job(execution_id: str, root: Path | None = None) -> Path:
    validate_execution_id(execution_id)
    root = root or Path.home() / ".local/share/computeference/executions"
    # Guest-owned state is separate from immutable sources and dependency caches.
    for directory in reversed((root, *root.parents)):
        if directory.is_symlink():
            raise ValueError("execution storage refuses symlinks")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
        raise ValueError("execution storage must be owned and not writable by other users")
    path = root / execution_id
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise ValueError("execution directory must be private and owned")
    return path


def _publish(path: Path, value) -> None:
    """Publish one immutable, fsynced JSON object without replacing evidence."""
    payload = canonical(value)
    temporary = path.with_name(".stage-" + uuid.uuid4().hex)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path: Path, limit: int = 4_200_000):
    return json.loads(read_regular(path, limit))


def _requested(job: Path) -> bool:
    path = job / "cancel.request.json"
    if not path.exists() and not path.is_symlink():
        return False
    value = _read_json(path, 1024)
    if not isinstance(value, dict) or value.get("execution_id") != job.name:
        raise ValueError("cancellation request identity differs from execution")
    return True


def _supervise(argv: list[str], job: Path, timeout: int) -> dict:
    """Internal lifecycle primitive; public run() constructs the sole fixed argv."""
    from .native.supervisor import _cleanup

    _guest()
    if type(timeout) is not int or not 1 <= timeout <= 7200:
        raise ValueError("execution timeout must be 1..7200 seconds")
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "cannot admit execution subreaper")
    interrupted = False

    def interrupt(signum, frame):
        nonlocal interrupted
        interrupted = True

    old = {number: signal.signal(number, interrupt) for number in (signal.SIGTERM, signal.SIGINT)}
    parent = os.getppid()
    if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != parent:
        raise RuntimeError("execution launcher disappeared before admission")
    identity = process_start(os.getpid())
    if identity is None:
        raise RuntimeError("cannot establish execution supervisor process identity")
    from .provenance import source_identity

    _publish(
        job / "identity.json",
        {
            "execution_id": job.name,
            "pid": os.getpid(),
            "process_start": identity,
            "created_at": now(),
            "source_root": str(Path(os.environ.get("ACTIVE_COMPUTEFERENCE_ROOT", ".")).resolve()),
            "source_sha256": source_identity()["sha256"],
        },
    )
    if _requested(job):
        for number, handler in old.items():
            signal.signal(number, handler)
        return {
            "status": "cancelled",
            "executed": False,
            "execution": {
                "execution_id": job.name,
                "cancel_requested": True,
                "cancel_confirmed": True,
                "cleanup_confirmed": True,
                "termination_reason": "cancelled-before-start",
            },
        }
    expected_parent = os.getpid()

    def parent_guard():
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != expected_parent:
            os._exit(125)

    worker = None
    output = {"stdout": bytearray(), "stderr": bytearray()}
    counts = {"stdout": 0, "stderr": 0}
    reason = None
    cleanup, descendants = False, []
    try:
        worker = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            preexec_fn=parent_guard,
        )
        _publish(
            job / "worker.json",
            {"execution_id": job.name, "pid": worker.pid, "process_start": process_start(worker.pid)},
        )
        deadline = time.monotonic() + timeout
        with selectors.DefaultSelector() as selector:
            for name, stream in (("stdout", worker.stdout), ("stderr", worker.stderr)):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, name)

            def drain(wait):
                nonlocal reason
                for key, _ in selector.select(wait):
                    block = os.read(key.fileobj.fileno(), 65536)
                    if not block:
                        selector.unregister(key.fileobj)
                        continue
                    name = key.data
                    counts[name] += len(block)
                    maximum = STDOUT_LIMIT if name == "stdout" else STDERR_LIMIT
                    output[name].extend(block[: max(0, maximum - len(output[name]))])
                    if counts[name] > maximum:
                        reason = reason or "output-limit"

            while worker.poll() is None:
                drain(0.02)
                if interrupted or _requested(job):
                    reason = "cancellation-request"
                elif time.monotonic() >= deadline:
                    reason = reason or "timeout"
                if reason:
                    try:
                        os.killpg(worker.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        worker.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        worker.kill()
                        worker.wait(timeout=2)
                    break
            cleanup, descendants = _cleanup(timeout=4.0)
            # Children holding inherited pipe descriptors have now been reaped
            # or explicitly reported as unconfirmed; draining never blocks.
            for _ in range(128):
                if not selector.get_map():
                    break
                drain(0)
        stdout = bytes(output["stdout"]).decode("utf-8", errors="replace")
        stderr = bytes(output["stderr"]).decode("utf-8", errors="replace")
        _publish(
            job / "output.json",
            {"stdout": stdout, "stderr": stderr, "bytes": counts, "returncode": worker.returncode},
        )
        try:
            response = json.loads(stdout)
            if not isinstance(response, dict):
                raise ValueError("non-object worker output")
        except (ValueError, json.JSONDecodeError):
            response = {"status": "failed", "executed": True, "reason": "worker returned invalid JSON"}
        confirmed = reason == "cancellation-request" and cleanup
        if confirmed:
            response["status"] = "cancelled"
        elif reason or not cleanup or descendants or worker.returncode != 0:
            response["status"] = "inconclusive" if not cleanup else "failed"
        response["execution"] = {
            "execution_id": job.name,
            "cancel_requested": _requested(job),
            "cancel_confirmed": confirmed,
            "cleanup_confirmed": cleanup,
            "termination_reason": reason,
            "returncode": worker.returncode,
            "descendants_reaped": descendants,
            "output_bytes": counts,
            "output_truncated": counts["stdout"] > STDOUT_LIMIT or counts["stderr"] > STDERR_LIMIT,
            "retained_directory": str(job),
            "stderr": stderr[-8000:],
        }
        return response
    finally:
        if worker is not None and worker.poll() is None:
            worker.kill()
            worker.wait(timeout=2)
        _cleanup(timeout=4.0)
        for number, handler in old.items():
            signal.signal(number, handler)


def run(execution_id: str, request_path: Path, timeout: int = 1800, *, root: Path | None = None) -> dict:
    _guest()
    job = _job(execution_id, root)
    if type(timeout) is not int or not 1 <= timeout <= 7200:
        raise ValueError("execution timeout must be 1..7200 seconds")
    descriptor = os.open(job / "job.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from .worker import read_request

        request = read_request(request_path)
        if (job / "result.json").exists():
            if _read_json(job / "request.json") != request:
                raise ValueError("execution UUID already belongs to a different request")
            return _read_json(job / "result.json")
        if (job / "identity.json").exists() or (job / "identity.json").is_symlink():
            raise ValueError("preserving previous execution identity; UUID cannot be reused")
        _publish(job / "request.json", request)
        source_fd = os.open(
            "/tmp/active-computeference-source.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(source_fd, "a+") as source_lock:
            fcntl.flock(source_lock, fcntl.LOCK_SH)
            response = _supervise(
                [sys.executable, "-m", "active_computeference.worker", str(job / "request.json")],
                job,
                timeout,
            )
            _publish(job / "result.json", response)
        return response


def cancel(execution_id: str, *, wait: float = 8.0, root: Path | None = None) -> dict:
    _guest()
    if isinstance(wait, bool) or not isinstance(wait, (int, float)) or not 0 <= wait <= 10:
        raise ValueError("cancellation wait must be 0..10 seconds")
    job = _job(execution_id, root)
    try:
        _publish(job / "cancel.request.json", {"execution_id": execution_id, "requested_at": now()})
    except FileExistsError:
        _requested(job)

    def retained_result():
        result_path = job / "result.json"
        if not result_path.exists():
            return None
        result = _read_json(result_path)
        effect = result.get("execution", {})
        return {
            "status": "completed",
            "execution_id": execution_id,
            "cancel_requested": True,
            "cancel_confirmed": effect.get("cancel_confirmed") is True,
            "cleanup_confirmed": effect.get("cleanup_confirmed") is True,
            "execution_status": result.get("status"),
            "retained_directory": str(job),
        }

    retained = retained_result()
    if retained is not None:
        return retained
    identity_path = job / "identity.json"
    if identity_path.exists():
        identity = _read_json(identity_path, 4096)
        if identity.get("execution_id") != execution_id or type(identity.get("pid")) is not int:
            raise ValueError("execution process identity is invalid")
        pid = identity["pid"]
        if pid > 1 and process_start(pid) == identity.get("process_start") and identity.get("process_start"):
            try:
                descriptor = os.pidfd_open(pid)
                try:
                    if process_start(pid) == identity["process_start"]:
                        signal.pidfd_send_signal(descriptor, signal.SIGTERM)
                finally:
                    os.close(descriptor)
            except ProcessLookupError:
                pass
    deadline = time.monotonic() + wait
    while True:
        retained = retained_result()
        if retained is not None:
            return retained
        if time.monotonic() >= deadline:
            return {
                "status": "requested",
                "execution_id": execution_id,
                "cancel_requested": True,
                "cancel_confirmed": False,
                "cleanup_confirmed": False,
                "retained_directory": str(job),
            }
        time.sleep(0.02)


def invoke_local(
    request: dict, execution_id: str, timeout: int = 1800, *, state_directory: Path | None = None
) -> dict:
    """Guest Client threads launch the same fresh controller through a fixed argv."""
    _guest()
    validate_execution_id(execution_id)
    if type(timeout) is not int or not 1 <= timeout <= 7200:
        raise ValueError("execution timeout must be 1..7200 seconds")
    from .paths import project_root

    source = project_root().resolve()
    environment = {**os.environ, "ACTIVE_COMPUTEFERENCE_ROOT": str(source), "PYTHONPATH": str(source / "src")}
    if state_directory is not None:
        environment["ACTIVE_COMPUTEFERENCE_STATE"] = str(Path(state_directory).resolve())
    with tempfile.TemporaryDirectory(prefix="computeference-owned-request-") as temporary:
        path = Path(temporary) / "request.json"
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(canonical(request))
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "active_computeference.execution",
                "run",
                execution_id,
                str(path),
                str(timeout),
            ],
            cwd=source,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            stdout, stderr = process.communicate(timeout=timeout + 20)
        except subprocess.TimeoutExpired:
            effect = cancel(execution_id)
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate(timeout=2)
            return {
                "status": "timed-out",
                "executed": None,
                "execution_id": execution_id,
                "cancellation": effect,
                "stderr": stderr[-8000:].decode(errors="replace"),
            }
    if len(stdout) > 4_000_000 or len(stderr) > 64_000:
        return {
            "status": "failed",
            "executed": None,
            "execution_id": execution_id,
            "reason": "controller response exceeded transport limits",
            "cancellation": cancel(execution_id),
        }
    try:
        response = json.loads(stdout)
    except (ValueError, UnicodeDecodeError):
        response = None
    if not isinstance(response, dict) or process.returncode != 0:
        return {
            "status": "failed",
            "executed": None,
            "execution_id": execution_id,
            "reason": "controller returned invalid response",
            "cancellation": cancel(execution_id),
            "stderr": stderr[-8000:].decode(errors="replace"),
        }
    if not response_matches(response, execution_id):
        return {
            "status": "failed",
            "executed": None,
            "execution_id": execution_id,
            "reason": "controller response did not bind the requested execution UUID",
            "details": response,
            "cancellation": cancel(execution_id),
        }
    return response


def main() -> None:
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "cancel":
            response = cancel(sys.argv[2])
        elif len(sys.argv) == 5 and sys.argv[1] == "run":
            response = run(sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]))
        else:
            raise ValueError("expected fixed run UUID request timeout or cancel UUID")
    except Exception as error:
        response = {
            "status": "failed",
            "executed": False,
            "error": {"type": type(error).__name__, "message": str(error)},
        }
    if len(sys.argv) >= 3 and sys.argv[1] in {"run", "cancel"}:
        try:
            identity = validate_execution_id(sys.argv[2])
        except ValueError:
            pass
        else:
            response.setdefault("execution_id", identity)
    print(json.dumps(response, allow_nan=False))


if __name__ == "__main__":
    main()
