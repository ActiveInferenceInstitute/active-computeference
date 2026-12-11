"""Guest-only pinned inner Linux fixture; never mount its block image outside it.

Execution completion is separate from durability. An independent filesystem
oracle must inspect the retained original crash image and a recovery copy.
"""

from __future__ import annotations

import ctypes
import gzip
import hashlib
import io
import json
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tarfile
import time
import urllib.request
import uuid
from pathlib import Path

from active_computeference.files import read_regular
from active_computeference.lab import is_guest
from active_computeference.paths import project_root
from active_computeference.store import canonical, process_start

PHASES = ("write_durable", "write_early_ack", "recover")
MAX_OUTPUT = 4 * 1024 * 1024


class FixtureUnavailable(RuntimeError):
    pass


def _guest():
    if not is_guest():
        raise FixtureUnavailable("inner Linux fixture requires the admitted dedicated guest")


def _assets():
    return project_root() / "lab/native-assets/linux-storage"


def _sha(path, maximum=256 * 1024 * 1024):
    return hashlib.sha256(read_regular(Path(path), maximum)).hexdigest()


def _run(argv, *, timeout=30, cwd=None, data=None):
    result = subprocess.run(argv, input=data, capture_output=True, cwd=cwd, timeout=timeout)
    if result.returncode:
        raise FixtureUnavailable(
            f"fixture command failed: {Path(argv[0]).name}: {result.stderr[-2000:].decode(errors='replace')}"
        )
    return result.stdout


def _owned_directory(path):
    path = Path(path).absolute()
    if ".." in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        raise FixtureUnavailable("fixture storage refuses symlinks and parent traversal")
    if not path.is_dir() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise FixtureUnavailable("fixture storage must be an owned real directory without foreign writers")
    return path


def _owned_regular(path, maximum):
    path = Path(path)
    observed = path.lstat()
    if not stat.S_ISREG(observed.st_mode) or observed.st_uid != os.getuid():
        raise FixtureUnavailable("fixture cache requires owned regular files, never symlinks")
    return read_regular(path, maximum)


def _write_once(path, value):
    """Retain an immutable complete identity without replacing occupied data."""
    temporary = path.with_name(".intent-" + uuid.uuid4().hex)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(canonical(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)


def _admit_cached_fixture(manifest, cache, pin, versions, assets, builder):
    """Validate only a same-source fixture; preserve every rejected candidate."""
    cache = _owned_directory(cache)
    manifest = Path(manifest).absolute()
    root = _owned_directory(manifest.parent)
    if root.parent != cache or manifest.name != "manifest.json":
        raise FixtureUnavailable("cached fixture must remain within its selected cache")
    try:
        if str(uuid.UUID(root.name.removeprefix("fixture-"))) != root.name.removeprefix("fixture-"):
            raise ValueError
        if not root.name.startswith("fixture-"):
            raise ValueError
    except ValueError as error:
        raise FixtureUnavailable("cached fixture requires its owned UUID slot") from error
    raw = _owned_regular(manifest, 4 * 1024 * 1024)
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise FixtureUnavailable("cached fixture manifest requires an object")
    if (
        record.get("schema_version") != "1.0"
        or record.get("root") != str(root)
        or record.get("builder_source_sha256") != builder
        or record.get("assets") != assets
        or record.get("runtime_packages") != versions
        or record.get("kernel_archive_sha256") != pin["kernel"]["sha256"]
    ):
        raise FixtureUnavailable("cached fixture source/assets/runtime/kernel admission differs")
    for key, name in (("kernel", "Image"), ("initramfs", "initramfs.cpio.gz")):
        payload = root / name
        if record.get(key) != str(payload):
            raise FixtureUnavailable("cached fixture payload path differs from its owned slot")
        body = _owned_regular(payload, 128 * 1024 * 1024)
        if hashlib.sha256(body).hexdigest() != record.get(key + "_sha256"):
            raise FixtureUnavailable("cached fixture payload digest differs; original preserved")
        if key == "kernel" and body[56:60] != b"ARM\x64":
            raise FixtureUnavailable("cached kernel lacks its admitted AArch64 Image signature")
    return {
        **record,
        "cache_admission": {
            "reused": True,
            "manifest": str(manifest),
            "manifest_sha256": hashlib.sha256(raw).hexdigest(),
            "checks": "owned regular manifest/kernel/initramfs, exact current helper/assets/runtime packages and pinned kernel archive",
        },
    }


def _download_kernel(cache, specification):
    archive = cache / (specification["sha256"] + ".deb")
    if archive.exists():
        if _sha(archive) != specification["sha256"]:
            raise FixtureUnavailable("occupied kernel archive has the wrong digest; preserved")
        return archive
    partial = cache / ("kernel.partial-" + str(uuid.uuid4()))
    total = 0
    with urllib.request.urlopen(specification["url"], timeout=45) as response, partial.open("xb") as output:
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > specification["bytes"]:
                raise FixtureUnavailable("kernel transfer exceeds pinned size; partial retained")
            output.write(chunk)
    if total != specification["bytes"] or _sha(partial) != specification["sha256"]:
        raise FixtureUnavailable("kernel archive integrity failed; partial retained")
    os.link(partial, archive)
    return archive


def prepare_fixture(cache_root: Path) -> dict:
    """Assemble without elevation, package install, module loading or loop mounts."""
    _guest()
    assets = _assets()
    pin = json.loads(read_regular(assets / "manifest.json", 65536))
    versions = {}
    for name, expected in pin["runtime_packages"].items():
        actual = _run(["dpkg-query", "-W", "-f=${Version}", name]).decode().strip()
        if actual != expected:
            raise FixtureUnavailable(f"runtime package differs from selected pin: {name}")
        versions[name] = actual
    cache = Path(cache_root).absolute()
    if ".." in cache.parts or any(p.is_symlink() for p in (cache, *cache.parents)):
        raise FixtureUnavailable("fixture storage refuses symlinks and parent traversal")
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    _owned_directory(cache)
    current_assets = {p.name: _sha(p) for p in assets.iterdir() if p.is_file()}
    builder = _sha(__file__)
    candidates = sorted(cache.glob("fixture-*/manifest.json"))
    if len(candidates) > 256:
        raise FixtureUnavailable("fixture cache exceeds bounded admission scan")
    for manifest in candidates:
        # Historical source/assets remain intact. They are never relabeled as
        # current; only an exact current identity proceeds to payload admission.
        _owned_directory(manifest.parent)
        candidate = json.loads(_owned_regular(manifest, 4 * 1024 * 1024))
        if not isinstance(candidate, dict):
            raise FixtureUnavailable("cached fixture manifest requires an object")
        if (
            candidate.get("builder_source_sha256") == builder
            and candidate.get("assets") == current_assets
            and candidate.get("runtime_packages") == versions
        ):
            return _admit_cached_fixture(manifest, cache, pin, versions, current_assets, builder)
    archive = _download_kernel(cache, pin["kernel"])
    output = cache / ("fixture-" + str(uuid.uuid4()))
    output.mkdir(mode=0o700)
    tree = output / "rootfs"
    tree.mkdir()
    tar_bytes = _run(["dpkg-deb", "--fsys-tarfile", str(archive)])
    with tarfile.open(fileobj=io.BytesIO(tar_bytes)) as package:
        member = package.getmember(pin["kernel"]["image_member"])
        if not member.isfile() or member.size > 128 * 1024 * 1024:
            raise FixtureUnavailable("selected package kernel is not a bounded regular file")
        kernel = package.extractfile(member).read()
    if kernel.startswith(b"\x1f\x8b"):
        kernel = gzip.decompress(kernel)
    if len(kernel) > 128 * 1024 * 1024 or kernel[56:60] != b"ARM\x64":
        raise FixtureUnavailable("selected kernel lacks the AArch64 Image signature")
    (output / "Image").write_bytes(kernel)
    sources = {}

    def copy(source, destination=None):
        source = Path(source)
        body = source.read_bytes()
        if len(body) > 32 * 1024 * 1024:
            raise FixtureUnavailable("runtime file exceeds fixture budget")
        name = str(destination or source).lstrip("/")
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        target.chmod(source.stat().st_mode & 0o777)
        sources[str(source)] = {
            "sha256": hashlib.sha256(body).hexdigest(),
            "bytes": len(body),
            "destination": name,
        }

    copy("/usr/bin/busybox", "/bin/busybox")
    copy("/usr/bin/python3.12")
    copy("/usr/bin/strace")
    binaries = [Path("/usr/bin/python3.12"), Path("/usr/bin/strace")]
    total = 0
    for path in sorted(Path("/usr/lib/python3.12").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix in (".pyc", ".a"):
            continue
        total += path.stat().st_size
        if total > 128 * 1024 * 1024 or len(sources) > 10000:
            raise FixtureUnavailable("stdlib fixture exceeds resource budget")
        copy(path)
        if path.suffix == ".so":
            binaries.append(path)
    for binary in binaries:
        linked = _run(["ldd", str(binary)]).decode()
        if "not found" in linked:
            raise FixtureUnavailable("installed runtime dependency is missing")
        for dependency in re.findall(r"(/[A-Za-z0-9_./+-]+)", linked):
            if dependency not in sources:
                copy(dependency)
    copy(assets / "init", "/init")
    (tree / "init").chmod(0o755)
    copy(assets / "workload.py", "/workload.py")
    for directory in ("dev", "proc", "sys", "target", "tmp"):
        (tree / directory).mkdir(exist_ok=True)
    names = ["."] + sorted(str(p.relative_to(tree)) for p in tree.rglob("*"))
    for name in names:
        os.utime(tree / name, (0, 0))
    cpio = output / "initramfs.cpio"
    with cpio.open("xb") as stream:
        result = subprocess.run(
            ["cpio", "--null", "-o", "-H", "newc", "--owner=0:0", "--reproducible"],
            input=("\0".join(names) + "\0").encode(),
            stdout=stream,
            stderr=subprocess.PIPE,
            cwd=tree,
            timeout=30,
        )
    if result.returncode:
        raise FixtureUnavailable("cpio assembly failed; partial fixture retained")
    initramfs = output / "initramfs.cpio.gz"
    with (
        cpio.open("rb") as source,
        initramfs.open("xb") as destination,
        gzip.GzipFile(filename="", fileobj=destination, mode="wb", mtime=0) as compressed,
    ):
        shutil.copyfileobj(source, compressed)
    record = {
        "schema_version": "1.0",
        "root": str(output),
        "kernel_archive_sha256": pin["kernel"]["sha256"],
        "kernel": str(output / "Image"),
        "kernel_sha256": _sha(output / "Image"),
        "initramfs": str(initramfs),
        "initramfs_sha256": _sha(initramfs),
        "runtime_packages": versions,
        "sources": sources,
        "assets": current_assets,
        "module_closure": "selected kernel built-ins; no modules inserted in outer guest",
        "builder_source_sha256": builder,
        "scope": pin["scope"],
    }
    if builder != _sha(__file__) or current_assets != {
        p.name: _sha(p) for p in assets.iterdir() if p.is_file()
    }:
        raise FixtureUnavailable("fixture source/assets changed during assembly; partial fixture retained")
    manifest = output / "manifest.json"
    _write_once(manifest, record)
    admitted = _admit_cached_fixture(manifest, cache, pin, versions, current_assets, builder)
    admitted["cache_admission"]["reused"] = False
    return admitted


def _parent_death():
    parent = os.getppid()
    if parent == 1 or ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
        os._exit(72)


def _uart_marker(line, prefix, request_id, phase):
    """Decode one complete raw UART line, including a known strace return.

    The tracer shares the console with the target. Its completed write suffix
    may follow the JSON on that same line; arbitrary text and quoted echoes
    never admit a checkpoint. Callers supply only newline-terminated records.
    """
    if len(line) > 4096 or not line.startswith(prefix):
        return None

    def unique_object(pairs):
        result = {}
        for name, value in pairs:
            if name in result:
                raise ValueError("duplicate marker key")
            result[name] = value
        return result

    def finite_constant(value):
        raise ValueError("nonfinite marker constant")

    try:
        text = line[len(prefix) :]
        value, end = json.JSONDecoder(
            object_pairs_hook=unique_object, parse_constant=finite_constant
        ).raw_decode(text)
        if not isinstance(value, dict):
            return None
        suffix = text[end:]
        if suffix:
            matched = re.fullmatch(r"\) = ([0-9]{1,7}) <[0-9]{1,6}\.[0-9]{1,9}>", suffix)
            count = len(("\n" + prefix + text[:end]).encode())
            if matched is None or int(matched[1]) not in (count, count + 1):
                return None
        if value.get("request_id") != request_id or value.get("phase") != phase:
            return None
        if prefix not in ("AC_STORAGE_CHECKPOINT=", "AC_STORAGE_RECOVERY="):
            return None
        if (prefix == "AC_STORAGE_RECOVERY=") != (phase == "recover"):
            return None
        return value
    except (ValueError, RecursionError):
        return None


def _complete_uart_lines(raw):
    # Never admit a complete-looking JSON prefix before its actual line frame
    # arrives: a later chunk may still contain an invalid suffix.
    return [line.removesuffix("\r") for line in raw.decode(errors="replace").split("\n")[:-1]]


def boot_storage_trial(
    fixture: dict, image: Path, output_dir: Path, phase: str, request_id: str, *, timeout: float = 60
) -> dict:
    """Copy image, boot actual Linux, crash only at an exact UUID UART marker.

    Recovery always mutates a copy. Neither marker completion nor process exit
    asserts durability; consumers must use an independent retained-image oracle.
    """
    _guest()
    if phase not in PHASES or str(uuid.UUID(request_id)) != request_id or not 1 <= timeout <= 60:
        raise ValueError("bounded phase, canonical request UUID and timeout required")
    for key in ("kernel", "initramfs"):
        if _sha(fixture[key]) != fixture[key + "_sha256"]:
            raise FixtureUnavailable("fixture payload changed after assembly")
    source_image = read_regular(Path(image), 128 * 1024 * 1024)
    source_sha = hashlib.sha256(source_image).hexdigest()
    output = Path(output_dir)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    disk = output / "disk.ext4"
    disk.write_bytes(source_image)
    command = [
        "qemu-system-aarch64",
        "-machine",
        "virt,gic-version=3",
        "-accel",
        "tcg,thread=single",
        "-cpu",
        "cortex-a53",
        "-m",
        "512M",
        "-smp",
        "1",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "stdio",
        "-net",
        "none",
        "-kernel",
        fixture["kernel"],
        "-initrd",
        fixture["initramfs"],
        "-append",
        f"console=ttyAMA0 rdinit=/init panic=-1 ac.phase={phase} ac.request={request_id}",
        "-drive",
        f"if=none,id=storage,format=raw,cache=writeback,file={disk}",
        "-device",
        "virtio-blk-device,drive=storage",
    ]
    outer_start_ns = time.monotonic_ns()
    ack_received_ns = None
    sigkill_sent_ns = None
    body = bytearray()
    checkpoint = None
    recovery = None
    start = time.monotonic()
    crash = False
    reason = None
    observed_bytes = 0
    process = None
    descriptor = os.open(output / "uart.log", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb", buffering=0) as uart, selectors.DefaultSelector() as selector:
        _write_once(
            output / "intent.json",
            {
                "stage": "prepared-not-completed",
                "request_id": request_id,
                "phase": phase,
                "command": command,
                "input_image_sha256": source_sha,
                "kernel_sha256": fixture["kernel_sha256"],
                "initramfs_sha256": fixture["initramfs_sha256"],
                "helper_source_sha256": _sha(__file__),
                "outer_start_ns": str(outer_start_ns),
                "timeout_seconds": timeout,
                "uart_limit_bytes": MAX_OUTPUT,
                "qualification": "not-assessed",
            },
        )

        def retain(chunk):
            nonlocal observed_bytes, reason
            observed_bytes += len(chunk)
            bounded = chunk[: max(0, MAX_OUTPUT - len(body))]
            # Persist each observed prefix before parsing or another wait.
            if uart.write(bounded) != len(bounded):
                raise OSError("short UART evidence write; partial file retained")
            body.extend(bounded)
            if observed_bytes > MAX_OUTPUT:
                reason = "output-limit"

        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=_parent_death,
            )
            os.set_blocking(process.stdout.fileno(), False)
            _write_once(
                output / "process-identity.json",
                {
                    "stage": "launched-not-completed",
                    "request_id": request_id,
                    "pid": process.pid,
                    "process_start": process_start(process.pid),
                    "parent_pid": os.getpid(),
                    "helper_source_sha256": _sha(__file__),
                },
            )
            selector.register(process.stdout, selectors.EVENT_READ)
            while process.poll() is None:
                if time.monotonic() - start > timeout:
                    reason = "timed-out"
                    break
                for key, _ in selector.select(0.1):
                    chunk = os.read(key.fileobj.fileno(), 65536)
                    if not chunk:
                        continue
                    retain(chunk)
                    if reason:
                        break
                    for line in _complete_uart_lines(body):
                        for prefix, label in (
                            ("AC_STORAGE_CHECKPOINT=", "checkpoint"),
                            ("AC_STORAGE_RECOVERY=", "recovery"),
                        ):
                            # strace quotes user write buffers; only a raw UART
                            # line beginning with the marker admits the boundary.
                            value = _uart_marker(line, prefix, request_id, phase)
                            if value is not None:
                                if label == "checkpoint":
                                    checkpoint = value
                                    if ack_received_ns is None:
                                        ack_received_ns = time.monotonic_ns()
                                else:
                                    recovery = value
                    if phase != "recover" and checkpoint is not None:
                        try:
                            attempted_at = time.monotonic_ns()
                            os.killpg(process.pid, signal.SIGKILL)
                            sigkill_sent_ns = attempted_at
                        except ProcessLookupError:
                            pass
                        crash = True
                        break
                if reason or crash:
                    break
        finally:
            if process is not None:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.wait(timeout=5)
                # Nonblocking drain remains finite even if an unexpected
                # descendant holds the pipe; the outer supervisor owns it.
                for _ in range(MAX_OUTPUT // 65536 + 2):
                    try:
                        tail = os.read(process.stdout.fileno(), 65536)
                    except BlockingIOError:
                        break
                    if not tail:
                        break
                    retain(tail)
                    if reason == "output-limit":
                        break
                process.stdout.close()
            uart.flush()
            os.fsync(uart.fileno())
    outer_end_ns = time.monotonic_ns()
    raw = bytes(body)
    if phase == "recover":
        for line in _complete_uart_lines(raw):
            candidate = _uart_marker(line, "AC_STORAGE_RECOVERY=", request_id, phase)
            if candidate is not None:
                recovery = candidate
    workload_exited_zero = "AC_STORAGE_WORKLOAD_EXIT=0" in raw.decode(errors="replace").splitlines()
    untouched = _sha(image, 128 * 1024 * 1024) == source_sha
    retained_sha = _sha(disk, 128 * 1024 * 1024)
    actual_sigkill = crash and process.returncode == -signal.SIGKILL
    completed = (
        reason is None
        and untouched
        and (
            crash and process.returncode == -signal.SIGKILL
            if phase != "recover"
            else recovery is not None and workload_exited_zero and process.returncode == 0
        )
    )
    record = {
        "status": "completed" if completed else "inconclusive",
        "reason": reason,
        "phase": phase,
        "request_id": request_id,
        "command": command,
        "qemu_binary_sha256": _sha(shutil.which(command[0])),
        "process_returncode": process.returncode,
        "native_process": {
            "command": command,
            "returncode": process.returncode,
            "direct_child_reaped": process.poll() is not None,
            "descendant_cleanup": "outer native supervisor obligation",
        },
        "checkpoint": checkpoint,
        "recovery": recovery,
        "matched_ack_marker": checkpoint,
        "actual_sigkill": actual_sigkill,
        "uart_records": [value for value in (checkpoint, recovery) if value is not None],
        "crash_injected_after_marker": crash,
        "input_image_sha256": source_sha,
        "input_image_unchanged": untouched,
        "retained_image": str(disk),
        "retained_image_sha256": retained_sha,
        "image_path": str(disk),
        "image_sha256": retained_sha,
        "uart_path": str(output / "uart.log"),
        "uart_sha256": hashlib.sha256(raw).hexdigest(),
        "uart_observed_bytes": observed_bytes,
        "uart_retained_bytes": len(raw),
        "output_truncated": observed_bytes > MAX_OUTPUT,
        "intent_path": str(output / "intent.json"),
        "process_identity_path": str(output / "process-identity.json"),
        "outer_clock": {
            "domain": "guest-supervisor-monotonic",
            "start_ns": str(outer_start_ns),
            "ack_received_ns": str(ack_received_ns) if ack_received_ns is not None else None,
            "sigkill_sent_ns": str(sigkill_sent_ns) if sigkill_sent_ns is not None else None,
            "end_ns": str(outer_end_ns),
            "elapsed_seconds": time.monotonic() - start,
            "inner_outer_synchronization": "not assumed; matching UART marker gives a causal edge only",
        },
        "kernel_sha256": fixture["kernel_sha256"],
        "initramfs_sha256": fixture["initramfs_sha256"],
        "target_kind": "emulated",
        "evidence_plane": "execution-receipt",
        "execution_kind": "native-emulated",
        "qualification": "not-assessed",
        "helper_source_sha256": _sha(__file__),
        "scope": "actual inner Linux CPython/syscall/ext4/Virtio execution; durability requires independent crash-image oracle; no physical power-loss claim",
    }
    _write_once(output / "receipt.json", record)
    return record
