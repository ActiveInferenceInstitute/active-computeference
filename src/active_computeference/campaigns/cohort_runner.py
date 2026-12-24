"""Typed host-side cohort runner, coverage binding and retention contracts.

This module supersedes the scratch controller selectors (strict-native-cohort,
run-fresh-cohort, retain-current-cohort-coverage, combine-coverage-audit and the
terminal capture selectors) with one typed configuration. Every path comes from
the frozen configuration or CLI; nothing names a historical scratch directory.

Separate facts stay separate:

* a phase outcome (passed/failed/inconclusive/unopened),
* the controller process exit code, timeout and owned-group cleanup,
* portable export status (including the 256 MiB per-shard refusal),
* CAS capture status, and
* retry exhaustion or an ambiguous one-time dispatch intent.

None of them is derived from another, and no compatibility exit code is reused
for more than one meaning. Native work still runs only on the dedicated VM via
the configured transport; host code here is orchestration, file and schema
logic only.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import os
import re
import signal
import sqlite3
import stat
import subprocess
import time
import uuid
from collections import defaultdict
from contextlib import closing
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable

from ..files import read_regular
from ..json_codec import canonical, digest, loads

SCHEMA_VERSION = "active-computeference.cohort-runner.v1"
SHARD_EXPORT_LIMIT = 268_435_456  # standard portable export cap per shard (256 MiB)
COVERAGE_INPUT_LIMIT = 64
COVERAGE_AUDIT_SQLITE_BYTES = 64 * 1024 * 1024  # audit/remerge read bound
COVERAGE_TRANSFER_SQLITE_BYTES = 32 * 1024 * 1024  # retention transfer bound (coverage_record)
RECEIPT_BYTES = 1024 * 1024
CONFIG_BYTES = 4 * 1024 * 1024
LOG_BYTES = 64 * 1024 * 1024
COVERAGE_THRESHOLD = 90
PACKAGE = "src/active_computeference/"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")

# Reviewed upper bounds (seconds) from the Wave 1 design; a plan may lower them.
DEFAULT_TIMEOUTS = {
    "admission": 1000,
    "profile": 11500,
    "composition": 2600,
    "coverage_retention": 1000,
    "assessment": 1300,
    "inspection": 300,
    "terminal_capture": 300,
}
REVIEWED_PROFILE_ORDER = ("S08", "S16", "S06", "H10", "H11", "S01", "S03")
COMPOSITIONS = ("request", "storage", "dma", "boot", "retry")


class RunnerError(ValueError):
    """A typed contract refused its input; no partial success is implied."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RunnerError(message)


# --------------------------------------------------------------------------
# Enumerations: each fact has its own type.


class PhaseKind(enum.StrEnum):
    ADMISSION = "admission"
    FIT = "fit"
    VALIDATION = "validation"
    HELDOUT = "heldout"
    COMPOSITION = "composition"
    COVERAGE_RETENTION = "coverage_retention"
    ASSESSMENT = "assessment"
    TERMINAL_CAPTURE = "terminal_capture"


class PhaseOutcome(enum.StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    UNOPENED = "unopened"


class ExportStatus(enum.StrEnum):
    VERIFIED = "verified"
    SIZE_REFUSED = "size_refused"
    FAILED = "failed"
    NOT_REQUESTED = "not_requested"


class CasStatus(enum.StrEnum):
    VERIFIED = "verified"
    REFUSED = "refused"
    NOT_REQUESTED = "not_requested"


class CleanupStatus(enum.StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    UNAVAILABLE = "unavailable"


class Dispatch(enum.StrEnum):
    COMPLETED = "completed"  # the one original attempt returned a reply
    AMBIGUOUS = "ambiguous"  # intent opened, no completion: inspect the Store, never redispatch
    RETRY_EXHAUSTED = "retry_exhausted"
    NOT_DISPATCHED = "not_dispatched"


class StoreRole(enum.StrEnum):
    SCIENTIFIC = "scientific"
    DIAGNOSTIC = "diagnostic"
    INSTRUMENTED = "instrumented"
    HOST_VERIFICATION = "host-verification"


class TerminalExit(enum.IntEnum):
    """Distinct compatibility exits; RC=2 is never reused for several meanings."""

    ACCEPTED = 0
    INVALID = 1
    SCIENTIFIC_NOT_ACCEPTED = 3
    CUSTODY_NOT_ACCEPTED = 4
    RETRY_EXHAUSTED = 5
    AMBIGUOUS_INTENT = 6
    CLEANUP_UNVERIFIED = 7
    TIMED_OUT = 124


# --------------------------------------------------------------------------
# Digest types. Equal hex strings of different kinds never compare equal.


@dataclasses.dataclass(frozen=True)
class _Digest:
    value: str

    def __post_init__(self):
        require(type(self.value) is str and _SHA256.fullmatch(self.value) is not None,
                type(self).__name__ + " requires a lowercase SHA-256")

    def __str__(self) -> str:
        return self.value


@dataclasses.dataclass(frozen=True)
class ReplyDigest(_Digest):
    """CAS key Store.finish assigns to the stored operation reply envelope."""


@dataclasses.dataclass(frozen=True)
class RecordBodyDigest(_Digest):
    """CAS key of a typed record body (Store.records.digest)."""


@dataclasses.dataclass(frozen=True)
class RawCasDigest(_Digest):
    """CAS key of a raw native collection a worker published itself."""


@dataclasses.dataclass(frozen=True)
class FileDigest(_Digest):
    """SHA-256 of exact file bytes on disk."""


def _typed(value, kind):
    if type(value) is not kind:
        raise TypeError(f"expected {kind.__name__}, received {type(value).__name__}")
    return value


# --------------------------------------------------------------------------
# File and store bindings.


@dataclasses.dataclass(frozen=True)
class FileBinding:
    path: str
    bytes: int
    sha256: FileDigest

    @classmethod
    def read(cls, path: Path | str, maximum: int) -> tuple["FileBinding", bytes]:
        path = Path(path)
        require(path.is_absolute(), "file binding requires an absolute path")
        payload = read_regular(path, maximum)
        return cls(str(path), len(payload), FileDigest(hashlib.sha256(payload).hexdigest())), payload

    def verify(self, maximum: int) -> bytes:
        current, payload = FileBinding.read(self.path, maximum)
        require(current == self, "bound file changed: " + self.path)
        return payload

    def as_json(self) -> dict:
        return {"path": self.path, "bytes": self.bytes, "sha256": str(self.sha256)}


@dataclasses.dataclass(frozen=True)
class StoreBinding:
    role: StoreRole
    root: str
    admission_id: str | None = None

    def observe(self) -> dict:
        root = Path(self.root)
        require(root.is_absolute() and not root.is_symlink(), "store root must be an absolute non-link path")
        info = os.lstat(root)
        require(stat.S_ISDIR(info.st_mode), "store root must be an ordinary directory")
        require(stat.S_IMODE(info.st_mode) == 0o700, "store root must be private mode 0700")
        return {"role": str(self.role), "root": self.root, "device": info.st_dev, "inode": info.st_ino}


def validate_stores(stores: Iterable[StoreBinding]) -> list[dict]:
    """Role-labelled private Stores: distinct roles, roots, inodes; no nesting."""
    stores = list(stores)
    require(stores, "at least one Store binding is required")
    roles = [store.role for store in stores]
    require(len(set(roles)) == len(roles), "each Store role may be bound once")
    observed = [store.observe() for store in stores]
    identities = {(item["device"], item["inode"]) for item in observed}
    require(len(identities) == len(observed), "Store roots alias the same directory")
    roots = [Path(store.root).resolve() for store in stores]
    for left in roots:
        for right in roots:
            require(left == right or not left.is_relative_to(right), "Store roots may not nest")
    for store in stores:
        if store.role is StoreRole.SCIENTIFIC:
            require(store.admission_id is not None and _UUID.fullmatch(store.admission_id) is not None,
                    "scientific Store requires its admission UUID")
        else:
            require(store.admission_id is None, "only the scientific Store carries an admission")
    return observed


# --------------------------------------------------------------------------
# Typed configuration: strict fields, explicit paths, no historical defaults.


def _strict(data, required: set[str], optional: set[str], label: str) -> dict:
    require(isinstance(data, dict), label + " must be a JSON object")
    unknown = set(data) - required - optional
    require(not unknown, label + " has unknown fields: " + ", ".join(sorted(unknown)))
    missing = required - set(data)
    require(not missing, label + " lacks fields: " + ", ".join(sorted(missing)))
    return data


def _absolute(value, label) -> str:
    require(isinstance(value, str) and Path(value).is_absolute() and ".." not in Path(value).parts,
            label + " must be an absolute path without parent segments")
    return value


@dataclasses.dataclass(frozen=True)
class GuestBinding:
    instance: str
    ssh_config: str
    host_alias: str
    project: str
    python: str
    python_version: str
    architecture: str
    boot_id: str
    source_sha256: str

    @classmethod
    def parse(cls, data) -> "GuestBinding":
        fields = {f.name for f in dataclasses.fields(cls)}
        data = _strict(data, fields, set(), "guest")
        for name in ("instance", "host_alias"):
            require(isinstance(data[name], str) and _NAME.fullmatch(data[name]) is not None,
                    "guest " + name + " must be a plain name")
        for name in ("ssh_config",):
            _absolute(data[name], "guest " + name)
        for name in ("project", "python"):
            require(isinstance(data[name], str) and PurePosixPath(data[name]).is_absolute()
                    and ".." not in PurePosixPath(data[name]).parts, "guest " + name + " must be absolute")
        require(isinstance(data["python_version"], str)
                and re.fullmatch(r"3\.\d+\.\d+", data["python_version"]) is not None,
                "guest python_version must be exact")
        require(data["architecture"] in {"aarch64", "arm64"}, "guest must be the ARM64 VM")
        require(isinstance(data["boot_id"], str) and _UUID.fullmatch(data["boot_id"]) is not None,
                "guest boot_id must be a UUID")
        require(isinstance(data["source_sha256"], str) and _SHA256.fullmatch(data["source_sha256"]) is not None,
                "guest source_sha256 must be a SHA-256")
        return cls(**data)


@dataclasses.dataclass(frozen=True)
class RetryPolicy:
    """Retries are a separate, explicit protocol decision; default none."""

    max_attempts: int = 1
    retry_on: tuple[str, ...] = ()

    @classmethod
    def parse(cls, data) -> "RetryPolicy":
        data = _strict(data, set(), {"max_attempts", "retry_on"}, "retry")
        attempts = data.get("max_attempts", 1)
        require(type(attempts) is int and 1 <= attempts <= 3, "retry max_attempts must be 1..3")
        retry_on = tuple(data.get("retry_on", ()))
        require(set(retry_on) <= {"transport", "timeout"}, "retry_on supports transport/timeout only")
        require(attempts == 1 or retry_on, "a retry budget requires explicit retry_on reasons")
        return cls(attempts, retry_on)


@dataclasses.dataclass(frozen=True)
class RunnerConfig:
    source_root: str
    source_sha256: str
    output: str
    guest: GuestBinding
    stores: tuple[StoreBinding, ...]
    profiles: tuple[str, ...]
    compositions: tuple[str, ...]
    timeouts: dict
    retry: RetryPolicy
    coverage_receipts: tuple[str, ...]
    coverage_audit: str | None

    @classmethod
    def parse(cls, data) -> "RunnerConfig":
        data = _strict(
            data,
            {"schema_version", "source_root", "source_sha256", "output", "guest", "stores", "profiles"},
            {"compositions", "timeouts", "retry", "coverage_receipts", "coverage_audit"},
            "runner config",
        )
        require(data["schema_version"] == SCHEMA_VERSION, "unsupported runner config schema")
        require(isinstance(data["source_sha256"], str) and _SHA256.fullmatch(data["source_sha256"]) is not None,
                "source_sha256 must be a SHA-256")
        guest = GuestBinding.parse(data["guest"])
        require(guest.source_sha256 == data["source_sha256"], "guest source digest differs from host source")
        stores = []
        require(isinstance(data["stores"], list), "stores must be a list")
        for item in data["stores"]:
            item = _strict(item, {"role", "root"}, {"admission_id"}, "store")
            require(item["role"] in {r.value for r in StoreRole}, "unknown Store role")
            stores.append(StoreBinding(StoreRole(item["role"]), _absolute(item["root"], "store root"),
                                       item.get("admission_id")))
        profiles = tuple(data["profiles"]) if isinstance(data["profiles"], list) else ()
        require(profiles and all(isinstance(p, str) and _NAME.fullmatch(p) for p in profiles),
                "profiles must be a nonempty list of names")
        require(len(set(profiles)) == len(profiles), "profiles must be distinct")
        compositions = tuple(data.get("compositions", COMPOSITIONS))
        require(set(compositions) <= set(COMPOSITIONS) and len(set(compositions)) == len(compositions),
                "compositions must be distinct known campaigns")
        timeouts = dict(DEFAULT_TIMEOUTS)
        supplied = data.get("timeouts", {})
        require(isinstance(supplied, dict) and set(supplied) <= set(DEFAULT_TIMEOUTS),
                "timeouts name unknown phases")
        for name, value in supplied.items():
            require(type(value) is int and 1 <= value <= DEFAULT_TIMEOUTS[name],
                    "timeout " + name + " exceeds the reviewed upper bound")
            timeouts[name] = value
        receipts = tuple(data.get("coverage_receipts", ()))
        require(len(receipts) <= COVERAGE_INPUT_LIMIT, "select at most 64 coverage receipts")
        require(len(set(receipts)) == len(receipts), "coverage receipts must be distinct")
        for receipt in receipts:
            _absolute(receipt, "coverage receipt")
        audit = data.get("coverage_audit")
        if audit is not None:
            _absolute(audit, "coverage audit")
        return cls(
            _absolute(data["source_root"], "source_root"), data["source_sha256"],
            _absolute(data["output"], "output"), guest, tuple(stores), profiles, compositions,
            timeouts, RetryPolicy.parse(data.get("retry", {})), receipts, audit,
        )

    @classmethod
    def load(cls, path: Path | str) -> "RunnerConfig":
        return cls.parse(loads(read_regular(Path(path), CONFIG_BYTES)))

    def as_json(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "source_root": self.source_root,
            "source_sha256": self.source_sha256,
            "output": self.output,
            "guest": dataclasses.asdict(self.guest),
            "stores": [{"role": str(s.role), "root": s.root,
                        **({"admission_id": s.admission_id} if s.admission_id else {})} for s in self.stores],
            "profiles": list(self.profiles),
            "compositions": list(self.compositions),
            "timeouts": dict(sorted(self.timeouts.items())),
            "retry": {"max_attempts": self.retry.max_attempts, "retry_on": list(self.retry.retry_on)},
            "coverage_receipts": list(self.coverage_receipts),
            "coverage_audit": self.coverage_audit,
        }


# --------------------------------------------------------------------------
# Deterministic plan.


@dataclasses.dataclass(frozen=True)
class PhaseSpec:
    key: str
    kind: PhaseKind
    subject: str | None
    timeout: int
    requires: tuple[str, ...]


def order_profiles(profiles: Iterable[str]) -> tuple[str, ...]:
    """Reviewed initial order first, then the remaining profiles sorted."""
    profiles = list(profiles)
    head = [name for name in REVIEWED_PROFILE_ORDER if name in profiles]
    return tuple(head + sorted(set(profiles) - set(head)))


def build_plan(config: RunnerConfig) -> tuple[PhaseSpec, ...]:
    phases = [PhaseSpec("admission", PhaseKind.ADMISSION, None, config.timeouts["admission"], ())]
    first = None
    for profile in order_profiles(config.profiles):
        gate = () if first is None else (first + ":heldout",)
        previous = "admission"
        for kind in (PhaseKind.FIT, PhaseKind.VALIDATION, PhaseKind.HELDOUT):
            key = profile + ":" + kind.value
            phases.append(PhaseSpec(key, kind, profile, config.timeouts["profile"],
                                    ("admission", *gate, *(() if previous == "admission" else (previous,)))))
            previous = key
        first = first or profile
    for campaign in config.compositions:
        phases.append(PhaseSpec("composition:" + campaign, PhaseKind.COMPOSITION, campaign,
                                config.timeouts["composition"], ("admission",)))
    phases.append(PhaseSpec("coverage_retention", PhaseKind.COVERAGE_RETENTION, None,
                            config.timeouts["coverage_retention"], ("admission",)))
    phases.append(PhaseSpec("assessment", PhaseKind.ASSESSMENT, None, config.timeouts["assessment"],
                            ("admission", "coverage_retention")))
    keys = [phase.key for phase in phases]
    require(len(set(keys)) == len(keys), "plan phase keys must be distinct")
    return tuple(phases)


def plan_digest(config: RunnerConfig, plan: tuple[PhaseSpec, ...]) -> str:
    return digest({
        "config": config.as_json(),
        "phases": [{"key": p.key, "kind": str(p.kind), "subject": p.subject, "timeout": p.timeout,
                    "requires": list(p.requires)} for p in plan],
    })


# --------------------------------------------------------------------------
# One-time dispatch intents with exclusive creation and atomic completions.


def _atomic_write(path: Path, value) -> None:
    """Unique temporary, fsync, replace; keep an existing file's mode."""
    payload = canonical(value)
    mode = stat.S_IMODE(os.lstat(path).st_mode) if path.exists() else 0o600
    temporary = path.with_name(".pending-" + uuid.uuid4().hex + "-" + path.name)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), mode)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


@dataclasses.dataclass(frozen=True)
class Intent:
    phase: str
    attempt: int
    intent_id: str
    plan_digest: str
    path: str

    def body(self) -> dict:
        return {"phase": self.phase, "attempt": self.attempt, "intent_id": self.intent_id,
                "plan_digest": self.plan_digest}

    @property
    def sha256(self) -> str:
        return digest(self.body())


class IntentJournal:
    """Exclusive, fsynced intents; absence of a completion is ambiguity, not failure."""

    def __init__(self, directory: Path | str, plan_digest_value: str):
        self.directory = Path(directory)
        require(_SHA256.fullmatch(plan_digest_value) is not None, "journal requires a plan digest")
        self.plan_digest = plan_digest_value
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(not self.directory.is_symlink(), "intent journal may not be a symlink")

    def _name(self, phase: str, attempt: int, suffix: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", phase)
        return self.directory / f"{safe}.attempt-{attempt}.{suffix}.json"

    def open(self, phase: str, attempt: int) -> Intent:
        intent = Intent(phase, attempt, str(uuid.uuid4()), self.plan_digest,
                        str(self._name(phase, attempt, "intent")))
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(intent.path, flags, 0o600)
        except FileExistsError as error:
            raise RunnerError("one-time intent already exists for " + phase + " attempt " + str(attempt)) from error
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(canonical({**intent.body(), "sha256": intent.sha256}))
            stream.flush()
            os.fsync(stream.fileno())
        directory = os.open(self.directory, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return intent

    def complete(self, intent: Intent, result: dict) -> None:
        path = self._name(intent.phase, intent.attempt, "completion")
        require(not path.exists(), "completion already recorded; terminal results are immutable")
        _atomic_write(path, {"intent_id": intent.intent_id, "intent_sha256": intent.sha256,
                             "plan_digest": self.plan_digest, "result": result})

    def attempts(self, phase: str) -> list[dict]:
        rows = []
        attempt = 1
        while self._name(phase, attempt, "intent").exists():
            body = loads(read_regular(self._name(phase, attempt, "intent"), RECEIPT_BYTES))
            require(body.get("plan_digest") == self.plan_digest, "intent belongs to another plan")
            require(body.get("sha256") == digest({k: v for k, v in body.items() if k != "sha256"}),
                    "intent body differs from its recorded hash")
            completion_path = self._name(phase, attempt, "completion")
            completion = (loads(read_regular(completion_path, LOG_BYTES))
                          if completion_path.exists() else None)
            if completion is not None:
                require(completion.get("intent_id") == body["intent_id"]
                        and completion.get("intent_sha256") == body["sha256"],
                        "completion does not reference its exact original intent")
            rows.append({"attempt": attempt, "intent": body, "completion": completion})
            attempt += 1
        return rows


# --------------------------------------------------------------------------
# Owned process execution with group cleanup.


@dataclasses.dataclass(frozen=True)
class ProcessResult:
    pid: int | None
    birth: str | None
    exit_code: int | None
    timed_out: bool
    spawn_error: str | None
    cleanup: CleanupStatus
    escalated: bool
    log: FileBinding | None
    log_truncated: bool

    def as_json(self) -> dict:
        return {
            "pid": self.pid, "birth": self.birth, "exit_code": self.exit_code,
            "timed_out": self.timed_out, "spawn_error": self.spawn_error,
            "cleanup": str(self.cleanup), "escalated": self.escalated,
            "log": None if self.log is None else self.log.as_json(), "log_truncated": self.log_truncated,
        }


def _group_alive(pgid: int) -> bool | None:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return None
    return True


def _reap_group(pgid: int, grace: float, leader: subprocess.Popen | None = None) -> tuple[CleanupStatus, bool]:
    """Signal only the owned group: TERM, bounded grace, then KILL.

    The leader is reaped while waiting: on Darwin a group whose remaining
    members are unreaped zombies answers ``killpg(pgid, 0)`` with EPERM, which
    is reported as unknown (never as clean) unless it resolves within grace.
    """
    escalated = False
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if leader is not None:
            leader.poll()
        alive = _group_alive(pgid)
        if alive is False:
            return CleanupStatus.COMPLETE, escalated
        if alive is None and leader is None:
            return CleanupStatus.UNAVAILABLE, escalated  # no ownership evidence: never signal
        escalated = escalated or sig is signal.SIGKILL
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return CleanupStatus.COMPLETE, escalated
        except PermissionError:
            pass  # zombie-only group or foreign membership; resolved by the wait below
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            if leader is not None:
                leader.poll()
            if _group_alive(pgid) is False:
                return CleanupStatus.COMPLETE, escalated
            time.sleep(0.02)
    alive = _group_alive(pgid)
    return (CleanupStatus.COMPLETE if alive is False else
            CleanupStatus.UNAVAILABLE if alive is None else CleanupStatus.INCOMPLETE), escalated


def run_owned(argv: list[str], *, timeout: float, log_path: Path | str, cwd: str | None = None,
              env: dict | None = None, grace: float = 2.0, log_limit: int = LOG_BYTES) -> ProcessResult:
    """Run one child as a new session leader and always clean its whole group."""
    from ..store import process_start

    require(isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv), "argv must be strings")
    require(0 < timeout <= max(DEFAULT_TIMEOUTS.values()), "timeout must be positive and reviewed")
    log_path = Path(log_path)
    with open(log_path, "xb") as log:
        try:
            child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     cwd=cwd, env=env, start_new_session=True)
        except OSError as error:
            log.flush()
            binding, _ = FileBinding.read(log_path.resolve(), log_limit)
            return ProcessResult(None, None, None, False, type(error).__name__, CleanupStatus.COMPLETE,
                                 False, binding, False)
        birth = process_start(child.pid)
        timed_out = False
        try:
            exit_code = child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = None
        cleanup, escalated = _reap_group(child.pid, grace, child)
        if exit_code is None:
            try:
                child.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                cleanup = CleanupStatus.INCOMPLETE
            exit_code = None  # a killed child has no actual completion exit
    size = os.lstat(log_path).st_size
    truncated = size > log_limit
    if truncated:
        with open(log_path, "r+b") as stream:
            stream.truncate(log_limit)
    binding, _ = FileBinding.read(log_path.resolve(), log_limit)
    return ProcessResult(child.pid, birth, exit_code, timed_out, None, cleanup, escalated, binding, truncated)


# --------------------------------------------------------------------------
# Custody: shard export refusal is not a phase failure.


@dataclasses.dataclass(frozen=True)
class CustodyResult:
    portable: ExportStatus
    cas_capture: CasStatus
    shards: tuple[FileBinding, ...]
    refused_shards: tuple[str, ...]
    unresolved_references: tuple[str, ...]

    @property
    def accepted(self) -> bool:
        return not self.unresolved_references and (
            self.portable is ExportStatus.VERIFIED or self.cas_capture is CasStatus.VERIFIED)

    def as_json(self) -> dict:
        return {"portable": str(self.portable), "cas_capture": str(self.cas_capture),
                "shards": [s.as_json() for s in self.shards], "refused_shards": list(self.refused_shards),
                "unresolved_references": list(self.unresolved_references), "accepted": self.accepted}


def classify_export(shards: Iterable[Path | str], *, cas_capture: CasStatus = CasStatus.NOT_REQUESTED,
                    unresolved: Iterable[str] = (), limit: int = SHARD_EXPORT_LIMIT) -> CustodyResult:
    """Refuse any shard above the standard cap before reading it; record, never widen."""
    require(limit <= SHARD_EXPORT_LIMIT, "a wider read bound never authorizes a larger standard export")
    shards = [Path(s) for s in shards]
    unresolved = tuple(sorted(set(unresolved)))
    if not shards:
        return CustodyResult(ExportStatus.NOT_REQUESTED, cas_capture, (), (), unresolved)
    names = [s.name for s in shards]
    require(len(set(names)) == len(names), "shard names must be unique")
    refused, bound = [], []
    for shard in shards:
        info = os.lstat(shard)
        require(stat.S_ISREG(info.st_mode), "shard must be a regular non-link file")
        if info.st_size > limit:
            refused.append(shard.name)
            continue
        bound.append(FileBinding.read(shard.resolve(), limit)[0])
    status = (ExportStatus.SIZE_REFUSED if refused else
              ExportStatus.FAILED if unresolved else ExportStatus.VERIFIED)
    return CustodyResult(status, cas_capture, tuple(bound), tuple(refused), unresolved)


# --------------------------------------------------------------------------
# Phase results and the serial executor.


@dataclasses.dataclass(frozen=True)
class Reply:
    """What a dispatcher returns: typed digests never share a field."""

    outcome: PhaseOutcome
    reply_digest: ReplyDigest | None = None
    record_id: str | None = None
    record_digest: RecordBodyDigest | None = None
    raw_digest: RawCasDigest | None = None
    custody: CustodyResult | None = None
    transport_failed: bool = False
    detail: dict = dataclasses.field(default_factory=dict)

    def __post_init__(self):
        _typed(self.outcome, PhaseOutcome)
        for name, kind in (("reply_digest", ReplyDigest), ("record_digest", RecordBodyDigest),
                           ("raw_digest", RawCasDigest)):
            value = getattr(self, name)
            if value is not None:
                _typed(value, kind)
        require(self.record_id is None or _UUID.fullmatch(self.record_id) is not None,
                "record id must be a UUID")


@dataclasses.dataclass(frozen=True)
class PhaseResult:
    spec: PhaseSpec
    outcome: PhaseOutcome
    dispatch: Dispatch
    attempts: int
    intent_id: str | None
    process: ProcessResult | None
    reply: Reply | None
    reason: str | None = None

    def as_json(self) -> dict:
        reply = self.reply
        return {
            "phase": self.spec.key, "kind": str(self.spec.kind), "subject": self.spec.subject,
            "outcome": str(self.outcome), "dispatch": str(self.dispatch), "attempts": self.attempts,
            "intent_id": self.intent_id, "reason": self.reason,
            "process": None if self.process is None else self.process.as_json(),
            "reply_digest": None if reply is None or reply.reply_digest is None else str(reply.reply_digest),
            "record_id": None if reply is None else reply.record_id,
            "record_body_digest": None if reply is None or reply.record_digest is None else str(reply.record_digest),
            "raw_cas_digest": None if reply is None or reply.raw_digest is None else str(reply.raw_digest),
            "custody": None if reply is None or reply.custody is None else reply.custody.as_json(),
        }


Dispatcher = Callable[[PhaseSpec, Intent, dict], tuple[ProcessResult | None, Reply | None]]


def _should_retry(policy: RetryPolicy, process: ProcessResult | None, reply: Reply | None) -> bool:
    if process is not None and process.timed_out:
        return "timeout" in policy.retry_on
    return reply is not None and reply.transport_failed and "transport" in policy.retry_on


def execute_plan(plan: tuple[PhaseSpec, ...], journal: IntentJournal, dispatcher: Dispatcher,
                 policy: RetryPolicy, *, context: dict | None = None) -> list[PhaseResult]:
    """Strictly serial, deterministic order; failed prerequisites leave phases unopened.

    Resume is idempotent: completed attempts are read back from the journal and
    never redispatched; an opened attempt without completion is ambiguous and
    blocks every later native dispatch until the original Store is inspected.
    """
    results: dict[str, PhaseResult] = {}
    blocked: str | None = None
    for spec in plan:
        missing = [key for key in spec.requires if results[key].outcome is not PhaseOutcome.PASSED]
        if blocked is not None or missing:
            reason = ("blocked by ambiguous intent " + blocked) if blocked else "prerequisite not passed: " + ", ".join(missing)
            results[spec.key] = PhaseResult(spec, PhaseOutcome.UNOPENED, Dispatch.NOT_DISPATCHED, 0, None,
                                            None, None, reason)
            continue
        prior = journal.attempts(spec.key)
        if prior and prior[-1]["completion"] is None:
            blocked = spec.key
            results[spec.key] = PhaseResult(spec, PhaseOutcome.INCONCLUSIVE, Dispatch.AMBIGUOUS, len(prior),
                                            prior[-1]["intent"]["intent_id"], None, None,
                                            "opened intent lacks a completion; inspect the original Store")
            continue
        if prior:
            last = prior[-1]["completion"]["result"]
            outcome = PhaseOutcome(last["outcome"])
            exhausted = outcome is not PhaseOutcome.PASSED and last.get("retryable") and len(prior) >= policy.max_attempts
            if outcome is PhaseOutcome.PASSED or not last.get("retryable") or exhausted:
                results[spec.key] = PhaseResult(
                    spec, outcome, Dispatch.RETRY_EXHAUSTED if exhausted else Dispatch.COMPLETED,
                    len(prior), prior[-1]["intent"]["intent_id"], None, None, "resumed from journal")
                continue
        attempt = len(prior)
        while True:
            attempt += 1
            intent = journal.open(spec.key, attempt)
            process, reply = dispatcher(spec, intent, context or {})
            outcome = PhaseOutcome.INCONCLUSIVE if reply is None else reply.outcome
            if process is not None and (process.timed_out or process.cleanup is not CleanupStatus.COMPLETE):
                outcome = PhaseOutcome.INCONCLUSIVE if outcome is PhaseOutcome.PASSED else outcome
            retryable = outcome is not PhaseOutcome.PASSED and _should_retry(policy, process, reply)
            journal.complete(intent, {"outcome": str(outcome), "retryable": retryable,
                                      "process": None if process is None else process.as_json()})
            if retryable and attempt < policy.max_attempts:
                continue
            dispatch = Dispatch.RETRY_EXHAUSTED if retryable else Dispatch.COMPLETED
            results[spec.key] = PhaseResult(spec, outcome, dispatch, attempt, intent.intent_id, process, reply)
            if process is not None and process.cleanup is not CleanupStatus.COMPLETE:
                blocked = spec.key  # unknown remaining descendants block the next native dispatch
            break
    return [results[spec.key] for spec in plan]


# --------------------------------------------------------------------------
# Terminal aggregation.


@dataclasses.dataclass(frozen=True)
class TerminalResult:
    phases: tuple[PhaseResult, ...]
    coverage: "CoverageBinding | None"
    scientific_accepted: bool
    custody_accepted: bool
    exit: TerminalExit
    reasons: tuple[str, ...]

    def as_json(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION + ".terminal",
            "phases": [p.as_json() for p in self.phases],
            "coverage": None if self.coverage is None else self.coverage.as_json(),
            "scientific_accepted": self.scientific_accepted,
            "custody_accepted": self.custody_accepted,
            "exit": int(self.exit), "exit_name": self.exit.name,
            "reasons": list(self.reasons),
        }


def aggregate(phases: Iterable[PhaseResult], coverage: "CoverageBinding | None") -> TerminalResult:
    """Inspect every typed result; a final exit 0 never implies acceptance."""
    phases = tuple(phases)
    reasons = []
    for phase in phases:
        if phase.outcome is not PhaseOutcome.PASSED:
            reasons.append(f"{phase.spec.key}: {phase.outcome}")
    assessment = [p for p in phases if p.spec.kind is PhaseKind.ASSESSMENT]
    scientific = (not reasons and len(assessment) == 1 and coverage is not None
                  and coverage.outcome == "passed")
    if coverage is None:
        reasons.append("no digest-verified CoverageRecord is bound")
    custody_rows = [p.reply.custody for p in phases if p.reply is not None and p.reply.custody is not None]
    custody = bool(custody_rows) and all(row.accepted for row in custody_rows)
    for phase in phases:
        if phase.reply is not None and phase.reply.custody is not None and not phase.reply.custody.accepted:
            reasons.append(f"{phase.spec.key}: custody portable={phase.reply.custody.portable} "
                           f"cas={phase.reply.custody.cas_capture}")
    if any(p.dispatch is Dispatch.AMBIGUOUS for p in phases):
        code = TerminalExit.AMBIGUOUS_INTENT
    elif any(p.process is not None and p.process.cleanup is not CleanupStatus.COMPLETE for p in phases):
        code = TerminalExit.CLEANUP_UNVERIFIED
    elif any(p.dispatch is Dispatch.RETRY_EXHAUSTED for p in phases):
        code = TerminalExit.RETRY_EXHAUSTED
    elif any(p.process is not None and p.process.timed_out for p in phases):
        code = TerminalExit.TIMED_OUT
    elif not scientific:
        code = TerminalExit.SCIENTIFIC_NOT_ACCEPTED
    elif not custody:
        code = TerminalExit.CUSTODY_NOT_ACCEPTED
    else:
        code = TerminalExit.ACCEPTED
    return TerminalResult(phases, coverage, scientific, custody, code, tuple(reasons))


# --------------------------------------------------------------------------
# Typed reply/raw digest readers (Store.finish overwrite collisions).


def reply_digest(store, run: dict) -> ReplyDigest:
    """Bind a stored run's ``artifact`` as the reply envelope, verified by readback."""
    result = run.get("result") or {}
    key = ReplyDigest(result.get("artifact"))
    envelope = store.artifact(key.value)
    require(digest(envelope) == key.value, "reply envelope digest differs from its CAS key")
    remaining = {name: value for name, value in result.items() if name != "artifact"}
    require(isinstance(envelope, dict)
            and {n: v for n, v in envelope.items() if n != "artifact"} == remaining,
            "stored run result differs from its reply envelope")
    return key


def raw_collection_digest(store, result: dict) -> RawCasDigest:
    """Select the raw collection CAS key from its explicit declaration only.

    ``raw_collection_artifact`` is the sole authority, matching the custody
    lane's ``custody_refs.raw_cas_ref``: the run-level ``artifact`` names the
    reply envelope after ``Store.finish`` and is never a fallback. The key may
    not alias the result's own digest, and it must resolve by verified readback
    to a raw collection rather than another reply envelope.
    """
    require(isinstance(result, dict) and "raw_collection_artifact" in result,
            "raw collection identity must be declared explicitly; a reply artifact is not a raw body")
    key = RawCasDigest(result["raw_collection_artifact"])
    require(key.value != digest(result), "raw collection identity aliases the reply envelope")
    try:
        body = store.artifact(key.value)
    except (OSError, ValueError) as error:
        raise RunnerError(f"raw collection artifact is unavailable: {type(error).__name__}") from error
    require(isinstance(body, dict) and "execution_kind" not in body and "dependency_identities" in body,
            "raw collection identity resolves to a reply envelope rather than a raw collection")
    return key


# --------------------------------------------------------------------------
# CoverageRecord binding by Store readback, never by a reply-file record_id.


@dataclasses.dataclass(frozen=True)
class CoverageBinding:
    record_id: str
    record_digest: RecordBodyDigest
    audit: FileBinding
    source_sha256: str
    outcome: str
    percent_covered: float
    inputs: int

    def as_json(self) -> dict:
        return {"record_id": self.record_id, "record_body_digest": str(self.record_digest),
                "audit": self.audit.as_json(), "source_sha256": self.source_sha256,
                "outcome": self.outcome, "percent_covered": self.percent_covered, "inputs": self.inputs}


def bind_coverage_record(store, record_id: str, audit_path: Path | str, *,
                         expected_audit: FileBinding | None = None) -> CoverageBinding:
    import math

    from .cohort_coverage import verify_input_selection

    require(isinstance(record_id, str) and _UUID.fullmatch(record_id) is not None, "record id must be a UUID")
    audit_binding, payload = FileBinding.read(Path(audit_path).resolve(), 64 * RECEIPT_BYTES)
    if expected_audit is not None:
        require(audit_binding == _typed(expected_audit, FileBinding), "selected coverage audit changed")
    audit = loads(payload)
    require(isinstance(audit, dict) and audit.get("status") == "completed", "coverage audit is not completed")
    item = store.record(record_id)
    require(item["kind"] == "SourceCoverage", "record is not a SourceCoverage record")
    key = RecordBodyDigest(item["digest"])
    body = item["record"]
    require(digest(body) == key.value, "record body differs from its Store digest")
    require(body.get("source_sha256") == audit.get("source_sha256"), "record source differs from audit")
    bound = body.get("coverage_audit_sha256")
    require(bound is None or bound == str(audit_binding.sha256), "record coverage audit digest differs from audit")
    gate = store.artifact(body["gate_artifact"])
    require(gate.get("outcome") == audit.get("coverage_outcome"), "record outcome differs from audit")
    require(math.isclose(gate.get("percent_covered", -1.0), audit["totals"]["combined_percent"],
                         rel_tol=0, abs_tol=1e-9), "record percentage differs from audit totals")
    receipts = body.get("input_receipt_artifacts", [])
    require(len(receipts) == len(audit.get("input_receipts", [])), "record input count differs from audit")
    require(1 <= len(receipts) <= COVERAGE_INPUT_LIMIT, "coverage record must bind 1..64 inputs")
    try:
        verify_input_selection(store, receipts, audit["input_receipts"])
    except ValueError as error:
        raise RunnerError(str(error)) from error
    return CoverageBinding(record_id, key, audit_binding, body["source_sha256"], gate["outcome"],
                           gate["percent_covered"], len(receipts))


def plan_retention(audit_path: Path | str, *, transfer_limit: int = COVERAGE_TRANSFER_SQLITE_BYTES) -> dict:
    """Refuse before transfer when any selected raw input exceeds its role bound."""
    require(transfer_limit <= COVERAGE_TRANSFER_SQLITE_BYTES, "transfer bound may not be widened")
    audit_binding, payload = FileBinding.read(Path(audit_path).resolve(), 64 * RECEIPT_BYTES)
    audit = loads(payload)
    rows = audit.get("input_receipts", [])
    require(1 <= len(rows) <= COVERAGE_INPUT_LIMIT, "audit must select 1..64 inputs")
    refused = [row["raw"]["path"] for row in rows if row["raw"]["bytes"] > transfer_limit]
    return {
        "status": "refused" if refused else "planned",
        "audit": audit_binding.as_json(),
        "source_sha256": audit.get("source_sha256"),
        "inputs": [{"receipt": row["receipt"], "raw": row["raw"]} for row in rows],
        "refused_over_transfer_bound": refused,
        "transfer_limit": transfer_limit,
        "audit_limit": COVERAGE_AUDIT_SQLITE_BYTES,
    }


# --------------------------------------------------------------------------
# Independent coverage combiner (<= 64 inputs, deterministic, headroom).

COUNT_FIELDS = ("num_statements", "covered_lines", "missing_lines",
                "num_branches", "covered_branches", "missing_branches")


def _normalize(name: str) -> str | None:
    if PACKAGE not in name:
        return None
    relative = PACKAGE + name.rsplit(PACKAGE, 1)[1]
    parts = PurePosixPath(relative).parts
    if ".." in parts or "/_vendor/" in relative or "/resources/" in relative:
        return None
    return relative


def read_arcs(payload: bytes) -> dict[str, set[tuple[int, int]]]:
    require(payload.startswith(b"SQLite format 3\x00"), "expected coverage SQLite")
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.deserialize(payload)
        connection.execute("PRAGMA query_only=ON")
        require(connection.execute("PRAGMA quick_check").fetchall() == [("ok",)], "SQLite quick check failed")
        require(connection.execute("SELECT version FROM coverage_schema").fetchall() == [(7,)],
                "expected coverage SQLite schema 7")
        require(connection.execute("SELECT value FROM meta WHERE key='has_arcs'").fetchall() == [("1",)],
                "branch coverage required")
        names = connection.execute("SELECT id,path FROM file ORDER BY path").fetchall()
        require(len(names) <= 8192, "coverage path table too large")
        paths = dict(names)
        require(len(set(paths.values())) == len(names), "duplicate coverage path")
        arcs: dict[str, set] = {name: set() for _, name in names}
        for file_id, source, target in connection.execute("SELECT DISTINCT file_id,fromno,tono FROM arc"):
            require(file_id in paths and type(source) is int and type(target) is int, "invalid coverage arc")
            arcs[paths[file_id]].add((source, target))
        return arcs


def _denominator(identity: dict) -> dict[str, str]:
    return {name: value for name, value in sorted(identity["files"].items())
            if name.startswith(PACKAGE) and name.endswith(".py") and _normalize(name) == name}


def combine_audit(root: Path | str, source_sha256: str, receipts: list[Path | str], output: Path | str) -> dict:
    """Independent union of raw arcs checked against the official gate."""
    import math

    from ..coverage_gate import combine
    from ..paths import project_root
    from ..provenance import source_identity

    root = Path(root).resolve(strict=True)
    require(project_root() == root, "ACTIVE_COMPUTEFERENCE_ROOT must select the audited root")
    output = Path(output)
    require(not output.exists(), "coverage audit output must be new")
    require(1 <= len(receipts) <= COVERAGE_INPUT_LIMIT, "select 1 to 64 coverage receipts")
    paths = []
    for argument in receipts:
        argument = Path(argument)
        require(not argument.is_symlink(), "coverage receipt symlink refused")
        paths.append(argument.resolve(strict=True))
    require(len(set(paths)) == len(paths), "duplicate coverage receipt")
    paths.sort()  # deterministic input order independent of argv order
    before = source_identity(root)
    require(before["sha256"] == source_sha256, "exact current execution source required")
    denominator = _denominator(before)
    require(bool(denominator), "empty first-party source denominator")
    merged: dict[str, set] = defaultdict(set)
    inputs = []
    for path in paths:
        receipt_binding, receipt_bytes = FileBinding.read(path, RECEIPT_BYTES)
        receipt = loads(receipt_bytes)
        require(isinstance(receipt, dict) and isinstance(receipt.get("files"), dict)
                and all(isinstance(h, str) and _SHA256.fullmatch(h) for h in receipt["files"].values()),
                "invalid source-bound coverage input")
        if receipt.get("source_sha256") is not None:
            require(receipt["source_sha256"] == digest(receipt["files"]), "input source manifest digest mismatch")
        name = receipt.get("data")
        require(isinstance(name, str) and not PurePosixPath(name).is_absolute()
                and ".." not in PurePosixPath(name).parts, "unsafe SQLite relative path")
        raw_binding, raw = FileBinding.read(path.parent / name, COVERAGE_AUDIT_SQLITE_BYTES)
        require(str(raw_binding.sha256) == receipt.get("data_sha256"), "input SQLite digest mismatch")
        admitted, stale, new = [], [], 0
        for filename, arcs in sorted(read_arcs(raw).items()):
            relative = _normalize(filename)
            if relative is None:
                continue
            if relative not in denominator or receipt["files"].get(relative) != denominator[relative]:
                stale.append(relative)
                continue
            admitted.append(relative)
            new += len(arcs - merged[relative])
            merged[relative].update(arcs)
        inputs.append({"receipt": receipt_binding.as_json(), "raw": raw_binding.as_json(),
                       "included": admitted, "excluded_stale": stale, "new_arcs_in_order": new})
    require(any(merged.values()), "no matching measured branch arcs")
    destination = output / "combined"
    output.mkdir(mode=0o700, parents=True)
    gate = combine([str(p) for p in paths], destination)
    require(gate["status"] == "completed" and gate["source_stable"] is True
            and gate["source_before"]["sha256"] == source_sha256, "official gate source differs")
    require(
        [(row["receipt_sha256"], row["receipt_bytes"], row["data_sha256"], row["data_bytes"])
         for row in gate["inputs"]]
        == [(row["receipt"]["sha256"], row["receipt"]["bytes"], row["raw"]["sha256"], row["raw"]["bytes"])
            for row in inputs],
        "official gate input bytes differ from independent audit",
    )
    require([row["included"] for row in gate["inputs"]] == [row["included"] for row in inputs],
            "official gate per-input admissions differ from independent audit")
    merged_bytes = read_regular(destination / "coverage.data", COVERAGE_AUDIT_SQLITE_BYTES)
    official = {_normalize(name): arcs for name, arcs in read_arcs(merged_bytes).items()}
    require({k: v for k, v in official.items() if v} == {k: v for k, v in merged.items() if v},
            "official merged arcs differ from independent union")
    report = loads(read_regular(destination / "coverage.json", 64 * RECEIPT_BYTES))
    files = {}
    for name, value in report["files"].items():
        relative = _normalize(name)
        require(relative in denominator and relative not in files, "unexpected report path")
        counts = {key: value["summary"][key] for key in COUNT_FIELDS}
        require(counts["covered_lines"] + counts["missing_lines"] == counts["num_statements"]
                and counts["covered_branches"] + counts["missing_branches"] == counts["num_branches"],
                "inconsistent coverage partition")
        files[relative] = {**counts, "source_sha256": denominator[relative]}
    require(set(files) == set(denominator), "coverage report does not use the full source denominator")
    totals = {key: sum(row[key] for row in files.values()) for key in COUNT_FIELDS}
    require(all(report["totals"][key] == value for key, value in totals.items()),
            "report totals differ from independent per-file sums")
    items = totals["num_statements"] + totals["num_branches"]
    covered = totals["covered_lines"] + totals["covered_branches"]
    target = (COVERAGE_THRESHOLD * items + 99) // 100
    outcome = "passed" if covered >= target else "failed"
    percent = 100 * covered / items if items else 0.0
    require(gate["outcome"] == outcome and math.isclose(gate["percent_covered"], percent, abs_tol=1e-9),
            "gate outcome or percentage differs from independent sums")
    after = source_identity(root)
    require(after == before, "source changed during coverage audit")

    def headroom(covered_count, total):
        need = (COVERAGE_THRESHOLD * total + 99) // 100
        return {"covered": covered_count, "total": total, "required": need, "headroom": covered_count - need,
                "percent": 100 * covered_count / total if total else 0.0}

    result = {
        "schema_version": "active-computeference.coverage-remerge-audit.v2",
        "status": "completed",
        "coverage_outcome": outcome,
        "source_sha256": source_sha256,
        "source_attestation": {"before": before["sha256"], "after": after["sha256"], "stable": True,
                               "first_party_manifest_sha256": digest(denominator)},
        "first_party_modules": sorted(denominator),
        "input_receipts": inputs,
        "totals": {**totals, "combined_items": items, "combined_items_covered": covered,
                   "combined_percent": percent, "threshold_percent": COVERAGE_THRESHOLD,
                   "minimum_combined_items_for_threshold": target,
                   "additional_items_needed": max(0, target - covered)},
        "headroom": {"combined": headroom(covered, items),
                     "statements": headroom(totals["covered_lines"], totals["num_statements"]),
                     "branches": headroom(totals["covered_branches"], totals["num_branches"])},
        "files": dict(sorted(files.items())),
    }
    _atomic_write(output / "coverage-audit.json", result)
    return result


# --------------------------------------------------------------------------
# Transport: fixed argv only, never a caller-supplied shell string.


# --------------------------------------------------------------------------
# Typed guest requests. Each phase kind maps to exactly one registered guest
# operation whose schema forbids extra properties, so the request file carries
# only schema parameters. The runner's one-time intent is bound beside the
# request (never inside it); guest operations then create their own retained
# phase/composition intents. Held-out layers and reserved composition groups are
# never requested without the original cohort admission record, mirroring the
# custody guards in cohort_composition_execution/storage/retry campaigns.

GUEST_OPERATIONS = {
    PhaseKind.ADMISSION: "prepare-native-cohort",
    PhaseKind.FIT: "run-cohort-layer",
    PhaseKind.VALIDATION: "run-cohort-layer",
    PhaseKind.HELDOUT: "run-cohort-layer",
    PhaseKind.COMPOSITION: "run-native-composition",
    PhaseKind.ASSESSMENT: "assess-cohort",
}
HOST_ONLY_PHASES = frozenset({PhaseKind.COVERAGE_RETENTION, PhaseKind.TERMINAL_CAPTURE})
_PROFILE = re.compile(r"H(0[1-9]|1[0-4])|S(0[1-9]|1[0-6])")
_GROUP = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")


@dataclasses.dataclass(frozen=True)
class GuestRequest:
    phase: str
    kind: PhaseKind
    operation: str
    parameters: dict
    intent_id: str
    intent_sha256: str

    def request_bytes(self) -> bytes:
        return canonical(self.parameters)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.request_bytes()).hexdigest()

    def binding(self) -> dict:
        return {"phase": self.phase, "kind": str(self.kind), "operation": self.operation,
                "request_sha256": self.sha256, "intent_id": self.intent_id,
                "intent_sha256": self.intent_sha256}


def _record_id(value, label: str) -> str:
    require(isinstance(value, str) and _UUID.fullmatch(value) is not None, label + " must be a retained record UUID")
    return value


def phase_request(spec: PhaseSpec, intent: Intent, *, cohort_id: str | None = None,
                  admission_record_id: str | None = None, composition_group: str | None = None,
                  composition_record_ids: dict | None = None,
                  coverage_record_id: str | None = None) -> GuestRequest | None:
    """Build the exact schema-only request for one opened intent; ``None`` for host-only phases."""
    require(intent.phase == spec.key, "intent belongs to another phase")
    require(_UUID.fullmatch(intent.intent_id) is not None, "intent id must be a UUID")
    if spec.kind in HOST_ONLY_PHASES:
        return None
    operation = GUEST_OPERATIONS[spec.kind]
    if spec.kind is PhaseKind.ADMISSION:
        parameters = {} if cohort_id is None else {"cohort_id": _record_id(cohort_id, "cohort_id")}
    elif spec.kind in (PhaseKind.FIT, PhaseKind.VALIDATION, PhaseKind.HELDOUT):
        require(isinstance(spec.subject, str) and _PROFILE.fullmatch(spec.subject) is not None,
                "profile phase requires one declared profile")
        parameters = {"admission_record_id": _record_id(admission_record_id, "admission_record_id"),
                      "profile_id": spec.subject, "phase": spec.kind.value}
    elif spec.kind is PhaseKind.COMPOSITION:
        require(spec.subject in COMPOSITIONS, "composition phase requires one declared composition")
        parameters = {"campaign": spec.subject}
        if composition_group is not None:
            require(isinstance(composition_group, str) and _GROUP.fullmatch(composition_group) is not None,
                    "composition group must be a plain name")
            parameters["group"] = composition_group
        reserved = composition_group is not None and (
            composition_group.startswith("qual-") or composition_group in ("heldout", "held-out"))
        if admission_record_id is None:
            require(not reserved, "reserved final composition groups require original cohort admission")
        else:
            parameters["admission_record_id"] = _record_id(admission_record_id, "admission_record_id")
    else:  # PhaseKind.ASSESSMENT
        parameters = {"admission_record_id": _record_id(admission_record_id, "admission_record_id")}
        if composition_record_ids is not None:
            require(isinstance(composition_record_ids, dict) and set(composition_record_ids) <= set(COMPOSITIONS),
                    "composition record ids must name declared compositions")
            parameters["composition_record_ids"] = {
                name: _record_id(value, "composition record id")
                for name, value in sorted(composition_record_ids.items())}
        if coverage_record_id is not None:
            parameters["coverage_record_id"] = _record_id(coverage_record_id, "coverage_record_id")
    return GuestRequest(spec.key, spec.kind, operation, parameters, intent.intent_id, intent.sha256)


def s06_protocol_summary() -> dict:
    """S06 fresh-topology schedules and the scalar precision revision used by default."""
    from ..native.network_trials import contracts as network_contracts
    from ..native.network_trials.contracts import (
        S06_TOPOLOGY_SCHEDULES,
        S06_V2_PROFILE_KEY,
        S06_V2_TOPOLOGY_SEEDS,
    )

    runtime = network_contracts.s06_runtime_schedules()
    admission = network_contracts.S06_V2_RUNTIME_ADMISSION

    seeds = sorted(S06_V2_TOPOLOGY_SEEDS.values())
    return {"default": runtime[0], "runtime_admitted": list(runtime),
            "schedules": {
                key: {phase: len(groups) for phase, groups in partitions.items()}
                for key, partitions in sorted(S06_TOPOLOGY_SCHEDULES.items())},
            "v2": {"protocol_key": S06_V2_PROFILE_KEY, "runtime_admission": admission,
                   "assessment": "campaigns.s06_v2_assessment (s06_protocol decision rule and persistent ledger)",
                   "driver": "campaigns.s06_v2_runtime (ledger-gated; refuses while runtime admission is refused)",
                   "seed_range": [seeds[0], seeds[-1]]},
            "heldout_rule": "held-out opens only after the single validation phase passed"}


def guest_operation_argv(guest: GuestBinding, operation: str, request_path: str) -> list[str]:
    """SSH argv for one registered guest operation; operation names are plain tokens."""
    require(_NAME.fullmatch(operation) is not None, "operation must be a plain registered name")
    require(PurePosixPath(request_path).is_absolute() and ".." not in PurePosixPath(request_path).parts,
            "guest request path must be absolute")
    return ["ssh", "-F", guest.ssh_config, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
            guest.host_alias, "--", "cd", guest.project, "&&", guest.python, "-B", "-m",
            "active_computeference.cli", "call", operation, "--request", request_path]


def describe(config: RunnerConfig) -> dict:
    plan = build_plan(config)
    return {
        "schema_version": SCHEMA_VERSION + ".plan",
        "config": config.as_json(),
        "plan_digest": plan_digest(config, plan),
        "phases": [{"key": p.key, "kind": str(p.kind), "subject": p.subject, "timeout": p.timeout,
                    "requires": list(p.requires)} for p in plan],
        "limits": {"shard_export_bytes": SHARD_EXPORT_LIMIT, "coverage_inputs": COVERAGE_INPUT_LIMIT,
                   "coverage_audit_sqlite_bytes": COVERAGE_AUDIT_SQLITE_BYTES,
                   "coverage_transfer_sqlite_bytes": COVERAGE_TRANSFER_SQLITE_BYTES},
        "exits": {item.name: int(item) for item in TerminalExit},
        "guest_operations": {str(kind): operation for kind, operation in GUEST_OPERATIONS.items()},
        "host_only_phases": sorted(str(kind) for kind in HOST_ONLY_PHASES),
        "s06_protocol": s06_protocol_summary(),
    }


def cli(argv: list[str] | None = None) -> int:
    """``computeference cohort``: plan, combine-coverage, plan-retention, bind-coverage, classify-export."""
    import argparse
    import json

    parser = argparse.ArgumentParser(prog="computeference cohort")
    sub = parser.add_subparsers(dest="action", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--config", required=True, type=Path)
    combine_parser = sub.add_parser("combine-coverage")
    combine_parser.add_argument("--root", required=True, type=Path)
    combine_parser.add_argument("--source-sha256", required=True)
    combine_parser.add_argument("--output", required=True, type=Path)
    combine_parser.add_argument("receipts", nargs="+", type=Path)
    retention = sub.add_parser("plan-retention")
    retention.add_argument("--audit", required=True, type=Path)
    bind = sub.add_parser("bind-coverage")
    bind.add_argument("--store", required=True, type=Path)
    bind.add_argument("--record-id", required=True)
    bind.add_argument("--audit", required=True, type=Path)
    export = sub.add_parser("classify-export")
    export.add_argument("shards", nargs="*", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "plan":
            result = describe(RunnerConfig.load(args.config))
        elif args.action == "combine-coverage":
            result = combine_audit(args.root, args.source_sha256, args.receipts, args.output)
        elif args.action == "plan-retention":
            result = plan_retention(args.audit)
        elif args.action == "bind-coverage":
            from ..store import Store

            result = bind_coverage_record(Store(args.store), args.record_id, args.audit).as_json()
        else:
            result = classify_export(args.shards).as_json()
    except (RunnerError, ValueError, KeyError, OSError) as error:
        print(json.dumps({"status": "invalid", "error": {"type": type(error).__name__, "message": str(error)}}))
        return int(TerminalExit.INVALID)
    print(json.dumps(result, indent=2, allow_nan=False, default=str))
    refused = result.get("status") == "refused" or result.get("portable") == "size_refused"
    if refused:
        return int(TerminalExit.CUSTODY_NOT_ACCEPTED)
    # A combined coverage run below the floor is a red gate, not a report: the
    # process must fail so callers cannot treat the receipt as a pass.
    if result.get("coverage_outcome") == "failed":
        return int(TerminalExit.SCIENTIFIC_NOT_ACCEPTED)
    return 0
