"""Native storage composition facade and explicit retained-trace controls."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import uuid
from collections import Counter
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import project_root, state_root
from active_computeference.provenance import source_identity
from active_computeference.stack.events import ClockStamp, Event, TypedValue
from active_computeference.stack.harness import run_bounded
from active_computeference.stack.native_trials import causal_order
from active_computeference.store import Store, digest

from ..composition_admission import (
    BootIdentityUnavailable,
    admit_original_intent,
    boot_identity_failure,
    read_boot_id,
)
from .collector import collect
from .storage import CONFIGURATIONS

CAPABILITIES = [
    "storage:runtime",
    "storage:syscall",
    "storage:ext4",
    "storage:block-device",
    "storage:crash",
    "storage:recovered-state",
]


def protocol(group: str) -> dict:
    root = project_root()
    pin = json.loads((root / "lab/native-assets/linux-storage/manifest.json").read_text())
    qemu = shutil.which("qemu-system-aarch64")
    return {
        "id": "native-storage-matrix-composition-v4",
        "group": group,
        "configuration": CONFIGURATIONS[group],
        "selected_capabilities": CAPABILITIES,
        "transferred_state": "exact application payload bytes and UUID namespace entry; write/fsync/rename/directory-fsync returns; acknowledged operation identity; retained raw block image and separately recovered bytes",
        "observation_points": [
            "actual CPython runtime process and raw strace returns",
            "exact UART ACK identity",
            "owned QEMU SIGKILL receipt and retained raw image",
            "independent e2fsck/debugfs journal replay",
            "fresh Linux recovery boot and exact application read",
        ],
        "allowed_interleavings": "per-thread persistence order observed; kernel/background/device scheduling unresolved; complete durable chain must recover exact bytes, incomplete chains may recover exact bytes or absence",
        "faults": "fresh isolated QEMU SIGKILL after the actual exact ACK; negative ACK before0/1/3 selected persistence calls depending on group; outer VM never reset by campaign",
        "dependency_identities": {
            "qemu_binary_sha256": hashlib.sha256(Path(qemu).read_bytes()).hexdigest() if qemu else None,
            "kernel_archive_sha256": pin["kernel"]["sha256"],
            "kernel_release": pin["kernel"]["release"],
            "builder_sha256": hashlib.sha256(
                (root / "src/active_computeference/native/kernel_fixture.py").read_bytes()
            ).hexdigest(),
            "workload_template_sha256": hashlib.sha256(
                (root / "lab/native-assets/linux-storage/workload.py").read_bytes()
            ).hexdigest(),
        },
        "assumptions": [
            "ext4 data=ordered mount and Virtio raw/writeback device are source-bound inner Linux configuration identities; internal kernel transitions are not fabricated as observed trace events",
            "single-thread program order and exact UART checkpoint receipt establish selected causal edges; unrelated clock domains do not establish ordering",
            "Virtual device/process crash is not physical power-loss durability; runtime/OS/backing cache scope remains explicit",
        ],
        "acceptance": "all prespecified fresh durable and negative crash/recovery cases have complete native/custody observations; exact retained-image and independent Linux recovery agree; every intentional false durable ACK is rejected; all six retained trace corruption controls are detected",
    }


def events_from_collection(raw: dict, outer_boot_id: str) -> list[dict]:
    events = []
    for case in raw.get("cases", []):
        write = case.get("write", {})
        checkpoint = write.get("checkpoint")
        recovered = case.get("recovery", {}).get("recovery")
        if checkpoint is None or recovered is None:
            continue
        request = case["request_id"]
        prefix = case["case_id"]
        previous = None
        for index, call in enumerate(case.get("native_witness", {}).get("selected_calls", [])):
            name = prefix + ":persistence:" + str(index)
            value = int(call["return_value"]) if call.get("return_value") is not None else None
            payload = {
                "role": TypedValue("text", call["role"], units="persistence operation"),
                "pid": TypedValue("uint", call["pid"], 32, "Linux PID"),
            }
            if value is not None:
                payload["return_value"] = TypedValue(
                    "sint", value, 64, "bytes" if call["role"] == "write" else "Linux syscall return code"
                )
            events.append(
                Event(
                    name,
                    "inner.cpython",
                    "inner.linux",
                    "storage.persistence.return",
                    request,
                    len(events),
                    ClockStamp(
                        "inner-linux.realtime:" + checkpoint["inner_boot_id"],
                        call["exit_seconds"],
                        call["clock_uncertainty_seconds"],
                        "empirical",
                    ),
                    payload,
                    (previous,) if previous else (),
                    outcome="observed" if value is not None else "missing",
                )
            )
            previous = name
        ack = prefix + ":ack"
        events.append(
            Event(
                ack,
                "inner.cpython",
                "outer.uart-observer",
                "storage.acknowledged",
                request,
                len(events),
                ClockStamp(
                    "inner-linux.monotonic:" + checkpoint["inner_boot_id"],
                    Fraction(int(checkpoint["monotonic_ns"]), 10**9),
                    kind="empirical",
                ),
                {
                    "expected_bytes": TypedValue("uint", checkpoint["expected_bytes"], 64, "bytes"),
                    "phase": TypedValue("text", case["phase"], units="declared persistence cut"),
                },
                (previous,) if previous else (),
                outcome="observed",
            )
        )
        crash = prefix + ":crash"
        stamp = write.get("outer_clock", {}).get("sigkill_sent_ns")
        if stamp is None:
            continue
        events.append(
            Event(
                crash,
                "outer.uart-observer",
                "outer.qemu-controller",
                "storage.crash",
                request,
                len(events),
                ClockStamp(
                    "outer-linux.monotonic:" + outer_boot_id, Fraction(int(stamp), 10**9), kind="empirical"
                ),
                {
                    "qemu_returncode": TypedValue(
                        "sint", write["process_returncode"], 32, "Linux process return code"
                    ),
                    "image_sha256": TypedValue("text", write["image_sha256"], units="SHA-256"),
                },
                (ack,),
                outcome="observed",
            )
        )
        events.append(
            Event(
                prefix + ":recovery",
                "inner.recovery-cpython",
                "outer.uart-observer",
                "storage.recovery",
                request,
                len(events),
                ClockStamp(
                    "inner-linux.monotonic:" + recovered["inner_boot_id"],
                    Fraction(int(recovered["monotonic_ns"]), 10**9),
                    kind="empirical",
                ),
                {
                    "exists": TypedValue("bool", recovered["exists"], units="dimensionless"),
                    "observed_bytes": TypedValue("uint", recovered["observed_bytes"], 64, "bytes"),
                    "observed_sha256": TypedValue(
                        "text", recovered["observed_sha256"] or "absent", units="SHA-256 or absent"
                    ),
                },
                (crash,),
                outcome="observed",
            )
        )
    return [event.to_dict() for event in causal_order(events)]


def assess_retained(raw: dict, events: list[dict], plan: dict) -> dict:
    """Independent exact trace/type/custody predicates; never a rate estimator."""
    errors = []
    try:
        admitted = [Event.from_dict(value) for value in events]
        causal_order(admitted)
    except (ValueError, TypeError, KeyError) as error:
        return {"outcome": "failed", "violations": ["typed/causal event admission: " + str(error)]}
    by_id = {event.event_id: event for event in admitted}
    expected = plan["configuration"]["fresh_crash_pairs"] * 2
    if len(raw.get("cases", [])) != expected:
        errors.append("prespecified fresh crash count incomplete")
    for event in admitted:
        if event.clock.kind != "empirical" or event.outcome != "observed":
            errors.append("native clock/outcome incomplete")
        for name in ("expected_bytes", "observed_bytes"):
            if name in event.payload:
                value = event.payload[name]
                if (value.kind, value.width_bits, value.units) != ("uint", 64, "bytes"):
                    errors.append("byte type/width/units corrupted")
        if event.kind == "storage.crash" and not event.clock.domain.startswith("outer-linux.monotonic:"):
            errors.append("crash clock domain corrupted")
        if event.kind in {"storage.acknowledged", "storage.recovery"} and not event.clock.domain.startswith(
            "inner-linux.monotonic:"
        ):
            errors.append("inner native clock domain corrupted")
    for case in raw.get("cases", []):
        prefix = case["case_id"]
        write = case.get("write", {})
        recovery = case.get("recovery", {})
        if write.get("qemu_binary_sha256") != plan["dependency_identities"]["qemu_binary_sha256"]:
            errors.append("native QEMU dependency identity corrupted")
        if (
            write.get("actual_sigkill") is not True
            or write.get("process_returncode") != -9
            or write.get("input_image_unchanged") is not True
            or case.get("original_crash_unchanged") is not True
        ):
            errors.append("crash/custody witness incomplete")
        if any(record.get("output_truncated") is not False for record in (write, recovery)):
            errors.append("native UART completeness unavailable")
        if case.get("reference", {}).get("outcome") != "passed":
            errors.append("independent recovered-content oracle rejected case")
        for suffix, parent in ((":ack", None), (":crash", ":ack"), (":recovery", ":crash")):
            event = by_id.get(prefix + suffix)
            if event is None:
                errors.append("mandatory native event absent")
            elif parent is not None and event.causal_parents != (prefix + parent,):
                errors.append("native causal edge corrupted")
        count = 4 if case["phase"] == "write_durable" else plan["configuration"]["negative_completed_calls"]
        persistence = [
            event
            for event in admitted
            if event.transaction_id == case["request_id"] and event.kind == "storage.persistence.return"
        ]
        if len(persistence) != count:
            errors.append("native persistence trace incomplete")
        if case.get("reference", {}).get("ack_contract_accepted") != (case["phase"] == "write_durable"):
            errors.append("intentional false durable ACK was not rejected")
    return {
        "outcome": "passed" if not errors else "failed",
        "violations": sorted(set(errors)),
        "observed_counts": dict(Counter(event.kind for event in admitted)),
        "native_selected_capabilities": CAPABILITIES,
    }


def negative_controls(raw: dict, events: list[dict], plan: dict) -> list[dict]:
    controls = []
    for kind in ("types", "units", "ordering", "clocks", "trace_completeness", "dependency_identities"):
        changed, changed_plan = copy.deepcopy(events), copy.deepcopy(plan)
        if kind in {"types", "units"}:
            event = next(row for row in changed if row["kind"] == "storage.acknowledged")
            if kind == "types":
                event["payload"]["expected_bytes"]["kind"] = "text"
            else:
                event["payload"]["expected_bytes"]["units"] = "ns"
        elif kind in {"ordering", "clocks"}:
            event = next(row for row in changed if row["kind"] == "storage.crash")
            if kind == "ordering":
                event["causal_parents"] = []
            else:
                event["clock"]["domain"] = "unadmitted-clock"
        elif kind == "trace_completeness":
            changed.pop()
        else:
            changed_plan["dependency_identities"]["qemu_binary_sha256"] = "0" * 64
        result = assess_retained(raw, changed, changed_plan)
        controls.append(
            {
                "kind": kind,
                "detected": result["outcome"] == "failed",
                "assessment": result,
                "mutated_events": changed,
                "mutated_protocol": changed_plan,
                "mutated_events_sha256": digest(changed),
                "mutated_protocol_sha256": digest(changed_plan),
                "adoption": "intentional retained-trace fault control; no automatic empirical-regression adoption",
            }
        )
    return controls


def run_composition(
    *,
    group: str = "fit",
    output_dir: Path | None = None,
    trial_plan: dict | None = None,
    cohort_intent_id: str | None = None,
) -> dict:
    if group not in CONFIGURATIONS:
        raise ValueError("fixed storage composition group required")
    if group == "heldout" and cohort_intent_id is None:
        raise ValueError("reserved final storage composition heldout requires original cohort admission")
    if not is_guest():
        return {
            "status": "unavailable",
            "reason": "native storage composition requires dedicated VM",
            "executed": False,
        }
    before = source_identity()
    plan = protocol(group)
    try:
        boot = read_boot_id()
    except BootIdentityUnavailable as error:
        return boot_identity_failure(error, campaign=plan["id"], group=group)
    admission = (
        admit_original_intent(
            Store(state_root()),
            cohort_intent_id,
            campaign="storage",
            group=group,
            protocol=plan,
            source_sha256=before["sha256"],
            boot_id=boot,
        )
        if cohort_intent_id is not None
        else None
    )
    started = datetime.now(timezone.utc).isoformat()
    directory = (
        Path(output_dir) if output_dir is not None else state_root() / "native-storage-matrix"
    ) / str(uuid.uuid4())
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    (directory / "original-protocol.json").write_text(json.dumps(plan, indent=2) + "\n")
    raw = collect("H12", directory / "collection", run_bounded, group, trial_plan=trial_plan)
    events = events_from_collection(raw, boot)
    assessment = assess_retained(raw, events, plan)
    controls = negative_controls(raw, events, plan) if events else []
    store = Store(state_root())
    raw_artifact, event_artifact = store.publish(raw), store.publish(events)
    references = list(raw.get("evidence_references", {}).get("artifacts", [])) + [
        {"sha256": raw_artifact, "role": "native-storage-collection"},
        {"sha256": event_artifact, "role": "native-storage-causal-events"},
    ]
    after = source_identity()
    return {
        "schema_version": "1.0.0",
        "status": "completed",
        "executed": True,
        "execution_kind": "native-composition",
        "campaign": plan["id"],
        "scope": CAPABILITIES,
        "group": group,
        "started_at": started,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "protocol": plan,
        "protocol_sha256": digest(plan),
        "source_before": before,
        "source_after": after,
        "cohort_admission": admission,
        "outcome": "passed"
        if before == after
        and raw["outcome"] == assessment["outcome"] == "passed"
        and len(controls) == 6
        and all(row["detected"] for row in controls)
        else "failed",
        "events": events,
        "assessment": assessment,
        "negative_controls": controls,
        "layer_collection_artifact": raw_artifact,
        "retained_directory": str(directory),
        "evidence_references": {"schema_version": "1.0.0", "artifacts": references, "files": []},
        "qualification": "not automatic; original whole-stack plan, exact bindings and independently reviewed evidence remain required",
    }
