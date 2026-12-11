"""Owned guest-only service process lifecycle and exact HTTP observations."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import signal
import socket
import ssl
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from active_computeference.files import read_project_regular
from active_computeference.json_codec import loads
from active_computeference.lab import is_guest

from .tls_evidence import context_record, error_record


def _append_receipt(path, value):
    """Bounded append with complete-write accounting before fsync admission."""
    encoded = (json.dumps(value, sort_keys=True, allow_nan=False) + "\n").encode()
    if len(encoded) > 65536:
        raise ValueError("owned client receipt exceeds the declared 64KiB bound")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        offset = 0
        while offset < len(encoded):
            written = os.write(fd, memoryview(encoded)[offset:])
            if written <= 0:
                raise OSError("owned client receipt append made no progress")
            offset += written
        os.fsync(fd)
    finally:
        os.close(fd)


@dataclass
class Fixture:
    process: subprocess.Popen
    directory: Path
    pki: Path
    ready: dict

    attempts: list[dict] = field(default_factory=list)

    def request(self, method, route, body=None, *, subject=None, secure=False, raw=False, attempt_id=None):
        if not is_guest():
            raise RuntimeError("native service requests require the VM")
        attempt = {
            "attempt_id": attempt_id or str(uuid.uuid4()),
            "service_run_id": self.ready["run_id"],
            "begin_ns": str(time.monotonic_ns()),
            "clock": "CLOCK_MONOTONIC/ns",
            "method": method,
            "route": route,
            "credential": subject,
            "secure": bool(subject or secure),
            "tls_version": None,
            "tls_session_id": None,
            "session_scope": "unsupported-resumption-profile",
            "phase": "initializing",
            "outcome": "in-progress",
            "error": None,
            "response": None,
            "cleanup_confirmed": False,
        }
        # Attach before setup, so failure cannot erase earlier attempts or this
        # attempt's context. The raw collector owns this same append-only list.
        self.attempts.append(attempt)
        connection = owned = None
        try:
            _append_receipt(self.directory / "client-attempt-intents.jsonl", attempt)
            payload = body if raw else json.dumps(body).encode() if body is not None else None
            port = self.ready["https_port" if subject or secure else "http_port"]
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
            if subject or secure:
                context = ssl.create_default_context(cafile=str(self.pki / "ca.crt"))
                context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
                if subject:
                    context.load_cert_chain(self.pki / (subject + ".crt"), self.pki / (subject + ".key"))
                attempt["tls_context"] = context_record(
                    context,
                    role="live-client",
                    factory="create_default_context",
                    certificate_sha256=hashlib.sha256(
                        (self.pki / (subject + ".crt")).read_bytes()
                    ).hexdigest()
                    if subject
                    else None,
                    trust_anchor_sha256=hashlib.sha256((self.pki / "ca.crt").read_bytes()).hexdigest(),
                    runtime=ssl.OPENSSL_VERSION,
                )
                attempt["phase"] = "connect"
                owned = socket.create_connection(("127.0.0.1", port), timeout=4)
                attempt["local_endpoint"], attempt["peer_endpoint"] = (
                    list(owned.getsockname()),
                    list(owned.getpeername()),
                )
                attempt["phase"] = "tls-handshake"
                # Retain ownership of the SSLSocket before the handshake starts;
                # otherwise wrap_socket's exceptional path can lose the handle.
                owned = context.wrap_socket(
                    owned, server_hostname="service.gnn.test", do_handshake_on_connect=False
                )
                connection.sock = owned
                owned.do_handshake()
                attempt["tls_version"] = owned.version()
            attempt["phase"] = "request"
            attempt["request_begin_ns"] = str(time.monotonic_ns())
            connection.request(
                method,
                route,
                body=payload,
                headers={"Content-Type": "application/json", "X-Request-ID": attempt["attempt_id"]},
            )
            attempt["phase"] = "response"
            response = connection.getresponse()
            text = response.read(16385)
            if len(text) > 16384:
                raise ValueError("native response exceeds declared budget")
            result = {
                "method": method,
                "route": route,
                "input": body.decode(errors="replace") if raw else body,
                "subject": subject,
                "http_status": response.status,
                "body": json.loads(text),
                "begin_ns": attempt["request_begin_ns"],
                "end_ns": str(time.monotonic_ns()),
                "attempt_id": attempt["attempt_id"],
            }
            attempt["response"] = json.loads(json.dumps(result, allow_nan=False))
            attempt["outcome"] = "response"
            return result
        except Exception as error:
            attempt["outcome"], attempt["error"] = "error", error_record(error)
            raise
        finally:
            cleanup_errors = []
            for resource in (connection, owned):
                if resource is not None:
                    try:
                        resource.close()
                    except OSError as error:
                        cleanup_errors.append(error_record(error))
            attempt["cleanup_errors"] = cleanup_errors
            attempt["cleanup_confirmed"] = not cleanup_errors and (owned is None or owned.fileno() == -1)
            attempt["end_ns"] = str(time.monotonic_ns())
            # Preserve a complete terminal receipt independently of the eventual
            # aggregate. No key or private certificate material is exported.
            _append_receipt(self.directory / "client-attempts.jsonl", attempt)
            if cleanup_errors:
                raise RuntimeError("owned service connection cleanup was not confirmed")

    def finish(self):
        receipt = None
        if self.process.poll() is None:
            try:
                receipt = self.request("POST", "/finish")
            except (OSError, ValueError) as error:
                receipt = {"error": type(error).__name__ + ": " + str(error)}
                os.killpg(self.process.pid, signal.SIGTERM)
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=2)
        rows = [json.loads(line) for line in (self.directory / "events.jsonl").read_text().splitlines()]
        return {
            "finish": receipt,
            "returncode": self.process.returncode,
            "cleanup_confirmed": self.process.poll() is not None,
            "events": rows,
            "log": (self.directory / "service.log").read_text(errors="replace")[-262144:],
        }


def launch(directory: Path, pki: Path, *, tools: dict) -> Fixture:
    if not is_guest():
        raise PermissionError("native service fixture requires dedicated guest")
    worker = Path(tools["paths"]["python"])
    if not worker.is_file():
        raise FileNotFoundError("pinned native gRPC worker is unavailable; no substituted backend")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    with (directory / "service.log").open("xb") as stream:
        process = subprocess.Popen(
            [
                str(worker),
                "-m",
                "active_computeference.native.service_trials.server",
                str(directory),
                str(pki),
                str(uuid.uuid4()),
            ],
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    fixture = None
    not_ready = "native service did not become ready; owned raw log retained"
    try:
        deadline = time.monotonic() + 10
        while process.poll() is None and time.monotonic() < deadline:
            try:
                ready = loads(read_project_regular(directory, "ready.json", 64 * 1024))
            except FileNotFoundError:
                # A missing, or just-removed, readiness file has not been published.
                pass
            except (OSError, ValueError, RecursionError) as error:
                raise RuntimeError(not_ready) from error
            else:
                if not isinstance(ready, dict) or ready.get("pid") != process.pid or any(
                    type(ready.get(k)) is not int or not 1024 <= ready[k] <= 65535
                    for k in ("http_port", "https_port", "grpc_port")
                ):
                    break
                fixture = Fixture(process, directory, pki, ready)
                return fixture
            time.sleep(0.02)
        raise RuntimeError(not_ready)
    finally:
        if fixture is None:
            try:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                # The worker exited between poll and signal. Reap it below.
                pass
            finally:
                process.wait(timeout=2)
