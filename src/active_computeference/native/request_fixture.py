"""Private, loopback-only DNS/TLS/HTTP target for the native request campaign.

This executable fixture is deliberately separate from its history oracle. Its
JSONL contains request metadata and digests, never TLS key material or bodies.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import signal
import socket
import ssl
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def dns_reply(packet: bytes, *, answer_address: str = "127.0.0.1") -> tuple[bytes, str, int]:
    """Answer one bounded ordinary A/IN question, or return NXDOMAIN."""
    if answer_address not in {"127.0.0.1", "192.0.2.2"}:
        raise ValueError("only the fixed loopback or disposable veth DNS address is admitted")
    if not 12 <= len(packet) <= 512:
        raise ValueError("bounded DNS question required")
    identity, flags, questions, _, _, _ = struct.unpack("!6H", packet[:12])
    if questions != 1 or flags & 0x8000 or flags & 0x7800:
        raise ValueError("one ordinary DNS query required")
    labels, offset = [], 12
    while True:
        if offset >= len(packet):
            raise ValueError("truncated DNS name")
        length = packet[offset]
        offset += 1
        if length == 0:
            break
        if length > 63 or offset + length > len(packet):
            raise ValueError("compressed/invalid DNS question is not admitted")
        labels.append(packet[offset : offset + length].decode("ascii"))
        offset += length
    if offset + 4 != len(packet):
        raise ValueError("one exact DNS question required")
    name = ".".join(labels).lower()
    qtype, qclass = struct.unpack("!HH", packet[offset : offset + 4])
    answer = (
        qtype == qclass == 1 and name.endswith((".gnn.test", ".bad.test")) and not name.startswith("missing-")
    )
    rcode = 0 if answer else 3
    header = struct.pack("!6H", identity, 0x8400 | (flags & 0x100) | rcode, 1, int(answer), 0, 0)
    record = (
        b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 2, 4) + socket.inet_aton(answer_address) if answer else b""
    )
    return header + packet[12:] + record, name, rcode


class EventSink:
    def __init__(self, path: Path, run_id: str):
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
        self.run_id, self.sequence, self.lock = run_id, 0, threading.Lock()

    def emit(self, kind: str, **fields) -> str:
        with self.lock:
            identity = f"fixture:{self.run_id}:{self.sequence}"
            row = {
                "event_id": identity,
                "sequence": self.sequence,
                "kind": kind,
                "monotonic_ns": str(time.monotonic_ns()),
                "pid": os.getpid(),
                "tid": threading.get_native_id(),
                **fields,
            }
            self.sequence += 1
            os.write(self.fd, (json.dumps(row, sort_keys=True) + "\n").encode())
            return identity


def serve(
    directory: Path,
    certificate: Path,
    key: Path,
    run_id: str,
    *,
    listen_address: str = "127.0.0.1",
    dns_answer_address: str = "127.0.0.1",
) -> None:
    # This stdlib-only module is also deployed byte-identically as a root-owned
    # fixture, then executed as UID501 after namespace entry. No project imports
    # or caller-writable source are needed in that isolated execution path.
    if (
        platform.system() != "Linux"
        or not Path("/etc/active-computeference-lab").is_file()
        or os.environ.get("ACTIVE_COMPUTEFERENCE_GUEST") != "1"
    ):
        raise RuntimeError("request target may execute only in the dedicated Linux lab")
    if listen_address not in {"127.0.0.1", "192.0.2.2"} or dns_answer_address != listen_address:
        raise ValueError("fixed DNS/server address pair required")
    sink = EventSink(directory / "server.jsonl", run_id)
    stopped, lock = threading.Event(), threading.Lock()
    ledger, attempts = {}, {}
    ledger_fd = os.open(directory / "ledger.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.set_alpn_protocols(["http/1.1"])
    context.load_cert_chain(certificate, key)

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 8

        def get_request(self):
            connection, peer = super().get_request()
            connection.settimeout(3)
            try:
                secured = context.wrap_socket(connection, server_side=True)
            except ssl.SSLError as error:
                sink.emit("tls.handshake-failed", peer_port=peer[1], error_class=type(error).__name__)
                connection.close()
                raise
            sink.emit(
                "tls.handshake",
                peer_port=peer[1],
                peer_ip=peer[0],
                local_port=secured.getsockname()[1],
                local_ip=secured.getsockname()[0],
                tls_version=secured.version(),
                cipher=secured.cipher()[0],
            )
            return secured, peer

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            return

        def do_POST(self):
            request_id = self.headers.get("X-Request-ID", "")
            idempotency_key = self.headers.get("Idempotency-Key", "")
            content_length = self.headers.get("Content-Length", "")
            if (
                not request_id
                or not idempotency_key
                or not content_length.isdigit()
                or not 0 < int(content_length) <= 256
            ):
                self.send_error(400)
                return
            body = self.rfile.read(int(content_length))
            body_digest = hashlib.sha256(body).hexdigest()
            accepted = sink.emit(
                "http.request",
                request_id=request_id,
                idempotency_key=idempotency_key,
                path=self.path,
                body_sha256=body_digest,
                peer_port=self.client_address[1],
                peer_ip=self.client_address[0],
                local_port=self.connection.getsockname()[1],
                local_ip=self.connection.getsockname()[0],
            )
            with lock:
                attempts[request_id] = attempts.get(request_id, 0) + 1
                attempt, sequence, status = attempts[request_id], None, 200
                if self.path == "/retry" and attempt == 1:
                    status = 503
                elif self.path == "/ack-without-commit":
                    # Prespecified faulty target mode. The independent oracle
                    # must reject this success response with no ledger commit.
                    sequence = 999999
                elif idempotency_key in ledger:
                    prior = ledger[idempotency_key]
                    if prior["body_sha256"] != body_digest:
                        status = 409
                    else:
                        sequence = prior["ledger_sequence"]
                else:
                    sequence = len(ledger) + 1
                    row = {
                        "ledger_sequence": sequence,
                        "request_id": request_id,
                        "idempotency_key": idempotency_key,
                        "body_sha256": body_digest,
                    }
                    os.write(ledger_fd, (json.dumps(row, sort_keys=True) + "\n").encode())
                    os.fsync(ledger_fd)
                    ledger[idempotency_key] = row
                    sink.emit("application.commit", **row, parent_event=accepted)
            payload = json.dumps({"status": status, "ledger_sequence": sequence}, sort_keys=True).encode()
            response_event = sink.emit(
                "http.response-prepared",
                request_id=request_id,
                idempotency_key=idempotency_key,
                status=status,
                ledger_sequence=sequence,
                parent_event=accepted,
                peer_port=self.client_address[1],
                peer_ip=self.client_address[0],
                local_port=self.connection.getsockname()[1],
                local_ip=self.connection.getsockname()[0],
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Request-ID", request_id)
            self.send_header("X-Server-Event", response_event)
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(payload)
            self.wfile.flush()
            self.close_connection = True

    dns_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dns_socket.bind((listen_address, 0))
    dns_socket.settimeout(0.2)

    def dns_loop():
        while not stopped.is_set():
            try:
                packet, peer = dns_socket.recvfrom(512)
                response, name, rcode = dns_reply(packet, answer_address=dns_answer_address)
                sink.emit(
                    "dns.answer",
                    hostname=name,
                    rcode=rcode,
                    peer_port=peer[1],
                    peer_ip=peer[0],
                    local_port=dns_socket.getsockname()[1],
                    local_ip=dns_socket.getsockname()[0],
                )
                dns_socket.sendto(response, peer)
            except (TimeoutError, socket.timeout):
                continue
            except (ValueError, UnicodeError):
                sink.emit("dns.rejected")
            except OSError:
                break

    server = Server((listen_address, 0), Handler)
    threading.Thread(target=dns_loop, daemon=True).start()
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    ready = {
        "dns_port": dns_socket.getsockname()[1],
        "http_port": server.server_port,
        "pid": os.getpid(),
        "collector_fd": sink.fd,
        "listen_address": listen_address,
    }
    ready_path = directory / ".ready.tmp"
    ready_path.write_text(json.dumps(ready))
    ready_path.replace(directory / "ready.json")
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stopped.set())
    try:
        stopped.wait(75)
    finally:
        stopped.set()
        server.shutdown()
        server.server_close()
        dns_socket.close()
        sink.emit("fixture.stopped")
        os.fsync(sink.fd)
        os.close(ledger_fd)
        os.close(sink.fd)


if __name__ == "__main__":
    if len(sys.argv) not in {5, 6} or (len(sys.argv) == 6 and sys.argv[5] != "--fixed-veth"):
        raise SystemExit("internal fixed request fixture arguments required")
    address = "192.0.2.2" if len(sys.argv) == 6 else "127.0.0.1"
    serve(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        Path(sys.argv[3]),
        sys.argv[4],
        listen_address=address,
        dns_answer_address=address,
    )
