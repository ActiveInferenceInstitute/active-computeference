"""Durable job transitions and immutable content-addressed evidence artifacts."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .files import UnstableReadError, read_regular
from .json_codec import canonical as canonical
from .json_codec import digest as digest
from .json_codec import loads


def _read_published(path, maximum):
    """Read a CAS file, tolerating one atomic publisher's temporary-link cleanup.

    Hard-link publication exposes complete fsynced bytes. Removing the winner's
    temporary name changes the published inode's ctime but not its content. One
    fresh strict read handles that race; callers still check exact payload/hash.
    Persistent mutation, symlinks and size violations remain failures.
    """
    try:
        return read_regular(path, maximum)
    except UnstableReadError:
        return read_regular(path, maximum)


def _artifact_budget(maximum_bytes):
    if maximum_bytes is None:
        return 256 * 1024 * 1024
    if type(maximum_bytes) is not int or not 0 <= maximum_bytes <= 256 * 1024 * 1024:
        raise ValueError("artifact byte budget must be a bounded nonnegative integer")
    return maximum_bytes


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def process_start(pid: int) -> str | None:
    """Distinguish PID reuse; unavailable observations never establish death."""
    try:
        if Path("/proc/sys/kernel/random/boot_id").is_file():
            fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
            return Path("/proc/sys/kernel/random/boot_id").read_text().strip() + ":" + fields[19]
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "lstart="],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=2,
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
        )
        return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None
    except (OSError, IndexError, ValueError, subprocess.TimeoutExpired):
        return None


class Store:
    """One SQLite connection per transaction; immutable blobs can be safely shared."""

    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.blobs = self.root / "artifacts"
        if self.blobs.is_symlink():
            raise ValueError("artifact directories cannot be symlinks")
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "runs.sqlite3"
        if self.database.is_symlink() or self.database.exists() and not self.database.is_file():
            raise ValueError("run database must be a regular file")
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, operation TEXT NOT NULL, state TEXT NOT NULL,
                request TEXT NOT NULL, result TEXT, created TEXT NOT NULL, updated TEXT NOT NULL,
                owner_pid INTEGER NOT NULL, cancel_requested INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS records (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, digest TEXT NOT NULL, created TEXT NOT NULL);
            """)
            conn.execute("BEGIN IMMEDIATE")
            if "owner_start" not in {row["name"] for row in conn.execute("PRAGMA table_info(runs)")}:
                conn.execute("ALTER TABLE runs ADD COLUMN owner_start TEXT")
            if "cancellation_artifact" not in {
                row["name"] for row in conn.execute("PRAGMA table_info(runs)")
            }:
                conn.execute("ALTER TABLE runs ADD COLUMN cancellation_artifact TEXT")

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.database, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def publish(self, value) -> str:
        return self._publish_payload(canonical(value))

    def _publish_payload(self, payload: bytes) -> str:
        if len(payload) > 256 * 1024 * 1024:
            raise ValueError("artifact payload exceeds its readable byte budget")
        key = hashlib.sha256(payload).hexdigest()
        target = self.blobs / (key + ".json")
        if target.is_symlink():
            raise ValueError("artifact symlinks are forbidden")
        if target.exists():
            if _read_published(target, len(payload)) != payload:
                raise ValueError("artifact content corruption")
            return key
        descriptor, temporary = tempfile.mkstemp(prefix=".pending-", dir=self.blobs)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, target)  # atomic publish without replacing any existing artifact
            except FileExistsError:
                if _read_published(target, len(payload)) != payload:
                    raise ValueError("artifact collision/corruption")
        finally:
            Path(temporary).unlink(missing_ok=True)
        return key

    def artifact(self, key: str, *, maximum_bytes: int = 256 * 1024 * 1024):
        """Read verified CAS JSON within a caller's narrower finite byte budget."""
        import re

        if type(maximum_bytes) is not int or not 0 <= maximum_bytes <= 256 * 1024 * 1024:
            raise ValueError("artifact byte budget must be a bounded nonnegative integer")

        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("artifact ID must be an exact SHA-256 digest")
        path = self.blobs / (key + ".json")
        if path.is_symlink():
            raise ValueError("artifact symlink rejected")
        payload = _read_published(path, maximum_bytes)
        if hashlib.sha256(payload).hexdigest() != key:
            raise ValueError("artifact checksum mismatch")
        return loads(payload)

    def create_run(self, operation: str, request: dict, *, queued: bool = False) -> dict:
        run_id = str(uuid.uuid4())
        stamp = now()
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO runs(id,operation,state,request,result,created,updated,owner_pid,cancel_requested,owner_start) VALUES(?,?,?,?,?,?,?,?,0,?)",
                (
                    run_id,
                    operation,
                    "queued" if queued else "running",
                    canonical(request).decode(),
                    None,
                    stamp,
                    stamp,
                    os.getpid(),
                    process_start(os.getpid()),
                ),
            )
        return self.run(run_id)

    def run(self, run_id: str, *, maximum_bytes: int | None = None) -> dict:
        budget = _artifact_budget(maximum_bytes)
        with self.connection() as conn:
            if maximum_bytes is not None:
                # Keep the size preflight and row hydration in one read snapshot.
                # Oversized SQLite text never needs to enter Python for parsing.
                conn.execute("BEGIN")
                sizes = conn.execute(
                    "SELECT length(CAST(request AS BLOB)) AS request_bytes, "
                    "length(CAST(result AS BLOB)) AS result_bytes FROM runs WHERE id=?",
                    (run_id,),
                ).fetchone()
                if sizes is None:
                    raise KeyError(run_id)
                if any(size is not None and size > budget for size in sizes):
                    raise ValueError("run JSON exceeds its byte budget before parsing")
            row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        result = dict(row)
        for field in ("request", "result"):
            raw = result[field]
            if maximum_bytes is not None and raw is not None and len(raw.encode("utf-8")) > budget:
                raise ValueError("run JSON exceeds its byte budget before parsing")
            result[field] = loads(raw) if raw is not None else None
        result["cancellation"] = (
            self.artifact(result["cancellation_artifact"], maximum_bytes=budget)
            if result["cancellation_artifact"] else None
        )
        return result

    def finish(self, run_id: str, result: dict) -> dict:
        # Freeze caller-owned mutable data once before status and CAS admission.
        result = loads(canonical(result))
        if not isinstance(result, dict):
            raise ValueError("run result must be a JSON object")
        status = result.get("status", "completed")
        if not isinstance(status, str) or not status.strip() or status in {"queued", "running"}:
            raise ValueError("finished run requires a nonempty terminal status")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT state,cancel_requested FROM runs WHERE id=?", (run_id,)).fetchone()
            if current is None:
                raise KeyError(run_id)
            if current["state"] != "running":
                raise ValueError("terminal run cannot be rewritten")
            if current["cancel_requested"]:
                execution = result.get("execution")
                confirmed = (
                    isinstance(execution, dict)
                    and execution.get("execution_id") == run_id
                    and ("run_id" not in execution or execution["run_id"] == run_id)
                    and execution.get("cancel_confirmed") is True
                    and execution.get("cleanup_confirmed") is True
                )
                result = {
                    **result,
                    "cancel_requested": True,
                    "cancellation_effect": "guest cancellation and cleanup confirmed"
                    if confirmed
                    else "execution returned; no cancellation completion inferred",
                }
            key = self._publish_payload(canonical(result))
            conn.execute(
                "UPDATE runs SET state=?,result=?,updated=? WHERE id=?",
                (status, canonical({**result, "artifact": key}).decode(), now(), run_id),
            )
        return self.run(run_id)

    def fail_queued(self, run_id: str, result: dict) -> dict | None:
        """Retain an unexecuted failure only if this job is still queued.

        Startup and executor admission errors must not require a successful
        queued-to-running transition. A cancellation or another state winner
        remains untouched, including its immutable result artifact.
        """
        result = loads(canonical(result))
        if not isinstance(result, dict):
            raise ValueError("queued failure result must be a JSON object")
        if result.get("status") != "failed" or result.get("executed") is not False:
            raise ValueError("queued failure requires failed status and executed=false")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()
            if current is None:
                raise KeyError(run_id)
            if current["state"] != "queued":
                return None
            key = self._publish_payload(canonical(result))
            conn.execute(
                "UPDATE runs SET state='failed',result=?,updated=? WHERE id=?",
                (canonical({**result, "artifact": key}).decode(), now(), run_id),
            )
        return self.run(run_id)

    def cancel(self, run_id: str) -> dict:
        self.run(run_id)
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE runs SET cancel_requested=1,state=CASE WHEN state='queued' THEN 'cancelled' ELSE state END,updated=? WHERE id=? AND state IN ('running','queued','interrupted')",
                (now(), run_id),
            )
        return self.run(run_id)

    def note_cancellation(self, run_id: str, receipt: dict) -> dict:
        self.run(run_id)
        if receipt.get("execution_id") != run_id:
            raise ValueError("cancellation execution identity differs from durable run")
        key = self.publish({**receipt, "schema_version": "1.0.0", "run_id": run_id, "timestamp": now()})
        with self.connection() as conn:
            changed = conn.execute(
                "UPDATE runs SET cancellation_artifact=?,updated=? WHERE id=?", (key, now(), run_id)
            )
            if not changed.rowcount:
                raise KeyError(run_id)
        self.add_record("CancellationReceipt", {"run_id": run_id, "artifacts": [key]})
        return self.run(run_id)

    def recover(self) -> list[str]:
        recovered = []
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT id,owner_pid,owner_start FROM runs WHERE state IN ('running','queued')"
            ).fetchall()
            for row in rows:
                try:
                    os.kill(row["owner_pid"], 0)
                    current = process_start(row["owner_pid"])
                    if (
                        current is not None
                        and row["owner_start"] is not None
                        and current != row["owner_start"]
                    ):
                        raise ProcessLookupError("original process has exited; PID was reused")
                except ProcessLookupError:
                    changed = conn.execute(
                        "UPDATE runs SET state='interrupted',updated=? WHERE id=? AND state IN ('running','queued') AND owner_pid=? AND owner_start IS ?",
                        (now(), row["id"], row["owner_pid"], row["owner_start"]),
                    )
                    if changed.rowcount:
                        recovered.append(row["id"])
                except PermissionError:
                    pass  # unknown ownership/liveness does not authorize recovery
        return recovered

    def add_record(self, kind: str, record: dict) -> str:
        key = self.publish(record)
        identity = str(uuid.uuid4())
        with self.connection() as conn:
            conn.execute("INSERT INTO records VALUES(?,?,?,?)", (identity, kind, key, now()))
        return identity

    def records(
        self, kind: str | None = None, limit: int = 100, *, maximum_bytes: int | None = None
    ) -> list[dict]:
        budget = _artifact_budget(maximum_bytes)
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be 1..1000")
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM records WHERE (? IS NULL OR kind=?) ORDER BY created DESC LIMIT ?",
                (kind, kind, limit),
            ).fetchall()
        return [
            {**dict(row), "record": self.artifact(row["digest"], maximum_bytes=budget)}
            for row in rows
        ]

    def runs(self, limit: int = 100) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit must be 1..1000")
        with self.connection() as conn:
            rows = conn.execute("SELECT id FROM runs ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
        return [self.run(row["id"]) for row in rows]

    def start(self, run_id: str) -> bool:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT state,cancel_requested FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None or row["state"] != "queued":
                return False
            if row["cancel_requested"]:
                conn.execute("UPDATE runs SET state='cancelled',updated=? WHERE id=?", (now(), run_id))
                return False
            conn.execute("UPDATE runs SET state='running',updated=? WHERE id=?", (now(), run_id))
        return True

    def record(self, record_id: str, *, maximum_bytes: int | None = None) -> dict:
        budget = _artifact_budget(maximum_bytes)
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM records WHERE id=?", (record_id,)).fetchone()
        if row is None:
            raise KeyError(record_id)
        return {**dict(row), "record": self.artifact(row["digest"], maximum_bytes=budget)}
