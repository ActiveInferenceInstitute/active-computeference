"""Guest-native request/JVM/database campaign and retained crash race evidence."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import state_root
from active_computeference.store import Store, digest, now

GROUP_SEEDS = {"fit": 180101, "validation": 180201, "heldout": 180301}


def protocol(group):
    if group not in GROUP_SEEDS:
        raise ValueError("fixed retry composition phase required")
    return {
        "schema_version": "active-computeference.retry-composition.v1",
        "group": group,
        "seed": GROUP_SEEDS[group],
        "transferred_state": "canonical UUID request/idempotency identities; exact JVM work/gc checksum; native PostgreSQL receipt/SSI state; gRPC result and cancellation state",
        "observation_points": [
            "native C-core gRPC client",
            "owned server request/admission/transaction JSONL",
            "actual request-correlated JVM JFR spans and GC pauses",
            "PostgreSQL psql stdout/stderr and independent final SQL queries",
            "native pg_stat_activity PgSleep barrier immediately before owned process-group SIGKILL",
        ],
        "allowed_interleavings": [
            "two in-flight requests; excess gets native RESOURCE_EXHAUSTED",
            "one of two concurrent SSI write-skew requests aborts with SQLSTATE40001",
            "cancellation before commit rolls back; response loss after commit would remain ambiguous",
            "reset only after independently observed active PgSleep, before receipt insertion",
        ],
        "faults": [
            "one transient admission UNAVAILABLE",
            "client deadline during PostgreSQL transaction",
            "owned gRPC/psql process-group SIGKILL during pg_sleep; no outer VM reset",
        ],
        "acceptance_predicates": [
            "retries/idempotent duplicate create one receipt",
            "native backpressure is observed",
            "cancelled transaction has no receipt",
            "actual SSI abort and remaining-sum1",
            "observed reset before insert has no receipt then fresh recovery admits exactly one",
            "request-correlated actual GC pause and exact checksum",
            "nonzero clock-offset uncertainty brackets retained",
        ],
        "clock_contract": "JVM nanoTime, JFR recording timestamps and outer CLOCK_MONOTONIC remain named separate domains; only explicit causal edges or bounded request intervals connect domains",
        "limitations": [
            "bounded actual schedules only; no all-interleavings or physical durability claim",
            "PostgreSQL/Java/gRPC share the outer guest; common target/resource dependence is retained",
            "No claim of HTTP/TLS here; naming/TLS/virtual-network composition is separately required",
        ],
    }


def _launch(path, actor_port, connection_file, worker):

    with path.with_suffix(".log").open("xb") as log:
        process = subprocess.Popen(
            [
                str(worker),
                "-m",
                "active_computeference.native.retry_campaign.target",
                str(path),
                str(actor_port),
                str(connection_file),
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    deadline = time.monotonic() + 10
    while process.poll() is None and time.monotonic() < deadline:
        try:
            ready = json.loads((path / "ready.json").read_text())
        except (OSError, ValueError):
            time.sleep(0.02)
            continue
        if (
            ready.get("pid") == process.pid
            and type(ready.get("port")) is int
            and 1024 <= ready["port"] <= 65535
        ):
            return process, ready
        break
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=2)
    raise RuntimeError("native retry target did not become ready; log retained")


def _finish(process, path):
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=2)
    return {
        "pid": process.pid,
        "returncode": process.returncode,
        "events": [json.loads(line) for line in (path / "events.jsonl").read_text().splitlines()],
        "log": path.with_suffix(".log").read_text(errors="replace")[-262144:],
        "cleanup_confirmed": process.poll() is not None,
    }


def collect(*, group="fit", output_dir=None, cohort_admitted=False):
    plan = protocol(group)
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "retry composition requires the dedicated VM",
        }
    if group == "heldout" and not cohort_admitted:
        # Defense in depth (C17): the reserved final partition never runs without an admitted cohort intent,
        # even when this internal helper is reached without the guarded run_composition facade.
        raise ValueError("reserved final retry composition heldout requires original cohort admission")
    from active_computeference.native.network_bootstrap import resolve_network_tools
    from active_computeference.native.os_runtime.retry_actor import launch as launch_actor
    from active_computeference.provenance import source_identity
    from active_computeference.stack.harness import run_bounded

    from .client import identity
    from .database import Database
    from .oracles import assess

    root = Path(output_dir) if output_dir else state_root() / "native-compositions"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="retry-", dir=root))
    started, before, database, actor, process, target_path = now(), source_identity(), None, None, None, None
    tools = resolve_network_tools(development_legacy=False)
    worker = Path(tools["paths"]["python"])
    raw = {
        "protocol": plan,
        "targets": [],
        "clients": {},
        "commands": [],
        "started_at": started,
        "toolchain": tools,
    }
    store = Store(state_root())
    try:
        database = Database(path / "database", run_bounded)
        connection = database.start()
        connection_file = path / "database.json"
        connection_file.write_text(json.dumps(connection))
        actor = launch_actor(path / "actor", run_bounded)
        target_path = path / "target-1"
        process, ready = _launch(target_path, actor.port, connection_file, worker)
        raw["target_ready"] = ready
        argv = [
            str(worker),
            "-m",
            "active_computeference.native.retry_campaign.client",
            str(ready["port"]),
            str(plan["seed"]),
        ]
        command = run_bounded([*argv, "full", str(path)], timeout=30, cwd=path)
        raw["commands"].append(command)
        if command.get("returncode") != 0 or not (path / "full-client.json").is_file():
            raise RuntimeError("native retry client did not complete")
        raw["clients"]["full"] = json.loads((path / "full-client.json").read_text())
        reset_id, reset_key = identity(plan["seed"], "request:reset"), identity(plan["seed"], "key:reset")
        with (path / "reset-client.log").open("xb") as log:
            reset_client = subprocess.Popen(
                [*argv, "reset", str(path)],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        observed, snapshots, deadline = False, [], time.monotonic() + 5
        try:
            while reset_client.poll() is None and time.monotonic() < deadline:
                view = database.sql(
                    "SELECT pid,state,wait_event FROM pg_stat_activity WHERE application_name='"
                    + reset_id
                    + "';"
                )
                snapshots.append(view)
                if "|active|PgSleep" in view["stdout"]:
                    observed = True
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=2)
                    break
                time.sleep(0.01)
            reset_client.wait(timeout=5)
        finally:
            if reset_client.poll() is None:
                os.killpg(reset_client.pid, signal.SIGKILL)
                reset_client.wait(timeout=2)
        raw["clients"]["reset"] = (
            json.loads((path / "reset-client.json").read_text())
            if (path / "reset-client.json").is_file()
            else {"missing": True}
        )
        raw["targets"].append(_finish(process, target_path))
        process = None
        # Querying the independent database endpoint observes rollback after the
        # actual transport/psql disconnect; no response is fabricated as an ACK.
        absent = database.sql("SELECT count(*) FROM receipts WHERE key='" + reset_key + "';")
        raw["reset"] = {
            "observed_active_pg_sleep": observed,
            "activity_snapshots": snapshots,
            "killed_owned_group": observed,
            "receipt_query": absent,
            "receipt_absent_after_disconnect": absent["stdout"].strip() == "0",
            "fault_scope": "SIGKILL only owned gRPC target group, including its own psql subprocess",
        }
        target_path = path / "target-2"
        process, ready = _launch(target_path, actor.port, connection_file, worker)
        command = run_bounded(
            [
                str(worker),
                "-m",
                "active_computeference.native.retry_campaign.client",
                str(ready["port"]),
                str(plan["seed"]),
                "recover",
                str(path),
            ],
            timeout=15,
            cwd=path,
        )
        raw["commands"].append(command)
        raw["clients"]["recover"] = json.loads((path / "recover-client.json").read_text())
        raw["rows_query"] = database.sql("SELECT key,request_id,checksum FROM receipts ORDER BY key;")
        raw["rows"] = [line.split("|") for line in raw["rows_query"]["stdout"].splitlines() if line]
        raw["slot_query"] = database.sql("SELECT sum(v) FROM slots;")
        raw["slot_remaining_sum"] = int(raw["slot_query"]["stdout"].strip())
    except Exception as error:
        raw["failure"] = {"type": type(error).__name__, "message": str(error)}
    finally:
        if process is not None:
            raw["targets"].append(_finish(process, target_path))
        if actor is not None:
            raw["actor"] = actor.finish(run_bounded)
        if database is not None:
            raw["database"] = database.finish()
    from .trace import trace_controls

    native_paths = {
        "grpc_worker": worker,
        "java": Path(__import__("shutil").which("java") or "/unavailable/java"),
        "psql": Path(__import__("shutil").which("psql") or "/unavailable/psql"),
    }
    dependencies = {
        key: hashlib.sha256(file.resolve().read_bytes()).hexdigest() if file.is_file() else "unavailable"
        for key, file in native_paths.items()
    }
    dependencies["source_sha256"] = before["sha256"]
    dependencies["outer_boot_id"] = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    raw["dependency_identities"] = dependencies
    raw["trace_controls"] = (
        trace_controls(raw, dependencies)
        if raw.get("targets")
        and any(
            row["kind"] == "actor.response" for target in raw["targets"] for row in target.get("events", [])
        )
        else None
    )
    raw["completed_at"], raw["source_before"], raw["source_after"] = now(), before, source_identity()
    raw["assessment"] = assess(raw)
    raw["source_stable"] = raw["source_before"] == raw["source_after"]
    # All retained regular files except the disposable database directory are
    # exported explicitly; the original database files remain in guest scratch.
    files = {}
    for file in sorted(path.rglob("*")):
        if (
            file.is_file()
            and not file.is_symlink()
            and not file.is_relative_to(path / "database/data")
            and file.stat().st_size <= 32 * 1024 * 1024
        ):
            data = file.read_bytes()
            payload = {
                "encoding": "hex",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "data": data.hex(),
            }
            files[str(file.relative_to(path))] = store.publish(payload)
    raw["retained_files"] = files
    return _retain_result(path, raw, store)


def _retain_result(path, raw, store):
    """Publish the raw collection and its file references behind the collector result."""
    from active_computeference.stack.capabilities import required_capabilities

    raw_artifact = store.publish(raw)
    plan = raw["protocol"]
    passed = (
        not raw.get("failure")
        and raw["source_stable"]
        and raw["assessment"]["outcome"] == "passed"
        and (raw.get("trace_controls") or {}).get("outcome") == "passed"
    )
    result = {
        "status": "completed" if not raw.get("failure") else "failed",
        "outcome": "passed" if passed else "failed",
        "executed": True,
        "execution_kind": "native-composition",
        "campaign": "retry",
        "group": plan["group"],
        # The operation service assigns the terminal reply's artifact identity.
        "raw_collection_artifact": raw_artifact,
        "assessment": raw["assessment"],
        "retained_guest_directory": str(path),
        "selected_capabilities": required_capabilities("retry"),
        "toolchain": raw["toolchain"],
        "protocol": plan,
        "protocol_sha256": digest(plan),
        "profile_qualified": False,
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [
                {"sha256": raw_artifact, "role": "native-correlated-retry-campaign"},
                *[{"sha256": sha, "role": "native-file:" + name} for name, sha in raw["retained_files"].items()],
            ],
            "files": [],
        },
    }
    (path / "result.json").write_text(json.dumps(result, sort_keys=True))
    return result
