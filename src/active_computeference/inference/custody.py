"""Bounded native transport custody, separate from inference or qualification.

Mutable attempt files are never immutable file references. Normal completion or
explicit recovery publishes their actual bytes through the existing Store CAS.
"""

from __future__ import annotations

import base64
import hashlib
import os
import selectors
import signal
import stat
import subprocess
import time
import uuid
from pathlib import Path

from ..files import read_regular
from ..paths import state_root
from ..store import Store, canonical, digest, now, process_start
from .json_protocol import loads as native_json

JOURNAL_SCHEMA = "active-computeference.inference-journal.v1"
MAX_JOURNAL = 4 * 1024 * 1024
MAX_STDOUT = 16 * 1024 * 1024
MAX_STDERR = 4 * 1024 * 1024
MAX_REQUEST = 2 * 1024 * 1024
TERMINATION_GRACE = 2.0
# An operation worker must exit before another native attempt if original
# descendants cannot be ruled out. This marker is deliberately process-local:
# clearing it would require external containment/liveness evidence, not a retry.
_QUARANTINE = None


def _boot():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return None


def _private(path):
    if path.is_symlink():
        raise ValueError("native custody refuses directory symlinks")
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("native custody directory must be privately owned")
    return path


def _write_new(path, payload):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _refs(keys):
    return {
        "schema_version": "1.0.0",
        "artifacts": [{"sha256": key, "role": role} for role, key in keys],
        "files": [],
    }


def _alive(pid, identity, boot):
    current_boot = _boot()
    if type(pid) is not int or pid <= 0 or current_boot is None or boot is None:
        return None
    if current_boot != boot:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return None
    current = process_start(pid)
    return None if current is None or identity is None else current == identity


def _source(command):
    paths = list(Path(__file__).parent.glob("*.py"))
    if command and Path(command[-1]).name == "worker.jl":
        project = Path(command[-1]).parent
        paths.extend(project / name for name in ("worker.jl", "models.jl", "Project.toml", "Manifest.toml"))
    return {
        str(path.resolve()): hashlib.sha256(read_regular(path, 16 * 1024 * 1024)).hexdigest()
        for path in paths
    }


class Attempt:
    def __init__(self, request, command, timeout, *, store=None):
        self.store = store or Store(state_root())
        self.id = str(uuid.uuid4())
        self.path = _private(_private(self.store.root / "inference-attempts") / self.id)
        self.request = request
        raw = canonical(request)
        if len(raw) > MAX_REQUEST:
            raise ValueError("native request exceeds its byte budget")
        _write_new(self.path / "request.json", raw)
        _write_new(self.path / "journal.jsonl", b"")
        self.request_artifact = self.store.publish(request)
        self.intent = {
            "schema_version": "active-computeference.inference-attempt.v1",
            "attempt_id": self.id,
            "created_at": now(),
            "outcome": "admitted-not-completed",
            "backend": "rxinfer" if command and Path(command[-1]).name == "worker.jl" else "numpyro",
            "owner_pid": os.getpid(),
            "owner_start": process_start(os.getpid()),
            "boot_id": _boot(),
            "total_timeout_seconds": timeout,
            "request_sha256": digest(request),
            "request_artifact": self.request_artifact,
            "normalized_model_sha256": digest(
                {"family": request["family"], "parameters": request["parameters"]}
            ),
            "normalized_input_sha256": digest(request.get("observations", [])),
            "gnn_authority": "numeric facade binds normalized parameters/data; original parsed GNN document and semantic identity remain in the enclosing fit/compare record, never inferred from a filename",
            "source_files": _source(command),
            "command": list(command),
            "mutable_attempt_directory": str(self.path),
            "scope": "native transport custody only; not a successful execution or qualification",
            "evidence_references": _refs([("native-request", self.request_artifact)]),
        }
        self.intent_record = self.store.add_record("NativeInferenceAttempt", self.intent)
        self.intent_artifact = self.store.record(self.intent_record)["digest"]
        self.events = []
        self.event_artifacts = []
        self.prefix = b""

    def journal(self, *, stable=False):
        path = self.path / "journal.jsonl"
        if stable:
            raw = read_regular(path, MAX_JOURNAL)
        else:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_JOURNAL:
                    raise ValueError("native journal exceeds its bounded regular-file contract")
                raw = stream.read(info.st_size)
                after = os.fstat(stream.fileno())
                if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
                    raise ValueError("native journal identity changed")
        complete = raw[: raw.rfind(b"\n") + 1]
        if not complete.startswith(self.prefix):
            raise ValueError("native journal is not append-only")
        lines = complete[len(self.prefix) :].splitlines()
        if len(lines) + len(self.events) > 64:
            raise ValueError("native journal event budget exceeded")
        factors = (
            len(self.request["parameters"]["alpha"])
            if self.request["family"] == "contextual_beta_bernoulli"
            else 1
        )
        worker_path = self.path / "worker.json"
        worker = native_json(read_regular(worker_path, 8192)) if worker_path.exists() else None
        if worker is not None and (
            not isinstance(worker, dict)
            or type(worker.get("pid")) is not int
            or worker["pid"] <= 0
            or (worker.get("start") is not None and not isinstance(worker["start"], str))
            or (worker.get("boot_id") is not None and not isinstance(worker["boot_id"], str))
        ):
            raise ValueError("native worker identity is malformed")
        offset = len(self.events)
        for index, line in enumerate(lines, start=offset):
            event = native_json(line)
            context = index // 2
            expected = "factor_intent" if index % 2 == 0 else "factor_result"
            if (
                not isinstance(event, dict)
                or type(event.get("sequence")) is not int
                or event["sequence"] != index
                or type(event.get("context_index")) is not int
                or event["context_index"] != context
                or context >= factors
                or event.get("event") != expected
                or event.get("schema_version") != JOURNAL_SCHEMA
                or event.get("attempt_id") != self.id
                or type(event.get("seed")) is not int
                or event["seed"] != (self.request["seed"] + context) % 2**32
                or event.get("parent_model_sha256") != self.request.get("parent_model_sha256")
                or event.get("parent_input_sha256") != self.request.get("parent_input_sha256")
                or type(event.get("worker_pid")) is not int
                or event["worker_pid"] <= 0
                or type(event.get("monotonic_ns")) is not int
                or event["monotonic_ns"] < 0
                or not isinstance(event.get("worker_start"), str)
                or not isinstance(event.get("boot_id"), str)
                or (expected == "factor_result") != ("result" in event)
                or (expected == "factor_result" and not isinstance(event["result"], dict))
                or (worker is not None and event["worker_pid"] != worker["pid"])
                or (
                    worker is not None
                    and worker["start"] is not None
                    and event["worker_start"] != worker["start"]
                )
                or (
                    worker is not None
                    and worker["boot_id"] is not None
                    and event["boot_id"] != worker["boot_id"]
                )
            ):
                raise ValueError("native journal event identity/order mismatch")
            key = self.store.publish(event)
            self.events.append(event)
            self.event_artifacts.append(key)
            self.store.add_record(
                "NativeInferenceFactorEvent",
                {
                    "attempt_id": self.id,
                    "event": event["event"],
                    "context_index": context,
                    "outcome": "observed-event-only; aggregate not established",
                    "evidence_references": _refs(
                        [("attempt-intent", self.intent_artifact), ("native-factor-event", key)]
                    ),
                },
            )
        self.prefix = complete
        return raw

    def finish(self, *, outcome, returncode, reason=None, process=None):
        journal_error = None
        try:
            self.journal(stable=True)
        except (ValueError, OSError, TypeError) as error:
            journal_error = str(error)
        keys = [("attempt-intent", self.intent_artifact), ("native-request", self.request_artifact)]
        streams = {}
        for name, limit in (
            ("stdout.bin", MAX_STDOUT + 65536),
            ("stderr.bin", MAX_STDERR + 65536),
            ("journal.jsonl", MAX_JOURNAL),
            ("transport-request.json", MAX_REQUEST),
        ):
            path = self.path / name
            if not path.exists():
                continue
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("native output must remain a regular file")
                raw = stream.read(limit)
            envelope = {
                "kind": "NativeBackendBytes",
                "path": name,
                "encoding": "base64",
                "payload": base64.b64encode(raw).decode(),
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "observed_file_bytes": info.st_size,
                "truncated": info.st_size > len(raw),
                "original_retained_path": str(path),
            }
            key = self.store.publish(envelope)
            keys.append((name, key))
            streams[name] = {
                "artifact": key,
                "captured_bytes": len(raw),
                "observed_file_bytes": info.st_size,
                "truncated": info.st_size > len(raw),
            }
        keys.extend(("native-factor-event", key) for key in self.event_artifacts)
        body = {
            "schema_version": "active-computeference.inference-custody.v1",
            "attempt_id": self.id,
            "intent_record_id": self.intent_record,
            "outcome": outcome,
            "returncode": returncode,
            "reason": reason,
            "journal_error": journal_error,
            "factor_result_messages_observed": sum(e["event"] == "factor_result" for e in self.events),
            "streams": streams,
            "process": process,
            "completed_at": now(),
            "evidence_references": _refs(keys),
            "qualification": "not_claimed",
        }
        record = self.store.add_record("NativeInferenceCustody", body)
        return {
            "attempt_id": self.id,
            "intent_record_id": self.intent_record,
            "custody_record_id": record,
            "evidence_references": _refs([("native-inference-custody", self.store.record(record)["digest"])]),
        }


def recover_attempt(record_id, *, store=None):
    """Seal surviving bytes only after both original process identities are dead.

    This pure custody API never executes, resumes, or successfully completes an
    inference. Missing liveness/worker identity keeps recovery inconclusive.
    """
    store = store or Store(state_root())
    record = store.record(record_id)
    if record["kind"] != "NativeInferenceAttempt":
        raise ValueError("original inference attempt intent required")
    intent = record["record"]
    identity = str(uuid.UUID(intent["attempt_id"]))
    if identity != intent["attempt_id"]:
        raise ValueError("invalid attempt identity")
    path = store.root / "inference-attempts" / identity
    if not path.is_dir():
        raise ValueError("original attempt directory is absent")
    path = _private(_private(store.root / "inference-attempts") / identity)
    request = native_json(read_regular(path / "request.json", MAX_REQUEST))
    if digest(request) != intent["request_sha256"] or request != store.artifact(intent["request_artifact"]):
        raise ValueError("original attempt request identity changed")
    worker = (
        native_json(read_regular(path / "worker.json", 8192)) if (path / "worker.json").exists() else None
    )
    if worker is not None and (
        not isinstance(worker, dict)
        or type(worker.get("pid")) is not int
        or worker["pid"] <= 0
        or not isinstance(worker.get("start"), str)
        or not isinstance(worker.get("boot_id"), str)
    ):
        return {
            "status": "inconclusive",
            "attempt_id": identity,
            "reason": "original worker identity is malformed; retained bytes are unchanged",
        }
    owner_alive = _alive(intent["owner_pid"], intent["owner_start"], intent["boot_id"])
    worker_alive = _alive(worker["pid"], worker["start"], worker["boot_id"]) if worker else None
    if owner_alive is not False or worker_alive is not False:
        return {
            "status": "inconclusive",
            "attempt_id": identity,
            "reason": "both original owner and worker deaths must be confirmed",
            "owner_alive": owner_alive,
            "worker_alive": worker_alive,
        }
    # A dead leader alone cannot establish that a surviving descendant stopped
    # appending. Recovery never signals a possibly reused group identifier.
    current_boot = _boot()
    group_absent = current_boot is not None and current_boot != worker["boot_id"]
    if not group_absent:
        try:
            os.killpg(worker["pid"], 0)
        except ProcessLookupError:
            group_absent = True
        except OSError:
            pass
    if not group_absent:
        return {
            "status": "inconclusive",
            "attempt_id": identity,
            "reason": "original process-group absence is unconfirmed; retained bytes are unchanged",
        }
    attempt = Attempt.__new__(Attempt)
    attempt.store, attempt.id, attempt.path, attempt.request, attempt.intent = (
        store,
        identity,
        path,
        request,
        intent,
    )
    attempt.intent_record, attempt.intent_artifact, attempt.request_artifact = (
        record_id,
        record["digest"],
        intent["request_artifact"],
    )
    attempt.events, attempt.event_artifacts, attempt.prefix = [], [], b""
    return {
        "status": "interrupted",
        "posterior": None,
        **attempt.finish(
            outcome="interrupted-incomplete",
            returncode=None,
            reason="confirmed original owner and worker disappearance; actual surviving prefix only",
        ),
    }


def launch(command, request, environment, timeout, *, store=None):
    """Capture exact bounded bytes and incrementally retain journal events."""
    global _QUARANTINE
    from ..lab import is_guest

    if not is_guest():
        raise RuntimeError("native process capture requires the admitted lab guest")
    if _QUARANTINE is not None:
        return {
            "stdout": b"",
            "stderr": b"",
            "returncode": None,
            "reason": "cleanup-unconfirmed-quarantine",
            "events": [],
            "custody": _QUARANTINE,
            "process": {
                "pid": None,
                "returncode": None,
                "total_timeout_seconds": timeout,
                "launch_blocked": True,
                "cleanup_confirmed": False,
                "reason": "prior native cleanup is unconfirmed; operation worker must exit before a new attempt",
            },
        }
    attempt = Attempt(request, command, timeout, store=store)
    env = {
        **environment,
        "AC_RXINFER_JOURNAL": str(attempt.path / "journal.jsonl"),
        "AC_RXINFER_ATTEMPT_ID": attempt.id,
    }
    request = (
        {**request, "attempt_id": attempt.id}
        if request.get("protocol_version", "").endswith("contextual-batch.v1")
        else request
    )
    # The journal identity is transport metadata; original model/input identity
    # remains in the immutable admitted request, including each factor's seed.
    raw = canonical(request)
    started = time.monotonic_ns()
    reason, returncode, worker, transport_error = None, None, None, None
    termination_deadline, draining, group_absent = None, None, None
    streams_drained, leader_dead, termination_sent = False, False, False

    def terminate_group():
        nonlocal termination_sent, group_absent, transport_error
        if termination_sent or worker is None:
            return
        termination_sent = True
        try:
            # The session leader may have already exited while a descendant
            # retains its group and inherited pipes. Do not limit this to a
            # currently live leader.
            os.killpg(worker.pid, signal.SIGKILL)
        except ProcessLookupError:
            group_absent = True
        except OSError as error:
            transport_error = {
                "type": type(error).__name__,
                "errno": error.errno,
                "message": str(error)[:4000],
            }

    counts = {"stdout": 0, "stderr": 0}
    with (attempt.path / "request.json").open("rb") as input_stream:
        # Batch attempt_id must reach Julia while preserving the original request
        # CAS separately; its exact transport bytes get their own retained file.
        if raw != read_regular(attempt.path / "request.json", MAX_REQUEST):
            _write_new(attempt.path / "transport-request.json", raw)
            input_stream.close()
            input_stream = (attempt.path / "transport-request.json").open("rb")
        streams = {
            name: os.fdopen(
                os.open(
                    attempt.path / (name + ".bin"),
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                ),
                "wb",
            )
            for name in counts
        }
        try:
            worker = subprocess.Popen(
                command,
                stdin=input_stream,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                start_new_session=True,
            )
            identity = {"pid": worker.pid, "start": process_start(worker.pid), "boot_id": _boot()}
            _write_new(attempt.path / "worker.json", canonical(identity))
            deadline = started / 1_000_000_000 + timeout
            with selectors.DefaultSelector() as selector:
                for name, stream in (("stdout", worker.stdout), ("stderr", worker.stderr)):
                    os.set_blocking(stream.fileno(), False)
                    selector.register(stream, selectors.EVENT_READ, name)
                while selector.get_map() or worker.poll() is None:
                    for key, _ in selector.select(0.02):
                        block = os.read(key.fileobj.fileno(), 65536)
                        if not block:
                            selector.unregister(key.fileobj)
                            continue
                        name = key.data
                        streams[name].write(block)
                        streams[name].flush()
                        os.fsync(streams[name].fileno())
                        counts[name] += len(block)
                        if counts[name] > (MAX_STDOUT if name == "stdout" else MAX_STDERR):
                            reason = reason or "output-limit"
                            selector.unregister(key.fileobj)
                            key.fileobj.close()
                    try:
                        attempt.journal()
                    except (ValueError, OSError, TypeError):
                        reason = reason or "invalid-journal"
                    current = time.monotonic()
                    if current >= deadline:
                        reason = reason or "timeout"
                    if reason and termination_deadline is None:
                        terminate_group()
                        termination_deadline = current + TERMINATION_GRACE
                    if worker.poll() is not None and draining is None:
                        draining = current + TERMINATION_GRACE
                    if draining is not None and current >= draining and selector.get_map():
                        reason = reason or "stream-drain-unconfirmed"
                        if termination_deadline is None:
                            terminate_group()
                            termination_deadline = current + TERMINATION_GRACE
                    if termination_deadline is not None and current >= termination_deadline:
                        break
                streams_drained = not selector.get_map()
                returncode = worker.wait(timeout=TERMINATION_GRACE)
        except FileNotFoundError:
            reason = "runtime-unavailable"
        except OSError as error:
            reason = "launch-or-io-error"
            transport_error = {
                "type": type(error).__name__,
                "errno": error.errno,
                "message": str(error)[:4000],
            }
        except subprocess.TimeoutExpired:
            reason = reason or "worker-death-unconfirmed"
        finally:
            if worker is not None:
                if worker.poll() is None:
                    terminate_group()
                try:
                    returncode = worker.wait(timeout=TERMINATION_GRACE)
                    leader_dead = True
                except subprocess.TimeoutExpired:
                    reason = reason or "worker-death-unconfirmed"
                # EOF and a dead leader do not prove the original process
                # group is absent. Confirm it independently. Even ESRCH cannot
                # exclude a deliberately escaped descendant; this is a fixed
                # worker transport, not an arbitrary-process sandbox.
                if group_absent is not True:
                    try:
                        os.killpg(worker.pid, 0)
                        group_absent = False
                    except ProcessLookupError:
                        group_absent = True
                    except OSError:
                        group_absent = None
                if group_absent is not True and not termination_sent:
                    terminate_group()
                    # No unbounded wait and no assumption that SIGKILL implies
                    # immediate death. Block later native work if unconfirmed.
                    try:
                        os.killpg(worker.pid, 0)
                        group_absent = False
                    except ProcessLookupError:
                        group_absent = True
                    except OSError:
                        group_absent = None
            for stream in streams.values():
                stream.close()
            if worker is not None:
                for stream in (worker.stdout, worker.stderr):
                    stream.close()
            input_stream.close()
    duration = time.monotonic_ns() - started
    metadata = {
        "pid": worker.pid if worker else None,
        "returncode": returncode,
        "total_timeout_seconds": timeout,
        "duration_ns": duration,
        "duration_scope": "before native process launch through bounded stream drainage; final CAS sealing excluded",
        "clock_domain": "Python.monotonic_ns:boot="
        + str(_boot())
        + ":owner_pid="
        + str(attempt.intent["owner_pid"])
        + ":owner_start="
        + str(attempt.intent["owner_start"]),
        "output_bytes": counts,
        "transport_error": transport_error,
        "termination_signal_sent": termination_sent,
        "termination_grace_seconds": TERMINATION_GRACE,
        "leader_death_confirmed": leader_dead if worker else None,
        "process_group_absent": group_absent,
        "streams_drained": streams_drained if worker else None,
        "cleanup_confirmed": (leader_dead and group_absent is True and streams_drained) if worker else True,
        "cleanup_scope": "launched fixed worker process group and inherited output pipes; escaped sessions are not independently enumerated",
    }
    if worker is not None and not metadata["cleanup_confirmed"]:
        reason = reason or "cleanup-unconfirmed"
    receipt = attempt.finish(
        outcome="process-completed" if reason is None and returncode == 0 else "incomplete",
        returncode=returncode,
        reason=reason,
        process=metadata,
    )
    if worker is not None and not metadata["cleanup_confirmed"]:
        _QUARANTINE = receipt
    stdout = (
        read_regular(attempt.path / "stdout.bin", MAX_STDOUT + 65536)
        if counts["stdout"] <= MAX_STDOUT + 65536
        else b""
    )
    stderr = (
        read_regular(attempt.path / "stderr.bin", MAX_STDERR + 65536)
        if counts["stderr"] <= MAX_STDERR + 65536
        else b""
    )
    return {
        "stdout": stdout,
        "stderr": stderr,
        "returncode": returncode,
        "reason": reason,
        "events": attempt.events,
        "custody": receipt,
        "process": metadata,
    }


def retain_timeout(request, command, timeout, error, *, store=None):
    """Retain the actual TimeoutExpired fields without decoding or inventing bytes."""
    attempt = Attempt(request, command, timeout, store=store)
    for name, value in (("stdout.bin", error.stdout), ("stderr.bin", error.stderr)):
        raw = value.encode() if isinstance(value, str) else value if isinstance(value, bytes) else b""
        _write_new(attempt.path / name, raw)
    return attempt.finish(
        outcome="timed-out",
        returncode=None,
        reason="TimeoutExpired; retained exactly the partial bytes supplied by subprocess, not a complete-output claim",
    )
