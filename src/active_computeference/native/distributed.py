"""Disposable native distributed-system experiments, admitted inside the lab VM.

No existing etcd/Kubernetes endpoint or operator kubeconfig is used. Native
measurements, finite history checks and interoperability evidence stay distinct.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.metadata
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable


def check_register_history(
    history: list[dict[str, Any]], *, initial: str | None = None, max_states: int = 100000
) -> dict[str, Any]:
    """Bounded exhaustive linearizability checker for one read/write/CAS register.

    Completed operations have start/end monotonic timestamps, operation, argument
    and result. Incomplete/failed requests are explicitly inconclusive rather
    than guessed successful. The oracle is independent of etcd internals.
    """
    if len(history) > 20 or not 1 <= max_states <= 1_000_000:
        raise ValueError("register checker requires <=20 operations and a bounded search budget")
    for operation in history:
        if operation.get("operation") not in {"write", "read", "cas"}:
            raise ValueError("unsupported history operation")
        if (
            type(operation.get("start_ns")) is not int
            or type(operation.get("end_ns")) is not int
            or operation["end_ns"] < operation["start_ns"]
        ):
            raise ValueError("invalid history time interval")
        if operation.get("outcome") != "ok":
            return {
                "outcome": "inconclusive",
                "reason": "incomplete or uncertain native request",
                "searched_states": 0,
            }
    count = len(history)
    predecessors = [
        sum(1 << j for j, other in enumerate(history) if j != i and other["end_ns"] < operation["start_ns"])
        for i, operation in enumerate(history)
    ]
    seen: set[tuple[int, str | None]] = set()
    exhausted = False

    def search(done: int, value: str | None, order: list[int]) -> list[int] | None:
        nonlocal exhausted
        if done == (1 << count) - 1:
            return order
        key = (done, value)
        if key in seen:
            return None
        if len(seen) >= max_states:
            exhausted = True
            return None
        seen.add(key)
        for index, operation in enumerate(history):
            if done & (1 << index) or predecessors[index] & ~done:
                continue
            kind, result = operation["operation"], operation.get("result")
            next_value = value
            if kind == "write":
                if result is not True:
                    continue
                next_value = operation.get("value")
            elif kind == "read":
                if result != value:
                    continue
            else:
                expected_success = value == operation.get("expected")
                if type(result) is not bool or result != expected_success:
                    continue
                if result:
                    next_value = operation.get("value")
            answer = search(done | (1 << index), next_value, order + [index])
            if answer is not None:
                return answer
        return None

    order = search(0, initial, [])
    return {
        "outcome": "passed" if order is not None else "inconclusive" if exhausted else "failed",
        "linearization": order,
        "searched_states": len(seen),
        "max_states": max_states,
        "scope": "one finite completed read/write/CAS register history; no unbounded liveness proof",
    }


def _url_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 1.0) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    # Loopback experiments must not inherit a proxy to an unrelated service.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        raw = response.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("native HTTP result exceeds 1 MiB")
    return json.loads(raw)


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=2)


def redact_server_log(raw: str) -> str:
    lines = []
    inside_key = False
    for line in raw.splitlines():
        if "BEGIN" in line and "PRIVATE KEY" in line:
            inside_key = True
        if inside_key or re.search(
            r"token|password|client-key-data|client-certificate-data|certificate-authority-data|PRIVATE.?KEY",
            line,
            re.IGNORECASE,
        ):
            lines.append("[credential-related server log line redacted]")
        else:
            lines.append(line)
        if "END" in line and "PRIVATE KEY" in line:
            inside_key = False
    return "\n".join(lines)


def redact_quic_tokens(value: Any) -> tuple[Any, list[str]]:
    """Retain protocol evidence without exporting ephemeral reset/session tokens."""
    removed = []

    def visit(item, path):
        if isinstance(item, dict):
            sanitized = {}
            for key, child in item.items():
                location = path + "/" + key.replace("~", "~0").replace("/", "~1")
                if re.search(r"(?:^|_)(?:token|secret|password|ticket)(?:$|_)", key, re.IGNORECASE):
                    removed.append(location)
                else:
                    sanitized[key] = visit(child, location)
            return sanitized
        if isinstance(item, list):
            return [visit(child, path + "/" + str(index)) for index, child in enumerate(item)]
        return item

    return visit(value, ""), removed


def probe_etcd(path: Path, run: Callable, *, values=("42", "43", "44"), heartbeat_ms=100, election_ms=1000,
               epoch_deadline_seconds=None) -> dict[str, Any]:
    from .probes import ProbeUnavailable, _check, _tool

    if len(values) != 3 or any(type(value) is not str or not value or len(value) > 64 for value in values):
        raise ValueError("three bounded explicit native register input strings required")
    if type(heartbeat_ms) is not int or type(election_ms) is not int or not 50 <= heartbeat_ms <= 200 or not heartbeat_ms * 5 <= election_ms <= 2000:
        raise ValueError("bounded native heartbeat/election configuration required")
    initial_value, cas_value, final_value = values
    etcd, etcdctl = _tool("etcd"), _tool("etcdctl")
    run([etcd, "--version"], timeout=3)
    run([etcdctl, "version"], timeout=3)
    client_ports, peer_ports = [_port() for _ in range(3)], [_port() for _ in range(3)]
    endpoints = [f"http://127.0.0.1:{port}" for port in client_ports]
    cluster = ",".join(f"n{i}=http://127.0.0.1:{port}" for i, port in enumerate(peer_ports))
    processes: list[subprocess.Popen] = []
    logs = []
    server_commands = []
    history: list[dict[str, Any]] = []
    raw_transactions = []
    killed_member = None
    started_ns = time.monotonic_ns()
    try:
        for index in range(3):
            log = (path / f"etcd-{index}.log").open("w+b")
            logs.append(log)
            argv = [
                etcd,
                "--name",
                f"n{index}",
                "--data-dir",
                str(path / f"member-{index}"),
                "--listen-client-urls",
                endpoints[index],
                "--advertise-client-urls",
                endpoints[index],
                "--listen-peer-urls",
                f"http://127.0.0.1:{peer_ports[index]}",
                "--initial-advertise-peer-urls",
                f"http://127.0.0.1:{peer_ports[index]}",
                "--initial-cluster",
                cluster,
                "--initial-cluster-token",
                "gnn-disposable-register-v1",
                "--initial-cluster-state",
                "new",
                "--heartbeat-interval",
                str(heartbeat_ms),
                "--election-timeout",
                str(election_ms),
            ]
            server_commands.append(argv)
            processes.append(
                subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                    env={**os.environ, "ETCD_UNSUPPORTED_ARCH": "arm64"},
                )
            )
        deadline = time.monotonic() + 15
        while True:
            try:
                if all(
                    _url_json(endpoint + "/health", timeout=0.3).get("health") in ("true", True)
                    for endpoint in endpoints
                ):
                    break
            except (OSError, ValueError, urllib.error.URLError):
                pass
            if time.monotonic() >= deadline or any(p.poll() is not None for p in processes):
                raise ProbeUnavailable("three isolated etcd members did not become healthy within 15 seconds")
            time.sleep(0.1)
        prefix = [etcdctl, "--dial-timeout=1s", "--command-timeout=2s", "--write-out=json"]

        operation_deadline_ns = None

        def operation(
            kind: str, value: str | None = None, *, endpoint: str = endpoints[0], expected: str | None = None
        ) -> Any:
            start = time.monotonic_ns()
            if kind == "cas":

                def encoded(text):
                    return base64.b64encode(text.encode()).decode()

                transaction = {
                    "compare": [
                        {
                            "target": "VALUE",
                            "result": "EQUAL",
                            "key": encoded("gnn-register"),
                            "value": encoded(expected),
                        }
                    ],
                    "success": [{"request_put": {"key": encoded("gnn-register"), "value": encoded(value)}}],
                    "failure": [],
                }
                response = _url_json(endpoint + "/v3/kv/txn", transaction, timeout=3)
                raw_transactions.append({"request": transaction, "response": response})
                result = bool(response.get("succeeded"))
                success = True
            else:
                command = (
                    prefix + ["--endpoints=" + endpoint, "put", "gnn-register", value]
                    if kind == "write"
                    else prefix + ["--endpoints=" + endpoint, "get", "gnn-register"]
                )
                timeout = 4 if operation_deadline_ns is None else max(.001,min(4,(operation_deadline_ns-time.monotonic_ns())/1e9))
                receipt = run(command, timeout=timeout)
                success = receipt["outcome"] == "passed"
                response = json.loads(receipt["stdout"]) if success else {}
                result = (
                    True
                    if kind == "write" and success
                    else base64.b64decode(response["kvs"][0]["value"]).decode()
                    if response.get("kvs")
                    else None
                )
            history.append(
                {
                    "operation": kind,
                    "value": value,
                    "expected": expected,
                    "result": result,
                    "start_ns": start,
                    "end_ns": time.monotonic_ns(),
                    "outcome": "ok" if success else "uncertain",
                    "endpoint": endpoint,
                }
            )
            return result

        operation("write", initial_value)
        before = [operation("read", endpoint=endpoint) for endpoint in endpoints]
        cas = operation("cas", cas_value, expected=initial_value)
        status = run(prefix + ["--endpoints=" + ",".join(endpoints), "endpoint", "status"], timeout=5)
        from .etcd_status import decode_endpoint_status

        initial_status = decode_endpoint_status(status, endpoints)
        leader = initial_status["leader_id"]
        if leader is None:
            raise ProbeUnavailable("initial native status has no consistently reported owned leader; no fault injected")
        leader_endpoint = next(
            endpoint for endpoint, member in initial_status["members"].items() if member == leader
        )
        killed_member = endpoints.index(leader_endpoint)
        # Abruptly stop only our disposable member: SIGTERM would permit a
        # graceful Raft leadership transfer and would be a different fault.
        fault_start_ns = time.monotonic_ns()
        os.killpg(processes[killed_member].pid, signal.SIGKILL)
        processes[killed_member].wait(timeout=2)
        fault = {
            "kind": "owned-member-process-crash",
            "signal": "SIGKILL",
            "member_index": killed_member,
            "process_returncode": processes[killed_member].returncode,
            "persistent_storage": "preserved in experiment scratch; no power-loss model",
            "monotonic_ns": str(fault_start_ns), "previous_leader_id": str(leader),
        }
        remaining = [endpoint for index, endpoint in enumerate(endpoints) if index != killed_member]
        election_start = fault_start_ns
        if epoch_deadline_seconds is not None:
            if epoch_deadline_seconds != 15:
                raise ValueError('only the prespecified15s leader-loss epoch is admitted')
            operation_deadline_ns = fault_start_ns + 15_000_000_000
            epoch_receipts, new_leader = [], None
            after, final, progress = None, [], False
            while time.monotonic_ns() < operation_deadline_ns:
                budget = max(.001,min(2,(operation_deadline_ns-time.monotonic_ns())/1e9))
                receipt = run(prefix + ['--endpoints='+','.join(remaining),'endpoint','status'],timeout=budget)
                epoch_receipts.append({'receipt':receipt,'observed_monotonic_ns':str(time.monotonic_ns())})
                if receipt.get('returncode') == 0 and receipt.get('output_truncated') is False:
                    current = decode_endpoint_status(
                        receipt, remaining, cluster_id=initial_status["cluster_id"],
                        members={endpoint:initial_status["members"][endpoint] for endpoint in remaining},
                    )
                    epoch_receipts[-1]["status_projection"] = current
                    if current["leader_id"] is not None and current["leader_id"] != leader:
                        new_leader = current["leader_id"]
                        break
                time.sleep(min(.1,max(0,(operation_deadline_ns-time.monotonic_ns())/1e9)))
            if new_leader is not None and time.monotonic_ns() < operation_deadline_ns:
                after = operation('read',endpoint=remaining[0])
                written = operation('write',final_value,endpoint=remaining[0]) if time.monotonic_ns() < operation_deadline_ns else None
                for endpoint in remaining:
                    if time.monotonic_ns() < operation_deadline_ns:
                        final.append(operation('read',endpoint=endpoint))
                progress = after == cas_value and written is True and final == [final_value]*2 and time.monotonic_ns() <= operation_deadline_ns
            # An observed lack of progress at the actual absolute deadline is
            # an operation failure, distinct from unavailable instrumentation.
            if not progress:
                time.sleep(max(0,(operation_deadline_ns-time.monotonic_ns())/1e9))
            end_ns = time.monotonic_ns()
            epoch = {'fault_monotonic_ns':str(fault_start_ns),'deadline_monotonic_ns':str(operation_deadline_ns),
                     'completed_monotonic_ns':str(end_ns),'previous_leader_id':str(leader),
                     'new_leader_id':str(new_leader) if new_leader is not None else None,
                     'observer_complete':True,'quorum_progress':progress,
                     'deadline_expired':not progress and end_ns >= operation_deadline_ns,
                     'leader_status_observations':epoch_receipts,'read_before_new_write':after,'quorum_readback':final}
            oracle = check_register_history(history)
            return {'assertions':[_check('new leader and exact quorum register progress within absolute15s epoch',progress)],
                    'history':history,'configuration':{'register_values':list(values),'heartbeat_ms':heartbeat_ms,'election_ms':election_ms},
                    'history_oracle':oracle,'raw_transactions':raw_transactions,'initial_status_receipt':status,'initial_status_projection':initial_status,'fault':fault,'leader_loss_epoch':epoch,
                    'measurements':{'failover_observation_ns':end_ns-fault_start_ns,'elapsed_ns':end_ns-started_ns,'killed_member':killed_member,'members':3},
                    'scope':'disposable elected-leader process crash, full absolute recovery deadline; no physical durability claim'}
        deadline = time.monotonic() + 15
        while True:
            try:
                if all(
                    _url_json(endpoint + "/health", timeout=0.5).get("health") in ("true", True)
                    for endpoint in remaining
                ):
                    break
            except (OSError, ValueError, urllib.error.URLError):
                pass
            if time.monotonic() >= deadline:
                raise ProbeUnavailable("remaining etcd quorum did not recover within 15 seconds")
            time.sleep(0.1)
        failover_ns = time.monotonic_ns() - election_start
        after = operation("read", endpoint=remaining[0])
        operation("write", final_value, endpoint=remaining[0])
        final = [operation("read", endpoint=endpoint) for endpoint in remaining]
        oracle = check_register_history(history)
        return {
            "assertions": [
                _check("three native Raft members agree on committed proposal", before == [initial_value] * 3),
                _check("native atomic compare-and-swap commits once", cas is True),
                _check("acknowledged state survives elected-leader process crash", after == cas_value),
                _check("remaining quorum commits new state after failover", final == [final_value] * 2),
                _check(
                    "independent finite history oracle finds a valid real-time linearization",
                    oracle["outcome"] == "passed",
                ),
            ],
            "history": history,
            "configuration": {"register_values": list(values), "heartbeat_ms": heartbeat_ms, "election_ms": election_ms},
            "history_oracle": oracle,
            "raw_transactions": raw_transactions,
            "initial_status_receipt": status,
            "initial_status_projection": initial_status,
            "fault": fault,
            "measurements": {
                "failover_observation_ns": failover_ns,
                "elapsed_ns": time.monotonic_ns() - started_ns,
                "killed_member": killed_member,
                "members": 3,
            },
            "scope": "disposable three-member etcd crash-fault register campaign; no Byzantine, arbitrary membership, unbounded liveness or production calibration claim",
        }
    finally:
        for process in processes:
            _stop(process)
        for log in logs:
            log.close()
        # Raw server output is preserved alongside command receipts in the result's scratch directory.
        # Harness captures these files before the disposable directory is removed.
        (path / "etcd-process-receipt.json").write_text(
            json.dumps(
                {
                    "argv": server_commands,
                    "executable_sha256": hashlib.sha256(Path(etcd).read_bytes()).hexdigest(),
                    "process_returncodes": [process.returncode for process in processes],
                    "logs": {
                        f"member-{index}": (path / f"etcd-{index}.log").read_text(errors="replace")[:131072]
                        for index in range(len(logs))
                    },
                },
                sort_keys=True,
            )
        )


def probe_quic(path: Path, run: Callable) -> dict[str, Any]:
    from .probes import ProbeUnavailable, _certificate, _check

    try:
        from aioquic.asyncio import QuicConnectionProtocol, connect, serve
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.events import StreamDataReceived
        from aioquic.quic.logger import QuicFileLogger
    except ImportError as error:
        raise ProbeUnavailable("aioquic native QUIC endpoint dependency is unavailable") from error
    certificate, key = _certificate(path, run)

    class EchoProtocol(QuicConnectionProtocol):
        def quic_event_received(self, event) -> None:
            if isinstance(event, StreamDataReceived):
                self._quic.send_stream_data(event.stream_id, event.data, end_stream=event.end_stream)
                self.transmit()

    payload = b"QUIC v1 exact stream state\x00\xff" * 32
    qlog = path / "qlog"
    qlog.mkdir()

    async def exchange() -> tuple[bytes, int]:
        configuration = QuicConfiguration(
            is_client=False, alpn_protocols=["gnn-fixture-v1"], quic_logger=QuicFileLogger(str(qlog))
        )
        configuration.load_cert_chain(str(certificate), str(key))
        port = _port()
        server = await serve("127.0.0.1", port, configuration=configuration, create_protocol=EchoProtocol)
        client = QuicConfiguration(
            is_client=True,
            alpn_protocols=["gnn-fixture-v1"],
            server_name="localhost",
            quic_logger=QuicFileLogger(str(qlog)),
        )
        client.load_verify_locations(cafile=str(certificate))
        started = time.monotonic_ns()
        try:
            async with connect("127.0.0.1", port, configuration=client) as connection:
                reader, writer = await connection.create_stream()
                writer.write(payload)
                writer.write_eof()
                returned = await asyncio.wait_for(reader.read(), timeout=5)
            return returned, time.monotonic_ns() - started
        finally:
            server.close()

    received, elapsed = asyncio.run(asyncio.wait_for(exchange(), timeout=12))
    peer = shutil.which("quiche-client") or shutil.which("quiche-client-http3")
    interoperability: dict[str, Any] = {
        "outcome": "unavailable",
        "reason": "Independently selected quiche client is unavailable.",
    }
    if peer:
        from aioquic.h3.connection import H3Connection
        from aioquic.h3.events import HeadersReceived
        from aioquic.quic.events import ProtocolNegotiated

        marker = b"independent-quiche-aioquic-http3-42"

        class Http3Protocol(QuicConnectionProtocol):
            http = None

            def quic_event_received(self, event) -> None:
                if isinstance(event, ProtocolNegotiated):
                    self.http = H3Connection(self._quic)
                if self.http is not None:
                    for http_event in self.http.handle_event(event):
                        if isinstance(http_event, HeadersReceived):
                            self.http.send_headers(
                                http_event.stream_id,
                                [
                                    (b":status", b"200"),
                                    (b"content-type", b"text/plain"),
                                    (b"content-length", str(len(marker)).encode()),
                                ],
                            )
                            self.http.send_data(http_event.stream_id, marker, end_stream=True)
                    self.transmit()

        async def interoperate() -> dict[str, Any]:
            configuration = QuicConfiguration(
                is_client=False, alpn_protocols=["h3"], quic_logger=QuicFileLogger(str(qlog))
            )
            configuration.load_cert_chain(str(certificate), str(key))
            port = _port()
            server = await serve(
                "127.0.0.1", port, configuration=configuration, create_protocol=Http3Protocol
            )
            try:
                result = await asyncio.to_thread(
                    run,
                    [
                        peer,
                        "--http-version",
                        "HTTP/3",
                        "--wire-version",
                        "1",
                        "--idle-timeout",
                        "3000",
                        "--trust-origin-ca-pem",
                        str(certificate),
                        "--connect-to",
                        f"127.0.0.1:{port}",
                        f"https://localhost:{port}/fixture",
                    ],
                    timeout=10,
                )
                passed = result["outcome"] == "passed" and marker.decode() in result["stdout"]
                return {
                    "outcome": "passed" if passed else "failed",
                    "client": "quiche",
                    "server": "aioquic",
                    "application": "HTTP3 fixed-body fixture",
                    "response_marker": marker.decode(),
                    "command_receipt": result,
                }
            finally:
                server.close()

        interoperability = asyncio.run(asyncio.wait_for(interoperate(), timeout=15))
    files = sorted(qlog.glob("*.qlog"))
    traces = []
    for file in files:
        sanitized, removed = redact_quic_tokens(
            json.loads(file.read_text()) if file.stat().st_size <= 2 * 1024 * 1024 else None
        )
        traces.append(
            {
                "filename": file.name,
                "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                "bytes": file.stat().st_size,
                "qlog": sanitized,
                "redacted_field_paths": removed,
                "raw_credential_bytes_exported": False,
                "hash_scope": "original private qlog bytes; exported protocol body omits ephemeral credentials",
            }
        )
    assertions = [
        _check("actual encrypted QUIC stream round trip preserves exact bytes", received == payload),
        _check("endpoint qlog evidence captured", bool(files)),
    ]
    if peer:
        assertions.append(
            _check(
                "independent quiche HTTP3 client interoperates with aioquic server",
                interoperability["outcome"] == "passed",
            )
        )
    return {
        "assertions": assertions,
        "probe_outcome": interoperability["outcome"],
        "executed_capability_outcome": "passed" if received == payload else "failed",
        "measurements": {
            "handshake_and_stream_ns": elapsed,
            "payload_bytes": len(payload),
            "aioquic_version": importlib.metadata.version("aioquic"),
        },
        "qlog_traces": traces,
        "interoperability": interoperability,
        "scope": "actual local QUIC stream and optional independently executed quiche/aioquic HTTP3 interop; migration and fault recovery remain unqualified",
    }


def probe_k3s(path: Path, run: Callable) -> dict[str, Any]:
    from .probes import ProbeUnavailable, _check, _tool

    helper = Path("/usr/local/sbin/computeference-action")
    if helper.is_file() and os.geteuid() != 0:
        receipt = run([_tool("sudo"), "-n", str(helper), "k3s-experiment"], timeout=90)
        if receipt["outcome"] == "passed":
            try:
                result = json.loads(receipt["stdout"])
            except json.JSONDecodeError as error:
                receipt["stdout"] = redact_server_log(receipt["stdout"])
                receipt["stderr"] = redact_server_log(receipt["stderr"])
                raise ProbeUnavailable("root-owned k3s helper did not return valid JSON") from error
            if "server_log" in result:
                result["server_log"] = redact_server_log(result["server_log"])
                result["server_log_credential_redaction"] = True
            receipt["original_stdout_sha256"] = hashlib.sha256(receipt["stdout"].encode()).hexdigest()
            receipt["stdout"] = json.dumps(result)
            receipt["stderr"] = redact_server_log(receipt["stderr"])
            receipt["credential_redacted"] = True
            return result
        receipt["stdout"] = redact_server_log(receipt["stdout"])
        receipt["stderr"] = redact_server_log(receipt["stderr"])
        raise ProbeUnavailable(
            "root-owned k3s-experiment action is not admitted or failed; no arbitrary sudo fallback"
        )
    k3s = _tool("k3s")
    run([k3s, "--version"], timeout=3)
    interfaces = run([_tool("ip"), "-j", "-4", "address", "show", "scope", "global"], timeout=3)
    addresses = [
        entry["local"]
        for interface in json.loads(interfaces["stdout"])
        for entry in interface.get("addr_info", [])
        if entry.get("family") == "inet"
        and ipaddress.ip_address(entry["local"]).is_private
        and not ipaddress.ip_address(entry["local"]).is_loopback
    ]
    if not addresses:
        raise ProbeUnavailable(
            "k3s requires a guest-private advertise address while listeners remain loopback"
        )
    port = _port()
    kubeconfig = path / "disposable-kubeconfig.yaml"
    command = [
        k3s,
        "server",
        "--disable-agent",
        "--disable",
        "traefik,servicelb,metrics-server,local-storage,coredns",
        "--data-dir",
        str(path / "control-plane"),
        "--bind-address",
        "127.0.0.1",
        "--advertise-address",
        addresses[0],
        "--https-listen-port",
        str(port),
        "--write-kubeconfig",
        str(kubeconfig),
        "--write-kubeconfig-mode",
        "600",
    ]
    if os.geteuid() != 0:
        # Rootless namespace admission may fail on a particular VM; report it.
        command.append("--rootless")
    log = (path / "k3s.log").open("w+b")
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
    )
    try:
        deadline = time.monotonic() + 35
        prefix = [k3s, "kubectl", "--kubeconfig", str(kubeconfig), "--request-timeout=2s"]
        while True:
            if kubeconfig.is_file():
                ready = run(prefix + ["get", "--raw=/readyz"], timeout=3)
                if ready["outcome"] == "passed" and ready["stdout"].strip() == "ok":
                    break
            if process.poll() is not None or time.monotonic() >= deadline:
                raise ProbeUnavailable(
                    "disposable k3s root/rootless control plane did not become ready within 35 seconds"
                )
            time.sleep(0.2)
        namespace = "gnn-disposable-fixture"
        created = run(prefix + ["create", "namespace", namespace], timeout=4)
        initial = run(
            prefix
            + ["-n", namespace, "create", "configmap", "state", "--from-literal=value=42", "-o", "json"],
            timeout=4,
        )
        first = json.loads(initial["stdout"]) if initial["outcome"] == "passed" else {}
        patch = run(
            prefix
            + [
                "-n",
                namespace,
                "patch",
                "configmap",
                "state",
                "--type=merge",
                "-p",
                '{"data":{"value":"43"}}',
                "-o",
                "json",
            ],
            timeout=4,
        )
        second = json.loads(patch["stdout"]) if patch["outcome"] == "passed" else {}
        version = first.get("metadata", {}).get("resourceVersion", "0")
        watch = run(
            prefix
            + [
                "get",
                "--raw="
                + f"/api/v1/namespaces/{namespace}/configmaps?watch=true&resourceVersion={version}&fieldSelector=metadata.name%3Dstate&timeoutSeconds=2",
            ],
            timeout=5,
        )
        events = [json.loads(line) for line in watch["stdout"].splitlines() if line.strip().startswith("{")]
        conflict_object = dict(first)
        conflict_object["data"] = {"value": "stale-write"}
        stale = path / "stale-configmap.json"
        stale.write_text(json.dumps(conflict_object))
        conflict = run(prefix + ["replace", "-f", str(stale)], timeout=4)
        final = run(prefix + ["-n", namespace, "get", "configmap", "state", "-o", "json"], timeout=4)
        observed = json.loads(final["stdout"]) if final["outcome"] == "passed" else {}
        deleted = run(prefix + ["delete", "namespace", namespace, "--wait=false"], timeout=4)
        return {
            "assertions": [
                _check(
                    "disposable API namespace lifecycle succeeds",
                    created["outcome"] == deleted["outcome"] == "passed",
                ),
                _check(
                    "resourceVersion changes after desired-state patch",
                    first.get("metadata", {}).get("resourceVersion")
                    != second.get("metadata", {}).get("resourceVersion")
                    and bool(second),
                ),
                _check(
                    "stale resourceVersion replace rejected",
                    conflict["outcome"] == "failed" and "Conflict" in conflict["stderr"],
                ),
                _check(
                    "watch observes accepted ConfigMap state transition",
                    any(
                        event.get("type") == "MODIFIED"
                        and event.get("object", {}).get("data") == {"value": "43"}
                        for event in events
                    ),
                ),
                _check(
                    "observed state retains accepted patch after rejected stale write",
                    observed.get("data") == {"value": "43"},
                ),
            ],
            "objects": {"before": first, "after_patch": second, "observed": observed},
            "scope": "disposable k3s API lifecycle/resourceVersion reconciliation; agent disabled, no pod scheduling/resource/isolation qualification",
        }
    finally:
        _stop(process)
        log.close()
        (path / "k3s-process-receipt.json").write_text(
            json.dumps(
                {
                    "argv": command,
                    "returncode": process.returncode,
                    "executable_sha256": hashlib.sha256(Path(k3s).read_bytes()).hexdigest(),
                    "log": (path / "k3s.log").read_text(errors="replace")[:131072],
                }
            )
        )
