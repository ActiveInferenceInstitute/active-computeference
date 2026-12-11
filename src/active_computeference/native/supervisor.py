"""Linux subreaper for one fixed native probe worker in the dedicated VM.

A worker's independently grouped tool processes must not escape its deadline.
The fresh supervisor adopts only descendants of its own worker, and tears them
down before returning. It never accepts a shell command through its CLI.
"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def _children() -> list[int]:
    path = Path(f"/proc/{os.getpid()}/task/{os.getpid()}/children")
    return [int(value) for value in path.read_text().split()]


def _reap() -> None:
    while True:
        try:
            child, _ = os.waitpid(-1, os.WNOHANG)
            if child == 0:
                break
        except ChildProcessError:
            break


def _cleanup(timeout: float = 4.0) -> tuple[bool, list[int]]:
    """Kill/reap only direct/adopted children, whose unreaped PIDs cannot recycle."""
    deadline = time.monotonic() + timeout
    observed: set[int] = set()
    while True:
        # A correctly stopped double-fork daemon can already be our zombie.
        # Reaping that child is not evidence of a still-running resource leak.
        _reap()
        children = _children()
        for child in children:
            try:
                state = Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[0]
                if state == "Z":
                    continue
                observed.add(child)
                os.kill(child, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except FileNotFoundError:
                pass
            except PermissionError:
                # A fixed root action retains its own independent deadline.
                return False, sorted(observed)
        _reap()
        if not _children():
            return True, sorted(observed)
        if time.monotonic() >= deadline:
            return False, sorted(observed)
        time.sleep(0.01)


def supervise(argv: list[str], *, timeout: float = 105.0) -> int:
    from active_computeference.lab import is_guest

    if not is_guest():
        raise RuntimeError("native process supervision requires the admitted Linux VM")
    if not argv or not 0 < timeout <= 110:
        raise ValueError("invalid native worker supervision budget")
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        raise OSError(ctypes.get_errno(), "cannot admit Linux child subreaper")
    interrupted = False

    def stop(signum, frame):
        nonlocal interrupted
        interrupted = True

    old = {signum: signal.signal(signum, stop) for signum in [signal.SIGTERM, signal.SIGINT]}
    launcher = os.getppid()
    if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != launcher:
        raise RuntimeError("cannot bind native supervisor to its live launcher")
    expected_parent = os.getpid()

    def parent_guard():
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != expected_parent:
            os._exit(125)

    worker = None
    try:
        worker = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, start_new_session=True, preexec_fn=parent_guard
        )
        deadline = time.monotonic() + timeout
        while worker.poll() is None and not interrupted and time.monotonic() < deadline:
            time.sleep(0.02)
        expired = worker.poll() is None
        if expired:
            worker.kill()
            worker.wait(timeout=2)
        returncode = worker.returncode
        clean, orphans = _cleanup()
        if not clean:
            print(
                "Native supervisor could not finish descendant cleanup; fixed privileged actions retain their separate deadline.",
                file=sys.stderr,
            )
            return 72
        if expired:
            return 124 if not interrupted else 143
        if orphans:
            print(
                "Native supervisor terminated unexpected worker descendants: " + ",".join(map(str, orphans)),
                file=sys.stderr,
            )
            return 70
        return returncode
    finally:
        if worker is not None and worker.poll() is None:
            worker.kill()
            worker.wait(timeout=2)
        _cleanup()
        for signum, handler in old.items():
            signal.signal(signum, handler)


def main() -> None:
    from active_computeference.lab import is_guest

    from .probes import PROBES

    if not is_guest():
        raise SystemExit("native worker supervisor requires the dedicated Linux VM")
    if len(sys.argv) != 3 or sys.argv[1] not in PROBES:
        raise SystemExit("expected one registered probe and scratch directory")
    path = Path(sys.argv[2]).resolve()
    if not path.is_dir() or not path.name.startswith("computeference-probe-"):
        raise SystemExit("unrecognized native scratch directory")
    raise SystemExit(
        supervise([sys.executable, "-m", "active_computeference.native.probes", sys.argv[1], str(path)])
    )


if __name__ == "__main__":
    main()
