"""Native gRPC → JVM → serializable PostgreSQL request path, loopback only."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from active_computeference.lab import is_guest


def serve(path: Path, actor_port: int, database_file: Path):
    if not is_guest() or not 1024 <= actor_port <= 65535:
        raise PermissionError("fixed retry target requires the dedicated guest")
    import grpc
    from google.protobuf.struct_pb2 import Struct

    database = json.loads(database_file.read_text())
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    descriptor = os.open(path / "events.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
    lock, slots, stop = threading.RLock(), threading.BoundedSemaphore(2), threading.Event()
    sequence, attempts = 0, {}

    def emit(kind, **fields):
        nonlocal sequence
        with lock:
            row = {
                "sequence": sequence,
                "kind": kind,
                "monotonic_ns": str(time.monotonic_ns()),
                "clock": "CLOCK_MONOTONIC/ns",
                **fields,
            }
            sequence += 1
            os.write(descriptor, (json.dumps(row, sort_keys=True) + "\n").encode())

    def decode(raw):
        value = Struct()
        value.ParseFromString(raw)
        return value

    def call(request, context):
        value = dict(request)
        if (
            set(value) != {"request_id", "key", "operation", "mode"}
            or value["operation"] not in ("work", "gc")
            or value["mode"] not in ("normal", "retry", "cancel", "reset", "skew-1", "skew-2")
        ):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "fixed retry request contract")
        try:
            if any(str(uuid.UUID(value[key])) != value[key] for key in ("request_id", "key")):
                raise ValueError("canonical UUID required")
        except (ValueError, TypeError):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "canonical bounded UUIDs required")
        rid, key, mode = value["request_id"], value["key"], value["mode"]
        emit("request.received", **value)
        with lock:
            attempts[rid] = attempts.get(rid, 0) + 1
            attempt = attempts[rid]
        if mode == "retry" and attempt == 1:
            emit("retry.injected-unavailable", request_id=rid)
            context.abort(grpc.StatusCode.UNAVAILABLE, "prespecified transient admission failure")
        if not slots.acquire(blocking=False):
            emit("request.backpressure", request_id=rid)
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "two owned in-flight request slots")
        try:
            url = (
                "http://127.0.0.1:"
                + str(actor_port)
                + "/work?"
                + urllib.parse.urlencode({"request_id": rid, "op": value["operation"]})
            )
            begin = time.monotonic_ns()
            with urllib.request.urlopen(
                urllib.request.Request(url, data=b"", method="POST"), timeout=5
            ) as response:
                raw = response.read(4097)
                if len(raw) > 4096:
                    raise ValueError("JVM response exceeds declared budget")
                actor = json.loads(raw)
            emit(
                "actor.response",
                request_id=rid,
                actor=actor,
                outer_begin_ns=str(begin),
                outer_end_ns=str(time.monotonic_ns()),
            )
            if (
                actor["request_id"] != rid
                or actor["op"] != value["operation"]
                or not actor["checksum"].isdigit()
            ):
                context.abort(grpc.StatusCode.DATA_LOSS, "native actor correlation contract")
            script = path / (rid + "-attempt-" + str(attempt) + ".sql")
            sleep = 1 if mode == "reset" else 0.35 if mode.startswith("skew") or mode == "cancel" else 0.03
            sql = [
                "\\set ON_ERROR_STOP on",
                "\\set VERBOSITY sqlstate",
                "BEGIN ISOLATION LEVEL SERIALIZABLE;",
                "SELECT sum(v) FROM slots;",
                "SELECT pg_sleep(" + str(sleep) + ");",
            ]
            if mode.startswith("skew"):
                sql.append("UPDATE slots SET v=0 WHERE k=" + mode[-1] + ";")
            # UUIDs have been parsed canonically; checksum is a bounded exact
            # decimal field from the independently checked fixed JVM actor.
            if len(actor["checksum"]) > 20:
                context.abort(grpc.StatusCode.DATA_LOSS, "bounded checksum required")
            sql += [
                "INSERT INTO receipts VALUES('"
                + key
                + "','"
                + rid
                + "',"
                + actor["checksum"]
                + ") ON CONFLICT(key) DO NOTHING;",
                "COMMIT;",
            ]
            script.write_text("\n".join(sql) + "\n")
            argv = [
                database["psql"],
                "-X",
                "-A",
                "-t",
                "-h",
                database["socket"],
                "-p",
                str(database["port"]),
                "-U",
                database["user"],
                "-d",
                "postgres",
                "-f",
                str(script),
            ]
            stdout_path, stderr_path = script.with_suffix(".stdout"), script.with_suffix(".stderr")
            with stdout_path.open("xb") as out, stderr_path.open("xb") as err:
                child = subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=err,
                    env={**os.environ, "PGAPPNAME": rid},
                )
                emit("database.submitted", request_id=rid, key=key, mode=mode, psql_pid=child.pid)
                deadline, cancel_sent = time.monotonic() + 5, False
                while child.poll() is None and time.monotonic() < deadline:
                    if not context.is_active() and not cancel_sent:
                        child.send_signal(signal.SIGINT)
                        cancel_sent = True
                        emit("request.cancellation-sent", request_id=rid, psql_pid=child.pid)
                    time.sleep(0.005)
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=2)
            stdout, stderr = stdout_path.read_text(), stderr_path.read_text()
            emit(
                "database.completed",
                request_id=rid,
                key=key,
                returncode=child.returncode,
                stdout=stdout,
                stderr=stderr,
                cancellation_sent=cancel_sent,
            )
            if child.returncode:
                status = (
                    grpc.StatusCode.ABORTED
                    if "40001" in stderr
                    else grpc.StatusCode.CANCELLED
                    if "57014" in stderr
                    else grpc.StatusCode.UNKNOWN
                )
                context.abort(status, "native SQLSTATE retained in owned transaction history")
            result = Struct()
            result.update(
                {
                    "request_id": rid,
                    "key": key,
                    "checksum": actor["checksum"],
                    "status": "committed-or-existing-key",
                }
            )
            emit("request.response", request_id=rid, key=key)
            return result
        finally:
            slots.release()

    server = grpc.server(
        ThreadPoolExecutor(max_workers=8), options=(("grpc.max_receive_message_length", 4096),)
    )
    server.add_generic_rpc_handlers(
        (
            grpc.method_handlers_generic_handler(
                "computeference.Retry",
                {
                    "Submit": grpc.unary_unary_rpc_method_handler(
                        call, request_deserializer=decode, response_serializer=lambda v: v.SerializeToString()
                    )
                },
            ),
        )
    )
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    (path / "ready.json").write_text(
        json.dumps({"port": port, "pid": os.getpid(), "grpc_runtime": grpc.__version__})
    )
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    try:
        stop.wait(120)
    finally:
        server.stop(0.5).wait(timeout=2)
        emit("target.stopped")
        os.fsync(descriptor)
        os.close(descriptor)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("fixed retry target directory, actor port and database receipt required")
    serve(Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3]))
