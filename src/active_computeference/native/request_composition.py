"""Measured DNS→TLS→HTTP→TCP/syscall composition with an independent ledger oracle.

This is an empirical loopback composition campaign, not a deterministic semantic
fixture and not whole-layer qualification. All execution is inside the lab VM.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

from active_computeference.paths import state_root
from active_computeference.stack.events import ClockStamp, Event, TypedValue
from active_computeference.stack.harness import run_bounded, target_fingerprint
from active_computeference.stack.native_trials import (
    SyscallObservation,
    causal_order,
    clock_sample,
    measured_clock_map,
    parse_strace,
    syscall_events,
)
from active_computeference.store import digest

from .composition_admission import BootIdentityUnavailable, boot_identity_failure, read_boot_id

PROTOCOL = {
    "id": "native-request-composition-v1",
    "groups": ["pilot-request-01"],
    "evidence_plane": "empirical-virtual",
    "selected_layers": ["S08", "S09", "S10", "S06", "H09"],
    "target": "loopback DNS A/IN TTL2; TLS1.3 HTTP/1.1; explicit application-selected dig result supplied to curl --resolve",
    "cases": [
        {
            "id": "retry-first",
            "request": "retry",
            "key": "stable",
            "path": "/retry",
            "body": "amount=7",
            "http": 503,
        },
        {
            "id": "retry-second",
            "request": "retry",
            "key": "stable",
            "path": "/retry",
            "body": "amount=7",
            "http": 200,
        },
        {
            "id": "duplicate",
            "request": "duplicate",
            "key": "stable",
            "path": "/commit",
            "body": "amount=7",
            "http": 200,
        },
        {
            "id": "conflict",
            "request": "conflict",
            "key": "stable",
            "path": "/commit",
            "body": "amount=8",
            "http": 409,
        },
        {
            "id": "hostname-rejection",
            "request": "hostname",
            "key": "hostname",
            "path": "/commit",
            "body": "amount=9",
            "curl_exit": 60,
        },
        {"id": "nxdomain", "request": "nxdomain", "dns_rcode": 3},
        {
            "id": "false-ack",
            "request": "false-ack",
            "key": "fault",
            "path": "/ack-without-commit",
            "body": "amount=11",
            "http": 200,
            "oracle": "reject",
        },
    ],
    "bounds": {
        "process_seconds": 8,
        "service_seconds": 75,
        "raw_artifact_bytes": 2_097_152,
        "total_raw_bytes": 8_388_608,
    },
    "clock_policy": "preserve strace realtime and application monotonic separately; sampled interval map may be inconclusive",
    "independence": "pilot only; no fit/validation/heldout or timing qualification",
    "negative_controls": [
        "real TLS hostname rejection",
        "real DNS NXDOMAIN",
        "real duplicate-body conflict",
        "injected successful HTTP without ledger commit rejected by separate history oracle",
    ],
}


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _complete(receipt: dict, accepted: tuple[int, ...] = (0,)) -> bool:
    return (
        receipt.get("returncode") in accepted
        and receipt.get("output_truncated") is False
        and receipt.get("termination_reason") is None
        and receipt.get("executable_unchanged") is True
    )


def parse_dig(text: str) -> dict:
    statuses = re.findall(r"status: ([A-Z]+),", text)
    addresses = re.findall(r"^\S+\s+[0-9]+\s+IN\s+A\s+([0-9.]+)\s*$", text, re.MULTILINE)
    if len(statuses) != 1 or statuses[0] not in ("NOERROR", "NXDOMAIN"):
        raise ValueError("one complete native DNS status required")
    return {"rcode": 0 if statuses[0] == "NOERROR" else 3, "addresses": addresses}


def parse_curl(receipt: dict, headers: str, body: str) -> dict:
    """Classify observed curl result, never convert missing output into status0."""
    if not _complete(receipt, (0, 60)):
        raise ValueError("native curl execution incomplete or unexpected exit")
    try:
        measured = json.loads(receipt["stdout"])
    except (json.JSONDecodeError, KeyError) as error:
        raise ValueError("complete native curl JSON measurement required") from error
    required = ("http_code", "local_port", "remote_port", "ssl_verify_result", "exitcode")
    if (
        any(type(measured.get(k)) is not int for k in required)
        or measured["exitcode"] != receipt["returncode"]
    ):
        raise ValueError("native curl typed observables or exact exit status absent")
    parsed_headers = {}
    for line in headers.splitlines():
        if ":" in line:
            name, value = line.split(":", 1)
            name = name.lower().strip()
            if name in ("x-request-id", "x-server-event"):
                if name in parsed_headers:
                    raise ValueError("ambiguous correlation response header")
                parsed_headers[name] = value.strip()
    payload = None
    if measured["http_code"]:
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as error:
            raise ValueError("HTTP response body was not retained completely") from error
        if (
            not isinstance(payload, dict)
            or type(payload.get("status")) is not int
            or payload["status"] != measured["http_code"]
        ):
            raise ValueError("native HTTP body and response status disagree")
    return {
        **{k: measured[k] for k in required},
        "local_ip": measured.get("local_ip"),
        "remote_ip": measured.get("remote_ip"),
        "headers": parsed_headers,
        "body": payload,
    }


def history_oracle(trials: list[dict], ledger: list[dict], server_events: list[dict]) -> dict:
    """Check observed histories against durable application side effects.

    Expected statuses are from the committed protocol. The target's pass bits,
    counters and claimed ledger sequence are never an oracle by themselves.
    """
    errors, rejected = [], []
    specs = {case["id"]: case for case in PROTOCOL["cases"]}
    if len(trials) != len(specs) or len({t["case_id"] for t in trials}) != len(specs):
        errors.append("campaign history is incomplete or duplicated")
    by_key: dict[str, list[dict]] = {}
    for row in ledger:
        by_key.setdefault(row["idempotency_key"], []).append(row)
    if any(len(rows) != 1 for rows in by_key.values()):
        errors.append("idempotency key committed more than once")
    responses = {e["event_id"]: e for e in server_events if e["kind"] == "http.response-prepared"}
    correlations = []
    for trial in trials:
        spec = specs.get(trial["case_id"])
        if spec is None or trial.get("error"):
            errors.append(f"{trial['case_id']}: absent or incomplete native trial")
            continue
        dns = trial.get("dns", {})
        if dns.get("rcode") != spec.get("dns_rcode", 0):
            errors.append(f"{trial['case_id']}: native DNS outcome differs")
        if "dns_rcode" in spec:
            if trial.get("curl") is not None:
                errors.append("NXDOMAIN unexpectedly reached the HTTP client")
            continue
        curl = trial.get("curl", {})
        if "curl_exit" in spec:
            if curl.get("exitcode") != spec["curl_exit"] or curl.get("http_code") != 0:
                errors.append("invalid TLS hostname was not rejected before HTTP")
            if any(e.get("request_id") == trial["request_id"] for e in server_events):
                errors.append("TLS hostname rejection still reached application")
            continue
        if (
            curl.get("exitcode") != 0
            or curl.get("http_code") != spec["http"]
            or curl.get("ssl_verify_result") != 0
        ):
            errors.append(f"{trial['case_id']}: native TLS/HTTP result differs")
        header = curl.get("headers", {})
        response = responses.get(header.get("x-server-event"))
        correlated = (
            response is not None
            and response.get("request_id") == trial["request_id"] == header.get("x-request-id")
            and response.get("peer_port") == curl.get("local_port")
            and response.get("local_port") == curl.get("remote_port")
            and response.get("status") == curl.get("http_code")
        )
        if not correlated:
            errors.append(f"{trial['case_id']}: response/native TCP tuple correlation failed")
        else:
            correlations.append(
                {
                    "case_id": trial["case_id"],
                    "client_event": f"client:{trial['case_id']}",
                    "server_event": response["event_id"],
                    "basis": "observed response header, request ID, native curl/socket4tuple, and exact HTTP status",
                }
            )
        if curl.get("http_code") == 200:
            rows = by_key.get(trial["idempotency_key"], [])
            valid_commit = (
                len(rows) == 1
                and rows[0]["body_sha256"] == trial["body_sha256"]
                and rows[0]["ledger_sequence"] == curl.get("body", {}).get("ledger_sequence")
            )
            if spec.get("oracle") == "reject":
                if valid_commit:
                    errors.append("injected false-ACK negative control was not rejected")
                else:
                    rejected.append(trial["case_id"])
            elif not valid_commit:
                errors.append(
                    f"{trial['case_id']}: successful response has no matching unique durable commit"
                )
    if len(ledger) != 1 or {row["idempotency_key"] for row in ledger} != {"stable"}:
        errors.append("unexpected application side effect in independent ledger")
    return {
        "outcome": "passed" if not errors and rejected == ["false-ack"] else "failed",
        "violations": errors,
        "expected_faults_rejected": rejected,
        "correlations": correlations,
        "oracle": "exact native client history vs separately read fsynced ledger; selected idempotency contract only",
    }


def _trace_argv(strace: str, path: Path, argv: list[str]) -> list[str]:
    # Decode network addresses but keep every read/write buffer an address.
    # In particular TLS private-key reads can never enter the retained trace.
    return [
        strace,
        "-f",
        "-qq",
        "-ttt",
        "-T",
        "-yy",
        "-s",
        "32",
        "-e",
        "trace=%network,read,write,close,fsync,openat",
        "-e",
        "raw=read,write",
        "-o",
        str(path),
        *argv,
    ]


def _safe_artifacts(directory: Path) -> dict:
    retained, total = {}, 0
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.suffix not in (
            ".strace",
            ".jsonl",
            ".headers",
            ".body",
            ".dns",
            ".log",
        ):
            continue
        size = path.stat().st_size
        total += size
        if size > PROTOCOL["bounds"]["raw_artifact_bytes"] or total > PROTOCOL["bounds"]["total_raw_bytes"]:
            raise ValueError("raw native composition artifacts exceed committed evidence budget")
        data = path.read_bytes()
        if b"PRIVATE KEY-----" in data:
            raise ValueError("private credential bytes appeared in a selected export artifact")
        compressed = gzip.compress(data, mtime=0)
        retained[path.name] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "encoding": "gzip+base64",
            "compressed_sha256": hashlib.sha256(compressed).hexdigest(),
            "compressed_bytes": len(compressed),
            "payload": base64.b64encode(compressed).decode(),
        }
    return retained


def _app_events(rows: list[dict], boot_id: str, run_id: str) -> list[Event]:
    result, previous = [], {}
    integer_widths = {
        "pid": 32,
        "tid": 32,
        "status": 16,
        "rcode": 8,
        "peer_port": 16,
        "local_port": 16,
        "ledger_sequence": 64,
    }
    for row in rows:
        payload = {
            key: TypedValue("uint", value, integer_widths[key])
            if key in integer_widths
            else TypedValue("text", value)
            for key, value in row.items()
            if key not in ("event_id", "sequence", "kind", "monotonic_ns", "parent_event")
            and value is not None
            and isinstance(value, (str, int))
        }
        parents = tuple(dict.fromkeys(p for p in (row.get("parent_event"), previous.get(row["tid"])) if p))
        result.append(
            Event(
                row["event_id"],
                "native.request-target",
                "native.request-observer",
                row["kind"],
                row.get("request_id", run_id),
                row["sequence"],
                ClockStamp(
                    f"linux.monotonic:{boot_id}", Fraction(int(row["monotonic_ns"]), 10**9), kind="empirical"
                ),
                payload,
                parents,
                outcome="observed",
            )
        )
        previous[row["tid"]] = row["event_id"]
    return result


def link_instrumentation(
    rows: list[dict],
    app_events: list[Event],
    observations: list[SyscallObservation],
    native_events: list[Event],
    collector_fd: int,
    collector_path: str | None = None,
) -> tuple[list[Event], list[Event], list[dict], list[str]]:
    """Join instrumentation to its real write syscalls without clock inference.

    The fixture performs exactly one raw write per JSONL record under its sink
    lock. Same TID, owned descriptor, exact lengths and write ordinal must agree.
    This admits program-order edges around that write, never timestamp edges.
    """
    lower, upper = -1, len(observations)
    if collector_path is not None:
        opens = [
            i
            for i, o in enumerate(observations)
            if o.opened_path == collector_path and o.return_value == collector_fd
        ]
        closes = [
            i
            for i, o in enumerate(observations)
            if o.name == "close"
            and o.descriptor == collector_fd
            and o.descriptor_path == collector_path
            and o.return_value == 0
        ]
        if len(opens) != 1 or len(closes) != 1 or opens[0] >= closes[0]:
            return (
                app_events,
                native_events,
                [],
                ["native collector descriptor ownership lifetime was not observed exactly"],
            )
        lower, upper = opens[0], closes[0]
    candidates: dict[int, list[tuple[int, SyscallObservation]]] = {}
    for index, observation in enumerate(observations):
        if lower < index < upper and observation.name == "write" and observation.descriptor == collector_fd:
            candidates.setdefault(observation.pid, []).append((index, observation))
    grouped: dict[int, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["tid"], []).append(row)
    links, errors, app_by_id = [], [], {event.event_id: event for event in app_events}
    for tid in grouped.keys() | candidates.keys():
        records, writes = grouped.get(tid, []), candidates.get(tid, [])
        if len(records) != len(writes):
            errors.append(f"TID{tid}: collector record/write count differs ({len(records)}/{len(writes)})")
            continue
        for row, (index, observation) in zip(records, writes, strict=True):
            length = len((json.dumps(row, sort_keys=True) + "\n").encode())
            if observation.requested_count != length or observation.return_value != length:
                errors.append(f"{row['event_id']}: collector write byte counts do not match retained record")
                continue
            event, native = app_by_id[row["event_id"]], native_events[index]
            prior = native.causal_parents
            app_by_id[event.event_id] = replace(
                event, causal_parents=tuple(dict.fromkeys((*event.causal_parents, *prior)))
            )
            native_events[index] = replace(
                native, causal_parents=tuple(dict.fromkeys((*native.causal_parents, event.event_id)))
            )
            links.append(
                {
                    "application_event": event.event_id,
                    "native_write_event": native.event_id,
                    "tid": tid,
                    "descriptor": collector_fd,
                    "bytes": length,
                    "trace_source_lines": list(observation.source_lines),
                    "basis": "same native TID, owned collector fd, exact JSONL/requested/returned bytes, and per-thread write ordinal; instrumented program order",
                }
            )
    return [app_by_id[event.event_id] for event in app_events], native_events, links, errors


def compact_result(result: dict, retained: dict) -> dict:
    """Keep the complete event graph reconstructible within controller bounds."""
    full_batch = result["batch"]
    encoded = json.dumps(full_batch, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    compressed = gzip.compress(encoded, mtime=0)
    selected = [event for event in full_batch["events"] if event["kind"] in full_batch["expected_counts"]]
    identities = {event["event_id"] for event in selected}
    public_batch = {
        **full_batch,
        "batch_id": str(
            uuid.uuid5(uuid.NAMESPACE_URL, full_batch["batch_id"] + ":prespecified-app-observables")
        ),
        "events": [
            {
                **event,
                "causal_parents": [parent for parent in event["causal_parents"] if parent in identities],
            }
            for event in selected
        ],
        "metadata": {
            **full_batch["metadata"],
            "selection": "prespecified application observations; dynamic syscall stream is exploratory",
            "causal_scope": "induced application subgraph; full cross-layer syscall/application graph is in complete_batch_artifact",
            "complete_batch_sha256": hashlib.sha256(encoded).hexdigest(),
        },
    }
    return {
        **result,
        "batch": public_batch,
        "complete_result": retained,
        "complete_batch_artifact": {
            "encoding": "gzip+base64",
            "bytes": len(encoded),
            "sha256": hashlib.sha256(encoded).hexdigest(),
            "compressed_bytes": len(compressed),
            "compressed_sha256": hashlib.sha256(compressed).hexdigest(),
            "payload": base64.b64encode(compressed).decode(),
        },
    }


def run_request_composition(
    *, group: str = "pilot-request-01", run_id: str | None = None, output_dir: Path | None = None
) -> dict:
    from active_computeference.lab import is_guest

    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "native composition requires the marked dedicated Linux VM",
            "host_empirical_execution": False,
        }
    if group not in PROTOCOL["groups"]:
        raise ValueError(
            "only a committed pilot group is admitted; heldout groups require a separate prespecified plan"
        )
    run_id = str(uuid.UUID(run_id)) if run_id is not None else str(uuid.uuid4())
    tools = {name: shutil.which(name) for name in ("strace", "openssl", "dig", "curl")}
    if any(value is None for value in tools.values()):
        return {
            "status": "unavailable",
            "executed": False,
            "missing_tools": [k for k, v in tools.items() if v is None],
        }
    try:
        boot_id = read_boot_id()
    except BootIdentityUnavailable as error:
        return boot_identity_failure(error, group=group, run_id=run_id, host_empirical_execution=False)
    directory = Path(tempfile.mkdtemp(prefix="computeference-request-"))
    directory.chmod(0o700)
    started, samples, trials, process, failure = _utc(), [clock_sample()], [], None, None
    service_cleanup = {}
    target, commands = target_fingerprint(), []
    tool_hashes = {name: _hash_file(Path(path).resolve()) for name, path in tools.items()}
    source_hashes = {
        name: _hash_file(Path(__file__).with_name(name + ".py"))
        for name in ("request_composition", "request_fixture")
    }
    source_hashes["native_trials"] = _hash_file(Path(__file__).parents[1] / "stack/native_trials.py")
    target["request_tools"] = tool_hashes
    target["python_executable_sha256"] = _hash_file(Path(sys.executable).resolve())
    ready = None
    try:
        for name, version in (("strace", "-V"), ("openssl", "version"), ("dig", "-v"), ("curl", "--version")):
            commands.append(
                {
                    "purpose": name + " observed native identity",
                    "receipt": run_bounded([tools[name], version], timeout=3),
                }
            )
        certificate, key = directory / "certificate.pem", directory / "private-key.pem"
        created = run_bounded(
            [
                tools["openssl"],
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(key),
                "-out",
                str(certificate),
                "-days",
                "1",
                "-subj",
                "/CN=*.gnn.test",
                "-addext",
                "subjectAltName=DNS:*.gnn.test",
            ],
            timeout=10,
        )
        commands.append(
            {"purpose": "ephemeral public TLS certificate creation; private key excluded", "receipt": created}
        )
        if not _complete(created):
            raise ValueError("native ephemeral certificate generation failed")
        key.chmod(0o600)
        service_trace = directory / "service.strace"
        argv = _trace_argv(
            tools["strace"],
            service_trace,
            [
                sys.executable,
                "-m",
                "active_computeference.native.request_fixture",
                str(directory),
                str(certificate),
                str(key),
                run_id,
            ],
        )
        with (directory / "service.log").open("xb") as log:
            process = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True
            )
            deadline = time.monotonic() + 8
            while not (directory / "ready.json").exists():
                if process.poll() is not None or time.monotonic() > deadline:
                    raise ValueError("native request target did not reach its bounded ready checkpoint")
                time.sleep(0.02)
            ready = json.loads((directory / "ready.json").read_text())
            for spec in PROTOCOL["cases"]:
                case_id, request_id = spec["id"], f"{run_id}:{spec['request']}"
                hostname = (
                    ("missing-" if case_id == "nxdomain" else "")
                    + case_id
                    + (".bad.test" if case_id == "hostname-rejection" else ".gnn.test")
                )
                trial = {
                    "case_id": case_id,
                    "request_id": request_id,
                    "hostname": hostname,
                    "idempotency_key": spec.get("key"),
                    "body_sha256": hashlib.sha256(spec.get("body", "").encode()).hexdigest(),
                    "curl": None,
                }
                trials.append(trial)
                dns_receipt = run_bounded(
                    _trace_argv(
                        tools["strace"],
                        directory / f"{case_id}.dns.strace",
                        [
                            tools["dig"],
                            "@127.0.0.1",
                            "-p",
                            str(ready["dns_port"]),
                            hostname,
                            "A",
                            "+tries=1",
                            "+time=2",
                            "+noall",
                            "+comments",
                            "+answer",
                            "+noedns",
                        ],
                    ),
                    timeout=5,
                )
                trial["dns_execution"] = dns_receipt
                (directory / f"{case_id}.dns").write_text(dns_receipt["stdout"])
                if not _complete(dns_receipt):
                    trial["error"] = "native DNS process incomplete"
                    continue
                trial["dns"] = parse_dig(dns_receipt["stdout"])
                if trial["dns"]["rcode"] != 0:
                    continue
                if trial["dns"]["addresses"] != ["127.0.0.1"]:
                    trial["error"] = "native selected DNS answer is not exactly loopback"
                    continue
                header_path, body_path = directory / f"{case_id}.headers", directory / f"{case_id}.body"
                before = str(time.monotonic_ns())
                curl_argv = [
                    tools["curl"],
                    "--silent",
                    "--show-error",
                    "--noproxy",
                    "*",
                    "--ipv4",
                    "--tlsv1.3",
                    "--tls-max",
                    "1.3",
                    "--http1.1",
                    "--connect-timeout",
                    "2",
                    "--max-time",
                    "4",
                    "--cacert",
                    str(certificate),
                    "--resolve",
                    f"{hostname}:{ready['http_port']}:{trial['dns']['addresses'][0]}",
                    "--header",
                    f"X-Request-ID: {request_id}",
                    "--header",
                    f"Idempotency-Key: {spec['key']}",
                    "--data-binary",
                    spec["body"],
                    "--dump-header",
                    str(header_path),
                    "--output",
                    str(body_path),
                    "--write-out",
                    "%{json}",
                    f"https://{hostname}:{ready['http_port']}{spec['path']}",
                ]
                receipt = run_bounded(
                    _trace_argv(tools["strace"], directory / f"{case_id}.curl.strace", curl_argv), timeout=8
                )
                trial.update(
                    {
                        "curl_execution": receipt,
                        "monotonic_before_ns": before,
                        "monotonic_after_ns": str(time.monotonic_ns()),
                    }
                )
                try:
                    trial["curl"] = parse_curl(
                        receipt,
                        header_path.read_text() if header_path.exists() else "",
                        body_path.read_text() if body_path.exists() else "",
                    )
                except ValueError as error:
                    trial["error"] = str(error)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        failure = f"{type(error).__name__}: {error}"
    finally:
        if process is not None:
            # Let the measured target flush its safe metadata and exit first.
            # The exact PID must still belong to our newly created group.
            if ready is not None:
                try:
                    if os.getpgid(ready["pid"]) == process.pid:
                        os.kill(ready["pid"], signal.SIGTERM)
                        process.wait(timeout=2)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)
            # A tracer can exit before its tracee. Signal the original owned
            # group once more; never broaden cleanup to names or other jobs.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            service_cleanup = {
                "process_group": process.pid,
                "returncode": process.returncode,
                "owned_group_termination_attempted": True,
            }
    samples.append(clock_sample())
    if any(_hash_file(Path(path).resolve()) != tool_hashes[name] for name, path in tools.items()):
        failure = "selected native executable changed during campaign"
    events, missingness = [], []
    server_rows = (
        [json.loads(line) for line in (directory / "server.jsonl").read_text().splitlines()]
        if (directory / "server.jsonl").exists()
        else []
    )
    ledger = (
        [json.loads(line) for line in (directory / "ledger.jsonl").read_text().splitlines()]
        if (directory / "ledger.jsonl").exists()
        else []
    )
    app_events = _app_events(server_rows, boot_id, run_id)
    instrumentation_links, instrumentation_errors = [], []
    for path in sorted(directory.glob("*.strace")):
        observations, missing = parse_strace(path.read_text())
        extracted = syscall_events(
            observations,
            transaction_id=run_id + ":" + path.stem,
            component="native." + path.stem,
            boot_id=boot_id,
            id_prefix="strace:" + path.stem,
        )
        if path.name == "service.strace" and ready is not None:
            app_events, extracted, instrumentation_links, instrumentation_errors = link_instrumentation(
                server_rows,
                app_events,
                observations,
                extracted,
                ready["collector_fd"],
                str(directory / "server.jsonl"),
            )
        events.extend(extracted)
        missingness.extend({"artifact": path.name, **row} for row in missing)
    events.extend(app_events)
    if instrumentation_errors:
        failure = "native instrumentation/syscall correspondence incomplete"
    oracle = history_oracle(trials, ledger, server_rows)
    correlated = {row["case_id"]: row["server_event"] for row in oracle["correlations"]}
    for index, trial in enumerate(trials):
        if trial.get("curl") is not None:
            measured = trial["curl"]
            payload = {
                "status": TypedValue("uint", measured["http_code"], 16),
                "exitcode": TypedValue("sint", measured["exitcode"], 32),
                "ssl_verify_result": TypedValue("sint", measured["ssl_verify_result"], 64),
                "local_port": TypedValue("uint", measured["local_port"], 16),
                "remote_port": TypedValue("uint", measured["remote_port"], 16),
                "case_id": TypedValue("text", trial["case_id"]),
            }
            events.append(
                Event(
                    f"client:{trial['case_id']}",
                    "native.curl",
                    "native.request-observer",
                    "http.client-result",
                    trial["request_id"],
                    index,
                    ClockStamp(
                        f"linux.monotonic:{boot_id}",
                        Fraction(int(trial["monotonic_after_ns"]), 10**9),
                        kind="empirical",
                    ),
                    payload,
                    (correlated[trial["case_id"]],) if trial["case_id"] in correlated else (),
                    outcome="observed",
                )
            )
    try:
        artifacts = _safe_artifacts(directory)
    except ValueError as error:
        failure = str(error)
        artifacts = {}
    if not artifacts:
        data = (failure or "No complete selected native raw artifact was produced").encode()
        artifacts["collection-error.log"] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "encoding": "base64",
            "payload": base64.b64encode(data).decode(),
        }
    counts = {
        "dns.answer": 7,
        "http.request": 5,
        "http.response-prepared": 5,
        "application.commit": 1,
        "http.client-result": 6,
    }
    observed_counts = Counter(event.kind for event in events)
    count_mismatch = any(observed_counts[kind] != expected for kind, expected in counts.items())
    for kind, expected in counts.items():
        for missing_index in range(max(0, expected - observed_counts[kind])):
            events.append(
                Event(
                    f"missing:{kind}:{missing_index}",
                    "native.request-collector",
                    "native.request-observer",
                    kind,
                    run_id,
                    len(events),
                    ClockStamp(
                        f"linux.monotonic:{boot_id}", Fraction(time.monotonic_ns(), 10**9), kind="empirical"
                    ),
                    {
                        "missing_reason": TypedValue(
                            "text",
                            "prespecified selected event has no retained observation; collection timestamp is not the event time",
                        )
                    },
                    outcome="missing",
                )
            )
    batch = {
        "schema_version": "active-computeference.native-trials.v1",
        "batch_id": str(uuid.uuid4()),
        "run_id": run_id,
        "target_id": digest(target),
        "target_kind": "virtual",
        "boot_id": boot_id,
        "workload_id": PROTOCOL["id"],
        "workload_configuration_sha256": digest({"protocol": PROTOCOL, "target": target}),
        "group": group,
        "protocol_sha256": digest(PROTOCOL),
        "started_at": started,
        "completed_at": _utc(),
        "collector_id": "native.request-composition",
        "collector_source_sha256": digest(source_hashes),
        "raw_artifacts": {name: row["sha256"] for name, row in artifacts.items()},
        "expected_counts": counts,
        "trace_complete": failure is None
        and not count_mismatch
        and not any(m.get("affects_completeness", True) for m in missingness),
        "events": [event.to_dict() for event in causal_order(events)],
        "metadata": {
            "sampling": "prespecified application event counts; dynamic syscall stream retained as exploratory superset, not prespecified rate trials; no inferred zero outcomes",
            "missingness": missingness,
            "observed_counts_before_missing_placeholders": dict(observed_counts),
            "expected_application_trials": len(PROTOCOL["cases"]),
            "native_trial_count": len(trials),
            "clock_map": measured_clock_map(samples, boot_id),
            "correlations": oracle["correlations"],
            "instrumentation_syscall_links": instrumentation_links,
            "instrumentation_errors": instrumentation_errors,
            "collector_files": source_hashes,
            "scope": "pilot application-selected DNS/TLS1.3/HTTP1.1/TCP loopback composition; no physical link, packet segmentation/loss, system NSS/cache, production workload or timing calibration",
        },
    }
    result = {
        "schema_version": "1.0.0",
        "status": "completed",
        "executed": True,
        "outcome": "passed"
        if failure is None and oracle["outcome"] == "passed" and batch["trace_complete"]
        else "failed",
        "campaign": PROTOCOL["id"],
        "execution_kind": "native-composition",
        "run_id": run_id,
        "protocol": PROTOCOL,
        "protocol_sha256": digest(PROTOCOL),
        "target": target,
        "batch": batch,
        "trials": trials,
        "ledger": ledger,
        "history_oracle": oracle,
        "raw_artifacts": artifacts,
        "setup": commands,
        "service_cleanup": service_cleanup,
        "failure": failure,
        "scientifically_qualified": False,
        "whole_layer_qualification": False,
        "limitations": [
            "Native integrated pilot trial; controlled DNS cache/time perturbations and full PKI authentication/replay/expiry cases remain unrun",
            "Strace observes syscalls and may perturb timings; no packet capture or performance qualification",
            "False-ACK control is a real executed faulty target; its detected discrepancy is not automatically adopted as a regression",
            "Successful fsync ledger observations do not establish storage power-cut durability",
        ],
    }
    if result["outcome"] != "passed":
        failure_root = state_root() / "native-failures"
        failure_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        retained = failure_root / f"request-{run_id}"
        shutil.move(str(directory), retained)
        result["private_failure_directory"] = str(retained)
        result["private_failure_contains_generated_credentials"] = True
    else:
        shutil.rmtree(directory)
    # Persist before returning: even a lost transport/controller response cannot
    # erase a completed local receipt. Public transport uses compressed raw
    # evidence and a prespecified application subgraph, never a higher cap.
    output_dir = Path(output_dir) if output_dir is not None else state_root() / "native-compositions"
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    encoded = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    checksum = hashlib.sha256(encoded).hexdigest()
    target_path = output_dir / f"request-{checksum}.json"
    with target_path.open("xb") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    return compact_result(result, {"path": str(target_path), "sha256": checksum, "bytes": len(encoded)})
