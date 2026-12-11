"""Explicit-transfer Lima lab: no host mounts and no empirical host fallback."""

from __future__ import annotations

import gzip
import hashlib
import inspect
import json
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from pathlib import Path, PurePosixPath

from .paths import project_root

INSTANCE = "active-computeference"
SOURCE_NAMES = (
    "src",
    "models",
    "profiles",
    "backends",
    "lab",
    "tests",
    "scripts",
    "provenance",
    "schemas",
    "docs",
    "data",
    "manuscript",
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "NOTICE.md",
    "AGENTS.md",
    "domain_profile.yaml",
    "experiment_plan.yaml",
)


def is_guest() -> bool:
    return (
        platform.system() == "Linux"
        and Path("/etc/active-computeference-lab").is_file()
        and os.environ.get("ACTIVE_COMPUTEFERENCE_GUEST") == "1"
    )


def command(argv: list[str], timeout: int = 1800) -> dict:
    try:
        result = subprocess.run(
            argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout
        )
        return {
            "status": "completed" if result.returncode == 0 else "failed",
            "returncode": result.returncode,
            "stdout": result.stdout[-4_000_000:],
            "stderr": result.stderr[-64_000:],
        }
    except FileNotFoundError as error:
        return {"status": "unavailable", "reason": str(error)}
    except subprocess.TimeoutExpired:
        return {"status": "timed-out", "reason": f"operation exceeded {timeout} seconds"}


def doctor() -> dict:
    if not shutil.which("limactl"):
        return {"status": "unavailable", "reason": "Lima is not installed", "host_empirical_execution": False}
    # Lima's --json scans each entire serialized instance with a 64 KiB Scanner.
    # The JSON template preserves the same metadata without that output pipeline.
    result = command(["limactl", "list", INSTANCE, "--format={{json .}}"], 15)
    try:
        instance = json.loads(result.get("stdout", "{}"))
    except json.JSONDecodeError:
        instance = {}
    if not isinstance(instance, dict):
        instance = {}
    return {
        "status": "completed"
        if result["status"] == "completed" and instance.get("status") == "Running"
        else "unavailable",
        "instance": instance,
        "host_empirical_execution": False,
        "details": result,
    }


def create() -> dict:
    existing = doctor().get("instance", {})
    argv = (
        ["limactl", "start", "--tty=false", INSTANCE]
        if existing
        else ["limactl", "start", "--name=" + INSTANCE, "--tty=false", str(project_root() / "lab/lima.yaml")]
    )
    return command(argv, 1800)


def _home() -> str:
    result = command(["limactl", "shell", INSTANCE, "printenv", "HOME"], 30)
    home = result.get("stdout", "").strip()
    path = PurePosixPath(home)
    if (
        result["status"] != "completed"
        or str(path) != home
        or len(path.parts) != 3
        or path.parts[:2] != ("/", "home")
        or path.parts[-1] in (".", "..")
        or any(ord(char) < 32 for char in home)
    ):
        raise RuntimeError("dedicated VM home is unavailable")
    return home


def build_source_bundle(root: Path, archive: Path) -> str:
    """A deterministic source-only archive, usable from installed wheel resources."""

    def allow(info):
        if any(
            part in ("__pycache__", ".pytest_cache", ".ruff_cache", ".venv", ".git")
            for part in Path(info.name).parts
        ):
            return None
        if not (info.isfile() or info.isdir()):
            raise ValueError("source bundles cannot contain links/devices")
        info.uid = info.gid = info.mtime = 0
        info.uname = info.gname = ""
        return info

    with (
        archive.open("xb") as output,
        gzip.GzipFile(filename="", fileobj=output, mode="wb", mtime=0) as compressed,
    ):
        with tarfile.open(fileobj=compressed, mode="w") as tar:
            for name in SOURCE_NAMES:
                target = root / name
                if target.exists() or target.is_symlink():
                    tar.add(target, arcname=name, filter=allow)
    return hashlib.sha256(archive.read_bytes()).hexdigest()


def install_source_bundle(
    archive: str, expected: str, home: str, lock_path: str = "/tmp/active-computeference-source.lock"
) -> dict:
    """Pure file publication; serialized verbatim for execution in the guest.

    Existing source directories are preserved. Subsequent publications replace
    only a managed pointer, while the original Python environment stays in place.
    """
    import fcntl
    import hashlib
    import json
    import os
    import re
    import tarfile
    import uuid
    from pathlib import Path, PurePosixPath

    archive, home = Path(archive), Path(home)
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("source bundle requires its exact SHA-256")
    if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > 128_000_000:
        raise ValueError("source bundle must be a bounded regular archive")
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("source bundle checksum mismatch")
    home = home.absolute()
    runtime = home / ".local/share/computeference"
    slots, archives = runtime / "source-slots", runtime / "source-archives"
    for directory in (home, runtime, slots, archives):
        if any(p.is_symlink() for p in (directory, *directory.parents) if p.is_relative_to(home)):
            raise ValueError("source publication refuses symlinked storage")
    if Path(lock_path).is_symlink():
        raise ValueError("source lock cannot be a symlink")
    descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        slots.mkdir(parents=True, exist_ok=True)
        archives.mkdir(parents=True, exist_ok=True)
        destination = home / "computeference"
        if destination.is_symlink():
            if destination.resolve().parent != slots or not destination.resolve().is_dir():
                raise ValueError("preserving an unmanaged project symlink")
        elif destination.exists() and not destination.is_dir():
            raise ValueError("preserving occupied non-directory project path")
        venv = destination / ".venv"
        if venv.is_symlink() and not venv.exists():
            raise ValueError("preserving a broken existing Python environment link")
        environment = venv.resolve() if venv.exists() else None
        if environment is not None and (not environment.is_relative_to(home) or not environment.is_dir()):
            raise ValueError("preserving Python environment outside guest-owned storage")
        slot = slots / expected
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            if len(members) > 12_000 or sum(m.size for m in members) > 128_000_000:
                raise ValueError("source archive exceeds expanded size/member limits")
            names = set()
            for member in members:
                name = PurePosixPath(member.name)
                if (
                    name.is_absolute()
                    or ".." in name.parts
                    or not name.parts
                    or name.parts[0] not in SOURCE_NAMES
                    or str(name) != member.name.rstrip("/")
                    or member.name in names
                    or not (member.isfile() or member.isdir())
                ):
                    raise ValueError("unsafe or duplicate source archive member")
                names.add(member.name)
            expected_files = {
                m.name: hashlib.sha256(tar.extractfile(m).read()).hexdigest() for m in members if m.isfile()
            }
            if slot.exists() or slot.is_symlink():
                if slot.is_symlink() or not slot.is_dir():
                    raise ValueError("preserving occupied source slot")
                marker = slot / ".source-bundle-sha256"
                inventory = slot / ".source-files.json"
                if (
                    marker.is_symlink()
                    or inventory.is_symlink()
                    or not marker.is_file()
                    or not inventory.is_file()
                    or marker.read_text() != expected
                    or json.loads(inventory.read_text()) != expected_files
                ):
                    raise ValueError("published source slot metadata differs from its exact archive")
                actual = {}
                for parent, directories, files in os.walk(slot, followlinks=False):
                    directories[:] = [
                        d
                        for d in directories
                        if d not in (".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".git")
                    ]
                    for name in directories + files:
                        path = Path(parent) / name
                        if path.is_symlink():
                            raise ValueError("published source slot contains an unexpected symlink")
                        if path.is_file() and path.name not in (
                            ".source-bundle-sha256",
                            ".source-files.json",
                        ):
                            actual[str(path.relative_to(slot))] = hashlib.sha256(
                                path.read_bytes()
                            ).hexdigest()
                if actual != expected_files:
                    raise ValueError(
                        "published source slot differs from its exact archive; original retained"
                    )
            else:
                stage = slots / (".stage-" + uuid.uuid4().hex)
                stage.mkdir()
                tar.extractall(stage, members=members, filter="data")
                (stage / ".source-bundle-sha256").write_text(expected)
                (stage / ".source-files.json").write_text(json.dumps(expected_files, sort_keys=True))
                stage.rename(slot)
        preserved = None
        created_environment_link = None
        try:
            if destination.exists() and not destination.is_symlink():
                preserved = archives / ("computeference-" + uuid.uuid4().hex)
                destination.rename(preserved)
                if environment is not None and environment.is_relative_to(destination):
                    environment = preserved / environment.relative_to(destination)
            if (
                environment is not None
                and not (slot / ".venv").exists()
                and not (slot / ".venv").is_symlink()
            ):
                (slot / ".venv").symlink_to(environment, target_is_directory=True)
                created_environment_link = slot / ".venv"
            pointer = home / (".computeference-source-" + uuid.uuid4().hex)
            pointer.symlink_to(slot, target_is_directory=True)
            os.replace(pointer, destination)
        except Exception:
            if preserved is not None and not destination.exists() and not destination.is_symlink():
                preserved.rename(destination)
            if created_environment_link is not None:
                created_environment_link.unlink()
            raise
    return {
        "status": "completed",
        "source_bundle_sha256": expected,
        "guest_project": str(destination),
        "source_slot": str(slot),
        "preserved_previous_directory": str(preserved) if preserved else None,
    }


def sync() -> dict:
    root = project_root()
    with tempfile.TemporaryDirectory(prefix="computeference-bundle-") as temporary:
        archive = Path(temporary) / "source.tar.gz"
        checksum = build_source_bundle(root, archive)
        guest_archive = "/tmp/computeference-" + checksum + ".tar.gz"
        result = command(["limactl", "copy", str(archive), INSTANCE + ":" + guest_archive])
        if result["status"] != "completed":
            return result
        home = _home()
        script = (
            "SOURCE_NAMES = "
            + repr(SOURCE_NAMES)
            + "\n"
            + inspect.getsource(install_source_bundle)
            + "\nprint(__import__('json').dumps(install_source_bundle(*__import__('sys').argv[1:])))"
        )
        result = command(
            ["limactl", "shell", INSTANCE, "python3", "-c", script, guest_archive, checksum, home]
        )
        if result["status"] == "completed":
            try:
                published = json.loads(result["stdout"])
            except json.JSONDecodeError:
                published = None
            if (
                not isinstance(published, dict)
                or published.get("status") != "completed"
                or published.get("source_bundle_sha256") != checksum
                or published.get("guest_project") != home + "/computeference"
                or published.get("source_slot")
                != home + "/.local/share/computeference/source-slots/" + checksum
            ):
                return {
                    "status": "failed",
                    "reason": "guest returned an invalid source-publication receipt",
                    "details": result,
                }
            result.update(published)
        else:
            result.update({"source_bundle_sha256": checksum, "guest_project": home + "/computeference"})
        return result


def _execution_command(home: str) -> list[str]:
    project = home + "/computeference"
    return [
        "limactl",
        "shell",
        "--workdir=" + project,
        INSTANCE,
        "env",
        "ACTIVE_COMPUTEFERENCE_GUEST=1",
        "ACTIVE_COMPUTEFERENCE_ROOT=" + project,
        "ACTIVE_COMPUTEFERENCE_STATE=" + home + "/computeference-state",
        "PYTHONPATH=" + project + "/src",
        "JAX_ENABLE_X64=true",
        "JAX_PLATFORMS=cpu",
        "LOG_USING_RXINFER=false",
        "PATH=" + home + "/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "AC_JULIA=" + home + "/.local/share/active-computeference/julia-1.13.2/bin/julia",
        "JULIA_DEPOT_PATH=" + home + "/.local/share/active-computeference/julia-depot",
        "AC_RXINFER_PROJECT=" + project + "/backends/rxinfer",
        project + "/.venv/bin/python",
        "-m",
        "active_computeference.execution",
    ]


def cancel(execution_id: str) -> dict:
    """Address one fixed guest controller by UUID; no arbitrary PID or command."""
    from .execution import validate_execution_id

    validate_execution_id(execution_id)
    if doctor()["status"] != "completed":
        return {
            "status": "unavailable",
            "execution_id": execution_id,
            "cancel_requested": True,
            "cancel_confirmed": False,
            "cleanup_confirmed": False,
            "reason": "dedicated VM is not running",
        }
    result = command(_execution_command(_home()) + ["cancel", execution_id], 20)
    try:
        payload = json.loads(result.get("stdout", ""))
    except json.JSONDecodeError:
        payload = None
    if result["status"] != "completed" or not isinstance(payload, dict):
        return {
            "status": "unavailable",
            "execution_id": execution_id,
            "cancel_requested": True,
            "cancel_confirmed": False,
            "cleanup_confirmed": False,
            "details": result,
        }
    if payload.get("execution_id") != execution_id:
        return {
            "status": "failed",
            "execution_id": execution_id,
            "cancel_requested": True,
            "cancel_confirmed": False,
            "cleanup_confirmed": False,
            "reason": "guest cancellation response did not bind the requested UUID",
            "details": payload,
        }
    return payload


def execute(request: dict, timeout: int = 1800, *, execution_id: str | None = None) -> dict:
    from .execution import response_matches, validate_execution_id

    execution_id = validate_execution_id(str(uuid.uuid4()) if execution_id is None else execution_id)
    if type(timeout) is not int or not 1 <= timeout <= 7200:
        raise ValueError("guest timeout must be 1..7200 seconds")
    if doctor()["status"] != "completed":
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "dedicated VM is not running; use lab create",
        }
    home = _home()
    guest_request = "/tmp/computeference-request-" + str(uuid.uuid4()) + ".json"
    with tempfile.TemporaryDirectory(prefix="computeference-request-") as temporary:
        path = Path(temporary) / "request.json"
        path.write_text(json.dumps(request, allow_nan=False))
        copied = command(["limactl", "copy", str(path), INSTANCE + ":" + guest_request], 60)
    if copied["status"] != "completed":
        return copied
    response = command(
        _execution_command(home) + ["run", execution_id, guest_request, str(timeout)],
        timeout + 20,
    )
    if response["status"] != "completed":
        # A lost transport cannot establish whether the worker ran or stopped.
        response["executed"] = None
        response["execution_id"] = execution_id
        response["cancellation"] = cancel(execution_id)
        return response
    try:
        payload = json.loads(response["stdout"])
    except json.JSONDecodeError:
        return {
            "status": "failed",
            "executed": None,
            "execution_id": execution_id,
            "reason": "guest returned invalid JSON",
            "details": response,
            "cancellation": cancel(execution_id),
        }
    if not isinstance(payload, dict):
        return {
            "status": "failed",
            "executed": None,
            "execution_id": execution_id,
            "reason": "guest returned a non-object JSON response",
            "details": response,
            "cancellation": cancel(execution_id),
        }
    if not response_matches(payload, execution_id):
        return {
            "status": "failed",
            "executed": None,
            "execution_id": execution_id,
            "reason": "guest response did not bind the requested execution UUID",
            "details": payload,
            "cancellation": cancel(execution_id),
        }
    payload["guest_transport"] = {"instance": INSTANCE, "stderr": response.get("stderr", "")[-8000:]}
    return payload


def stop() -> dict:
    return command(["limactl", "stop", INSTANCE], 120)
