"""Unprivileged collector for the fixed root-owned request network experiment."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from active_computeference.paths import state_root
from active_computeference.store import Store, digest

from ..request_composition import (
    _app_events,
    history_oracle,
    link_instrumentation,
    parse_curl,
    parse_dig,
)
from .assessment import capture_accounting, decoded_artifacts, wire_correspondence
from .pcap import ethernet_observations
from .protocol import (
    GROUPS,
    OBLIGATIONS,
    composition_dependencies,
    composition_protocol,
    implementation_identity,
)
from .trace import composition_controls


def source_identity_errors(raw: dict, expected: dict, action_before: str, action_after: str) -> list[str]:
    return (
        []
        if action_before == action_after == expected["lab/request-network-action.py"]
        and raw.get("helper_sha256") == expected["lab/request-network-experiment.py"]
        and raw.get("fixture_sha256") == expected["src/active_computeference/native/request_fixture.py"]
        else ["fixed deployed request source identities differ from admitted implementation"]
    )


def negative_controls(assessment: dict, raw: dict, identity: dict, action_before: str) -> list[dict]:
    """Prespecified retained-observation mutations; original bytes stay intact."""
    from copy import deepcopy

    controls = []
    for fault in (
        "mac-identity",
        "dns-transaction",
        "tcp-tuple",
        "ordering",
        "clock-units",
        "trace-completeness",
        "field-type",
    ):
        capture = deepcopy(assessment["capture"])
        if fault == "mac-identity":
            next(p for p in capture["packets"] if p.get("source_ip") == "192.0.2.1")["source_mac"] = (
                "02:ff:00:00:00:01"
            )
        elif fault == "dns-transaction":
            next(p for p in capture["packets"] if p.get("dns", {}).get("response"))["dns"][
                "transaction_id"
            ] ^= 1
        elif fault in {"tcp-tuple", "ordering"}:
            for packet in capture["packets"]:
                if (
                    packet.get("ip_protocol") == 6
                    and packet.get("source_ip") == "192.0.2.1"
                    and packet["tcp_flags"] & 0x12 == 2
                ):
                    packet["source_port"] ^= 1 if fault == "tcp-tuple" else 0
                    if fault == "ordering":
                        packet["packet_index"] += 1000000
        elif fault == "clock-units":
            capture["timestamp_resolution_ns"] = "seconds"
        elif fault == "trace-completeness":
            capture["trace_complete"] = False
        else:
            next(p for p in capture["packets"] if p.get("source_port") is not None)["source_port"] = (
                "invalid-uint16"
            )
        checked = wire_correspondence(
            assessment["trials"], assessment["server_rows"], capture, raw["observations"]["ready"]
        )
        controls.append(
            {
                "kind": fault,
                "detected": checked["outcome"] == "failed",
                "reference_failures": checked["reference_failures"],
                "original_preserved": True,
            }
        )
    changed = {**raw, "helper_sha256": "0" * 64}
    controls.append(
        {
            "kind": "dependency-identities",
            "detected": bool(source_identity_errors(changed, identity, action_before, action_before)),
            "original_preserved": True,
        }
    )
    rejected = history_oracle(assessment["trials"], [], assessment["server_rows"])
    controls.append(
        {
            "kind": "ack-without-durable-history",
            "detected": rejected["outcome"] == "failed",
            "original_preserved": True,
        }
    )
    return controls


def assess_request_network(raw: dict) -> dict:
    from active_computeference.stack.native_trials import parse_strace

    files = decoded_artifacts(raw.get("raw_artifacts", {}))
    rows = [json.loads(line) for line in files.get("server.jsonl", b"").decode().splitlines()]
    ledger = [json.loads(line) for line in files.get("ledger.jsonl", b"").decode().splitlines()]
    ready = raw.get("observations", {}).get("ready", {})
    trials = []
    for original in raw.get("trials", []):
        trial = dict(original)
        try:
            trial["dns"] = parse_dig(trial["dns_execution"]["stdout"])
            if trial.get("curl_execution") is not None:
                trial["curl"] = parse_curl(
                    trial["curl_execution"], trial.get("headers_raw", ""), trial.get("body_raw", "")
                )
        except (KeyError, ValueError, TypeError) as exc:
            trial["error"] = str(exc)
        trials.append(trial)
    history = history_oracle(trials, ledger, rows)
    capture = ethernet_observations(files.get("ethernet.pcap", b""))
    wire = wire_correspondence(trials, rows, capture, ready)
    syscall_records, missing = {}, []
    for name, payload in files.items():
        if name.endswith(".strace"):
            syscall_records[name], omitted = parse_strace(payload.decode())
            missing.extend({"artifact": name, **row} for row in omitted)
    boot, run_id = raw.get("boot_id", "missing"), raw.get("experiment_id", "missing")
    from active_computeference.stack.native_trials import syscall_events

    app = _app_events(rows, boot, run_id)
    service = syscall_records.get("service.strace", [])
    native = syscall_events(
        service,
        transaction_id=run_id,
        component="native.request-veth-service",
        boot_id=boot,
        id_prefix="request-veth-strace",
    )
    app, native, links, errors = link_instrumentation(
        rows,
        app,
        service,
        native,
        ready.get("collector_fd", -1),
        raw.get("application_directory", "") + "/server.jsonl",
    )
    ledger_path = raw.get("application_directory", "") + "/ledger.jsonl"
    ledger_syncs = [
        record
        for record in service
        if record.name == "fsync" and record.return_value == 0 and record.descriptor_path == ledger_path
    ]
    if len(ledger_syncs) != 1:
        errors.append("exact successful native ledger fsync correspondence absent")
    for trial in trials:
        name = trial["case_id"] + ".curl.strace"
        if trial.get("curl") is not None and not any(
            record.name == "connect"
            and record.endpoint_address == "192.0.2.2"
            and record.endpoint_port == ready.get("http_port")
            for record in syscall_records.get(name, [])
        ):
            errors.append(trial["case_id"] + ": actual kernel connect endpoint missing")
    counts = capture_accounting(files.get("capture.log", b"").decode(), len(capture["packets"]))
    if counts["outcome"] != "passed":
        errors.append("actual Ethernet capture received/captured/decoded/lost accounting differs")
    if raw.get("application_uid") != 501 or "Uid:\t501\t501\t501\t501" not in raw.get("observations", {}).get(
        "server_process_status", ""
    ):
        errors.append("server native UID501 observation absent")
    baseline = (
        raw.get("status") == "completed"
        and raw.get("cleanup_complete") is True
        and history["outcome"] == wire["outcome"] == "passed"
        and bool(links)
        and not errors
    )
    return {
        "outcome": "passed" if baseline else "failed",
        "history_oracle": history,
        "wire_oracle": wire,
        "instrumentation_links": links,
        "instrumentation_errors": errors,
        "syscall_missingness": missing,
        "trials": trials,
        "server_rows": rows,
        "ledger": ledger,
        "capture": capture,
        "capture_accounting": counts,
        "application_events": [event.to_dict() for event in app],
        "service_syscall_events": [event.to_dict() for event in native],
        "selected_obligations": {
            name: {"outcome": "passed" if baseline else "failed", "native_fields": fields}
            for name, fields in OBLIGATIONS.items()
        },
        "qualification": "native cross-layer witnesses only; final source/protocol/cohort gates remain separate",
    }


def run_request_composition(
    *,
    group: str = "dev-fit-01",
    output_dir: Path | None = None,
    trial_plan: dict | None = None,
    cohort_intent_id: str | None = None,
) -> dict:
    from active_computeference.lab import is_guest
    from active_computeference.provenance import source_identity
    from active_computeference.stack.harness import run_bounded, target_fingerprint
    from active_computeference.stack.native_trials import clock_sample, measured_clock_map

    from ..composition_admission import admit_original_intent

    if group not in GROUPS:
        raise ValueError("fixed request-network group required")
    if trial_plan is not None:
        raise ValueError("profile inference TrialPlan cannot admit a native request composition")
    if group.startswith("qual-") and cohort_intent_id is None:
        raise ValueError("reserved final request composition groups require original cohort admission")
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "actual request Ethernet composition requires the dedicated Linux VM",
        }
    before, identity = source_identity(), implementation_identity()
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    dependencies = composition_dependencies()
    protocol = composition_protocol(group, dependencies)
    store = Store(state_root())
    admission = (
        admit_original_intent(
            store,
            cohort_intent_id,
            campaign="request",
            group=group,
            protocol=protocol,
            source_sha256=before["sha256"],
            boot_id=boot,
        )
        if cohort_intent_id is not None
        else None
    )
    started = datetime.now(timezone.utc).isoformat()
    action = Path("/usr/local/sbin/computeference-request-network-action")
    if not action.is_file() or action.is_symlink():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "reviewed fixed request network helper is not provisioned",
        }
    action_before = hashlib.sha256(action.read_bytes()).hexdigest()
    samples = [clock_sample()]
    receipt = run_bounded(
        ["/usr/bin/sudo", "-n", str(action), group], timeout=120, output_limit=4 * 1024 * 1024
    )
    samples.append(clock_sample())
    try:
        raw = json.loads(receipt["stdout"])
    except (KeyError, ValueError):
        raw = {
            "status": "failed",
            "reason": "fixed request helper returned incomplete JSON",
            "raw_artifacts": {},
            "trials": [],
        }
    after = source_identity()
    after_dependencies = composition_dependencies()
    raw.update(
        execution_source_before=before,
        execution_source_after=after,
        execution_source_stable=before == after,
        dependency_identities=dependencies,
        dependency_identities_after=after_dependencies,
        dependencies_stable=dependencies == after_dependencies,
    )
    closure = {"action": receipt, "raw_collection": raw}
    errors = source_identity_errors(
        raw, identity, action_before, hashlib.sha256(action.read_bytes()).hexdigest()
    )
    if receipt.get("outcome") != "passed" or receipt.get("output_truncated") is not False:
        errors.append("fixed request action native receipt incomplete")
    if raw.get("boot_id") != boot:
        errors.append("fixed request action target boot differs from pre-execution admission")
    if before != after or dependencies != after_dependencies:
        errors.append("source or native dependency identities changed during execution")
    try:
        assessment = assess_request_network(raw)
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        assessment = {
            "outcome": "failed",
            "reason": str(exc),
            "selected_obligations": {name: {"outcome": "failed", "reason": str(exc)} for name in OBLIGATIONS},
        }
    controls = (
        negative_controls(assessment, raw, identity, action_before)
        if assessment["outcome"] == "passed" and not errors
        else []
    )
    trace_controls = composition_controls(raw, assessment, dependencies)
    raw_artifact = store.publish(raw)
    references = [
        {"sha256": store.publish(document), "role": role}
        for document, role in (
            (closure, "native-request-veth-raw-closure"),
            (raw, "native-request-veth-raw-collection"),
            (assessment, "native-request-veth-independent-assessment"),
            (protocol, "native-request-veth-protocol"),
            (trace_controls, "native-request-veth-retained-trace-controls"),
        )
    ]
    directory = (Path(output_dir) if output_dir else state_root() / "native-request-network") / str(
        uuid.uuid4()
    )
    directory.mkdir(parents=True, exist_ok=False)
    result = {
        "schema_version": "1.0.0",
        "status": "completed",
        "executed": True,
        "execution_kind": "native-composition",
        "campaign": "request",
        "group": group,
        "started_at": started,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "outcome": "passed"
        if not errors
        and assessment["outcome"] == trace_controls["outcome"] == "passed"
        and len(controls) == 9
        and all(row["detected"] for row in controls)
        else "failed",
        "source_before": before,
        "source_after": after,
        "source_stable": before == after,
        "target": target_fingerprint(),
        "boot_id": boot,
        "protocol": protocol,
        "protocol_sha256": digest(protocol),
        "raw_collection_artifact": raw_artifact,
        "dependency_identities": dependencies,
        "dependency_identities_after": after_dependencies,
        "cohort_admission": admission,
        "assessment": assessment,
        "identity_errors": errors,
        "negative_controls": controls,
        "trace_controls": trace_controls,
        "clock_map": measured_clock_map(samples, boot),
        "evidence_references": {"schema_version": "1.0.0", "artifacts": references, "files": []},
        "retained_directory": str(directory),
        "qualification": "native composition under original retained cohort intent; strict evidence qualification remains separate"
        if admission
        else "development native request-veth composition; final heldout and scientific qualification are not automatic",
    }
    (directory / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result
