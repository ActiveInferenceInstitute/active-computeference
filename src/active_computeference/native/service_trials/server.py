"""Owned bounded HTTP/OpenAPI, mutual-TLS policy and native gRPC target.

The target persists its native request/commit order. Independent finite history
predicates live in oracles.py and do not share this transition implementation.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import signal
import ssl
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from active_computeference.lab import is_guest

from .tls_evidence import context_record, error_record


def openapi() -> dict:
    response = {
        "description": "Declared response",
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "required": ["status"],
                    "properties": {"status": {"type": "integer"}, "value": {"type": ["integer", "null"]}},
                    "additionalProperties": True,
                }
            }
        },
    }
    return {
        "openapi": "3.1.0",
        "info": {"title": "Bounded idempotent research counter", "version": "1.0.0"},
        "paths": {
            "/value": {"get": {"responses": {"200": response}}},
            "/change": {
                "post": {
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["key", "amount"],
                                    "properties": {
                                        "key": {"type": "string", "minLength": 1, "maxLength": 64},
                                        "amount": {"type": "integer", "minimum": -1000, "maximum": 1000},
                                    },
                                    "additionalProperties": False,
                                }
                            }
                        },
                    },
                    "responses": {str(n): response for n in (200, 400, 409, 422, 503)},
                }
            },
        },
    }


def serve(directory: Path, pki: Path, run_id: str) -> None:
    if not is_guest() or str(uuid.UUID(run_id)) != run_id:
        raise PermissionError("fixed owned service requires the dedicated VM")
    import grpc
    from google.protobuf.struct_pb2 import Struct

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory / "events.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
    lock, stop, slots = threading.RLock(), threading.Event(), threading.BoundedSemaphore(2)
    state, ledger, nonces, sequence = 0, {}, set(), 0

    def emit(kind, **fields):
        nonlocal sequence
        with lock:
            row = {
                "sequence": sequence,
                "kind": kind,
                "monotonic_ns": str(time.monotonic_ns()),
                "clock": "CLOCK_MONOTONIC/ns",
                "pid": os.getpid(),
                **fields,
            }
            sequence += 1
            encoded = (json.dumps(row, sort_keys=True, allow_nan=False) + "\n").encode()
            if len(encoded) > 65536:
                raise ValueError("owned server event exceeds the declared 64KiB bound")
            offset = 0
            while offset < len(encoded):
                written = os.write(fd, memoryview(encoded)[offset:])
                if written <= 0:
                    raise OSError("owned server event append made no progress")
                offset += written
            os.fsync(fd)
            return row["sequence"]

    def change(key, amount, request_id, protocol):
        nonlocal state
        with lock:
            if key in ledger:
                if ledger[key][0] != amount:
                    status, value = 409, None
                else:
                    status, value = 200, ledger[key][1]
            else:
                state += amount
                status, value = 200, state
                ledger[key] = (amount, value)
                emit("commit", key=key, amount=amount, value=value, request_id=request_id, protocol=protocol)
            emit(
                "operation",
                key=key,
                amount=amount,
                status=status,
                value=value,
                request_id=request_id,
                protocol=protocol,
            )
            return {"status": status, "value": value}

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 8

        def get_request(self):
            connection, peer = super().get_request()
            connection.settimeout(3)
            return connection, peer

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def reply(self, status, value):
            body = json.dumps(value, sort_keys=True, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(body)
                self.wfile.flush()
                emit("http.response", status=status, path=self.path)
            except OSError as error:
                emit("http.response-lost", status=status, error=type(error).__name__)
            self.close_connection = True

        def do_GET(self):
            if self.path == "/openapi.json":
                self.reply(200, openapi())
            elif self.path == "/value":
                with lock:
                    self.reply(200, {"status": 200, "value": state})
            else:
                self.reply(404, {"status": 404, "value": None})

        def do_POST(self):
            if self.path == "/finish" and self.server.server_port == http.server_port:
                self.reply(200, {"status": 200})
                stop.set()
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdigit() or not 0 < int(length) <= 4096:
                self.reply(400, {"status": 400, "value": None})
                return
            try:
                value = json.loads(self.rfile.read(int(length)))
            except (ValueError, UnicodeError):
                self.reply(400, {"status": 400, "value": None})
                return
            if self.path == "/authorize" and isinstance(self.connection, ssl.SSLSocket):
                subject = dict(
                    item for group in self.connection.getpeercert().get("subject", ()) for item in group
                ).get("commonName", "")
                if (
                    not isinstance(value, dict)
                    or set(value) != {"action", "nonce"}
                    or not all(isinstance(v, str) and 0 < len(v) <= 64 for v in value.values())
                ):
                    self.reply(422, {"status": 422, "value": None})
                    return
                with lock:
                    status = (
                        403
                        if subject != "writer" or value["action"] != "increment"
                        else 409
                        if value["nonce"] in nonces
                        else 200
                    )
                    if status == 200:
                        nonces.add(value["nonce"])
                    emit(
                        "authorization",
                        subject=subject,
                        action=value["action"],
                        nonce=value["nonce"],
                        status=status,
                        native_peer_certificate_sha256=hashlib.sha256(
                            self.connection.getpeercert(binary_form=True)
                        ).hexdigest(),
                    )
                self.reply(status, {"status": status, "value": len(nonces)})
                return
            if self.path != "/change":
                self.reply(404, {"status": 404, "value": None})
                return
            if (
                not isinstance(value, dict)
                or set(value) != {"key", "amount"}
                or not isinstance(value["key"], str)
                or not 1 <= len(value["key"]) <= 64
                or type(value["amount"]) is not int
                or not -1000 <= value["amount"] <= 1000
            ):
                self.reply(422, {"status": 422, "value": None})
                return
            rid = self.headers.get("X-Request-ID", "")[:64]
            response = change(value["key"], value["amount"], rid, "http")
            self.reply(response["status"], response)

    def deserialize(raw):
        value = Struct()
        value.ParseFromString(raw)
        return value

    def as_struct(value):
        result = Struct()
        result.update(value)
        return result

    def rpc(request, context, slow=False):
        values = dict(request)
        key, amount = values.get("key"), values.get("amount")
        rid = values.get("request_id", "")
        if (
            set(values) != {"key", "amount", "request_id"}
            or not isinstance(key, str)
            or not 1 <= len(key) <= 64
            or not isinstance(amount, (float, int))
            or isinstance(amount, bool)
            or not math.isfinite(amount)
            or amount != int(amount)
            or not -1000 <= amount <= 1000
            or not isinstance(rid, str)
            or len(rid) > 64
        ):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "bounded exact integer/key/request contract")
        if not slots.acquire(blocking=False):
            emit("grpc.backpressure", request_id=rid)
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "two owned in-flight requests")
        try:
            emit("grpc.begin", request_id=rid, key=key, slow=slow)
            if slow:
                for _ in range(30):
                    if not context.is_active():
                        emit("grpc.cancel-observed", request_id=rid, key=key)
                        context.abort(grpc.StatusCode.CANCELLED, "cancellation observed before commit")
                    time.sleep(0.01)
            with lock:
                if not context.is_active():
                    emit("grpc.cancel-observed", request_id=rid, key=key)
                    context.abort(grpc.StatusCode.CANCELLED, "inactive before linearization")
                return as_struct(change(key, int(amount), rid, "grpc"))
        finally:
            slots.release()

    grpc_server = grpc.server(
        ThreadPoolExecutor(max_workers=8), options=(("grpc.max_receive_message_length", 4096),)
    )
    grpc_server.add_generic_rpc_handlers(
        (
            grpc.method_handlers_generic_handler(
                "computeference.Counter",
                {
                    "Add": grpc.unary_unary_rpc_method_handler(
                        rpc,
                        request_deserializer=deserialize,
                        response_serializer=lambda v: v.SerializeToString(),
                    ),
                    "SlowAdd": grpc.unary_unary_rpc_method_handler(
                        lambda request, context: rpc(request, context, True),
                        request_deserializer=deserialize,
                        response_serializer=lambda v: v.SerializeToString(),
                    ),
                },
            ),
        )
    )
    grpc_port = grpc_server.add_insecure_port("127.0.0.1:0")
    grpc_server.start()
    http = Server(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(pki / "server.crt", pki / "server.key")
    context.load_verify_locations(pki / "ca.crt")
    context.verify_mode = ssl.CERT_REQUIRED
    tls_context = context_record(
        context,
        role="live-server",
        factory="SSLContext(PROTOCOL_TLS_SERVER)",
        certificate_sha256=hashlib.sha256((pki / "server.crt").read_bytes()).hexdigest(),
        trust_anchor_sha256=hashlib.sha256((pki / "ca.crt").read_bytes()).hexdigest(),
        runtime=ssl.OPENSSL_VERSION,
    )

    class TLSServer(Server):
        def get_request(self):
            connection, peer = super().get_request()
            receipt = {
                "connection_id": str(uuid.uuid4()),
                "service_run_id": run_id,
                "begin_ns": str(time.monotonic_ns()),
                "peer_endpoint": list(peer),
                "local_endpoint": list(connection.getsockname()),
                "tls_context_sha256": tls_context["sha256"],
            }
            emit("tls.handshake.begin", **receipt)
            owned = connection
            try:
                owned = context.wrap_socket(connection, server_side=True, do_handshake_on_connect=False)
                owned.do_handshake()
                emit(
                    "tls.handshake.accepted",
                    **receipt,
                    end_ns=str(time.monotonic_ns()),
                    tls_version=owned.version(),
                    tls_session_id=None,
                    session_scope="unsupported-resumption-profile",
                    peer_certificate_sha256=hashlib.sha256(owned.getpeercert(binary_form=True)).hexdigest(),
                )
                return owned, peer
            except Exception as error:
                owned.close()
                connection.close()
                emit(
                    "tls.handshake.rejected" if isinstance(error, ssl.SSLError) else "tls.handshake.error",
                    **receipt,
                    end_ns=str(time.monotonic_ns()),
                    error=error_record(error),
                    tls_session_id=None,
                    tls_session_status="not-admitted-after-handshake-failure",
                    session_scope="unsupported-resumption-profile",
                    cleanup_confirmed=owned.fileno() == connection.fileno() == -1,
                )
                raise

    https = TLSServer(("127.0.0.1", 0), Handler)
    for server in (http, https):
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    ready = {
        "run_id": run_id,
        "tls_context": tls_context,
        "http_port": http.server_port,
        "https_port": https.server_port,
        "grpc_port": grpc_port,
        "pid": os.getpid(),
        "grpc_runtime": grpc.__version__,
        "tls_runtime": ssl.OPENSSL_VERSION,
        "grpc_wire_contract": "google.protobuf.Struct; amounts restricted to exact integers [-1000,1000]",
    }
    pending = directory / ".ready.tmp"
    pending.write_text(json.dumps(ready, sort_keys=True))
    pending.replace(directory / "ready.json")
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    try:
        stop.wait(150)
    finally:
        for server in (http, https):
            server.shutdown()
            server.server_close()
        grpc_server.stop(1).wait(timeout=3)
        emit("service.stopped", final_value=state, commits=len(ledger))
        os.fsync(fd)
        os.close(fd)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("fixed service fixture requires directory, PKI path and run UUID")
    serve(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
