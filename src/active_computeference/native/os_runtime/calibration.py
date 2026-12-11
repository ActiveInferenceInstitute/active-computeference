"""Pre-admitted GNN observation mappings for actual OS/runtime collections."""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

from active_computeference.paths import project_root, state_root
from active_computeference.stack.events import ClockStamp, Event, TypedValue
from active_computeference.store import Store, digest
from active_computeference.trial_evidence import (
    EventBatch,
    ProjectionMapping,
    TrialPlan,
    mapping_identity,
    plan_identity,
)

from .contracts import CLAUSES, GROUPS
from .population import CONTEXTS, MINIMUM, yield_count
from .storage import CONFIGURATIONS

PROFILES = ("H09", "H10", "H11", "H12", "H13", "H14", "S01", "S02", "S03")
INNER_C_CLOCKS = {"H10", "H11", "H13", "H14"}
BOOT_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


def _outer_boot_text() -> str | None:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text()
    except OSError:
        return None


def clock_identity(profile: str, raw: dict, admitted_boot: str) -> dict:
    """Observe clock owners; no logical/sample identity can replace a boot."""
    outer_text = _outer_boot_text()
    outer = outer_text.strip() if isinstance(outer_text, str) else None
    outer_valid = bool(outer and re.fullmatch(BOOT_UUID, outer) and outer == admitted_boot)
    inner_lines = []
    if profile in INNER_C_CLOCKS:
        executions = raw.get("executions", [])
        text = executions[0].get("stdout", "") if executions else ""
        inner_lines = [
            line.removeprefix("AC_INNER_BOOT_ID=")
            for line in text.replace("\r\n", "\n").splitlines()
            if line.startswith("AC_INNER_BOOT_ID=")
        ]
    inner_valid = profile not in INNER_C_CLOCKS or (
        len(inner_lines) == 1 and re.fullmatch(BOOT_UUID, inner_lines[0]) is not None
    )
    return {
        "schema_version": "active-computeference.native-clock-identity.v1",
        "outer": {
            "path": "/proc/sys/kernel/random/boot_id",
            "raw_text": outer_text,
            "admitted_boot_id": admitted_boot,
            "boot_id": outer if outer_valid else None,
            "outcome": "observed" if outer_valid else "missing",
        },
        "inner": {
            "source": "executions[0].stdout.AC_INNER_BOOT_ID",
            "raw_values": inner_lines,
            "boot_id": inner_lines[0] if profile in INNER_C_CLOCKS and inner_valid else None,
            "outcome": "not_required"
            if profile not in INNER_C_CLOCKS
            else "observed"
            if inner_valid
            else "missing",
        },
        "outcome": "observed" if outer_valid and inner_valid else "missing",
        "replacement_boot_inferred": False,
    }


def calibration_identity(profile_id: str) -> dict:
    if profile_id not in PROFILES:
        raise ValueError("selected OS/runtime profile required")
    root = project_root()
    paths = (
        sorted((root / "src/active_computeference/native/os_runtime").glob("*.py"))
        + sorted((root / "lab/native-assets/os-runtime").glob("*"))
        + [
            root / "profiles/os-runtime-native-pins.json",
            root / "src/active_computeference/native/kernel_fixture.py",
            root / "src/active_computeference/native/storage_composition.py",
            root / "src/active_computeference/native/language_trials.py",
            root / "src/active_computeference/native/compiler_refinement.py",
            root / "lab/os-reference-action.py",
            root / "lab/os-reference-pins.json",
            root / "lab/native-assets/os-reference/ltp-kill05",
            root / "provenance/ltp-root-reference-build.json",
        ]
    )
    hashes = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in paths
        if path.is_file()
    }
    return {
        "collector_id": profile_id + "-native-os-runtime-v5",
        "collector_source_sha256": digest(hashes),
        "collector_sources": hashes,
        "workload_id": profile_id + "-reserved-native-query-v5",
        "target_kind": "virtual" if profile_id.startswith("S") or profile_id == "H09" else "emulated",
    }


def calibration_configuration(profile_id: str) -> dict:
    identity = calibration_identity(profile_id)
    configurations = {}
    for index, group in enumerate(GROUPS):
        configurations[group] = {"seed": 1009 + 1000 * index}
        if profile_id == "H09":
            configurations[group].update(
                {
                    "native_trials": 256,
                    "trials_per_context": 128,
                    "byte_seed_uint32": (0x51A50009 + 0x10000 * index) % 2**32,
                    "invalid_context_seed_xor": 0x82D01357,
                    "success_errno_adversary": "EBADF9 deliberately remains stale after successful read; classify return contract before errno",
                    "pipe_byte": 89 + index,
                    "blocking_byte": 74 + index,
                    "exit_status": 31 + index,
                }
            )
        elif profile_id == "H10":
            configurations[group].update(
                {
                    "yield_trials": yield_count(group),
                    "deadline_ns": 1_000_000,
                    "futex_timeout_ns": 2_000_000 * (index + 1),
                    "timer_expiry_ns": 6_000_000 * (index + 1),
                    "tracing": "sched_switch enabled; missing/lost trace rejects attribution; observer overhead included",
                }
            )
        elif profile_id == "H11":
            configurations[group].update(
                {
                    "native_trials": 256,
                    "trials_per_context": 128,
                    "fresh_pages": 128 + 64 * index,
                    "primary_mapping_pages": 2 + index,
                    "primary_access_offset_bytes": 11 + 17 * index,
                    "private_parent_byte": 49 + index,
                    "alias_byte": 97 + index,
                }
            )
        elif profile_id == "H12":
            configurations[group].update(CONFIGURATIONS[group])
            configurations[group]["query_context"] = (
                "durably acknowledged complete-chain writes only; early ACK faults remain separate native negative controls"
            )
        elif profile_id == "H13":
            configurations[group].update(
                {
                    "native_command_trials": 256,
                    "trials_per_context": 128,
                    "fio_numjobs": (1, 3, 5)[index],
                    "primary_command_preconditioning": "CRC32C fio workload completes before the256 native command calls",
                    "fio_iodepth": 4,
                    "fio_bytes_per_job": 8388608,
                    "fio_offset_increment_bytes": 8388608,
                    "negative_direct_read_offset_bytes": 1,
                    "negative_direct_read_errno": 22,
                    "cache": "QEMU NVMe raw writeback",
                }
            )
        elif profile_id == "H14":
            configurations[group].update(
                {
                    "native_policy_trials": 128,
                    "denied_uid": 65510 - index,
                    "fixture_bytes": 8 + 2 * index,
                    "dropped_bypass_caps": ["CAP_DAC_OVERRIDE", "CAP_DAC_READ_SEARCH"],
                }
            )
        elif profile_id == "S01":
            configurations[group].update(
                {
                    "abi_seed_base": 1001 + 1000 * index,
                    "csmith_seeds": [1001 + index * 1000, 1002 + index * 1000, 1003 + index * 1000],
                    "csmith_max_block_depth": 1,
                    "csmith_max_block_size": 2,
                    "csmith_max_expr_complexity": 3,
                    "abi_calls_per_context": 48,
                    "abi_aggregate_observations": 384,
                    "abi_seed_derivation": "SHA256 active-computeference-abi-v5:group:context:index first64bits big-endian; distinct within/across contexts",
                }
            )
        elif profile_id == "S02":
            configurations[group].update(
                {
                    "work_iterations": (3300, 3900, 4500)[index],
                    "regimes": ["G1-32MiB", "Serial-64MiB"],
                    "recording": [False, True],
                    "deadline_ns": 100_000_000,
                    "warmup_phases": 1,
                    "measurement_phases": 2,
                }
            )
        else:
            configurations[group].update(
                {
                    "native_integer_inputs": 640,
                    "native_calls_per_context": 128,
                    "input_derivation": "SHA256 active-computeference-core-v5:group:context:index first2uint32; divisor0/nonzero admitted separately",
                    "operations": ["add", "mul", "xor", "div_u"],
                    "official_core_reference": "pinned i32.wast full first-module assertions",
                    "official_wasi_reference": "nine pinned Preview1 no-preopen tests",
                }
            )
    value = {
        "schema_version": "active-computeference.os-runtime-configuration.v5",
        "profile_id": profile_id,
        "workload_id": identity["workload_id"],
        "groups": configurations,
        "contexts": list(CONTEXTS[profile_id]),
        "minimum_observed_per_group_per_context": MINIMUM[profile_id],
        "configuration_scope": "whole prespecified group schedule; individual configuration differences remain explicit and never erased",
        "unsupported": "Physical timing/power loss and unadmitted features are outside this virtual/emulated profile",
    }
    return {"configuration": value, "workload_configuration_sha256": digest(value)}


def calibration_mapping(profile_id: str) -> dict:
    if profile_id not in PROFILES:
        raise ValueError("selected OS/runtime profile required")
    base = {
        "mapping_id": profile_id + "-native-query-v5",
        "profile_id": profile_id,
        "query_description": profile_id + " native workload-conditioned event query",
        "native_clause": "; ".join(CLAUSES[profile_id]),
        "event_kind": profile_id + ".native.query",
        "source": profile_id + ".native-observer",
        "destination": profile_id + ".gnn-query",
        "assumptions": [
            "Independent reference roles and native process semantics remain separate; no probe verdict supplies an event",
            "Shared runtime, boot and stimulus induce dependence; this bounded model is workload-conditioned and does not certify production incidence",
        ],
    }
    fields = {
        "H09": {
            "semantics": "syscall_errno_v1",
            "field": "errno",
            "value_kind": "uint",
            "width_bits": 32,
            "units": "POSIX errno",
            "return_field": "return_value",
            "return_width_bits": 64,
            "return_units": "bytes",
            "selected_errnos": [9],
        },
        "H10": {
            "semantics": "integer_classes_v1",
            "field": "deadline_exceeded",
            "value_kind": "uint",
            "width_bits": 8,
            "units": "binary deadline exceedance",
            "positive_values": [1],
            "negative_values": [0],
        },
        "H11": {
            "semantics": "integer_classes_v1",
            "field": "child_status",
            "value_kind": "sint",
            "width_bits": 32,
            "units": "Linux wait status encoding signal as negative",
            "positive_values": [-11],
            "negative_values": [0],
        },
        "H12": {
            "semantics": "text_classes_v1",
            "field": "recovery_relation",
            "value_kind": "text",
            "units": "exact acknowledged payload recovery relation",
            "positive_values": ["missing", "different"],
            "negative_values": ["exact"],
        },
        "H13": {
            "semantics": "integer_classes_v1",
            "field": "command_status",
            "value_kind": "sint",
            "width_bits": 32,
            "units": "NVMe ioctl completion status",
            "positive_values": [1, 16385],
            "negative_values": [0],
        },
        "H14": {
            "semantics": "integer_classes_v1",
            "field": "forbidden_resource_accessed",
            "value_kind": "uint",
            "width_bits": 8,
            "units": "binary forbidden resource open",
            "positive_values": [1],
            "negative_values": [0],
        },
        "S01": {
            "semantics": "integer_reference_difference_v1",
            "field": "native_aggregate_uint96",
            "reference_field": "reference_aggregate_uint96",
            "value_kind": "uint",
            "width_bits": 96,
            "units": "lossless uint64:uint32 ABI aggregate",
        },
        "S02": {
            "semantics": "integer_classes_v1",
            "field": "deadline_exceeded",
            "value_kind": "uint",
            "width_bits": 8,
            "units": "binary GC pause deadline exceedance",
            "positive_values": [1],
            "negative_values": [0],
        },
        "S03": {
            "semantics": "text_classes_v1",
            "field": "native_core_outcome",
            "value_kind": "text",
            "units": "attributed Core execution outcome",
            "positive_values": ["trap"],
            "negative_values": ["value"],
        },
    }
    if len(CONTEXTS[profile_id]) > 1:
        base.update(context_field="model_context", contexts=list(CONTEXTS[profile_id]))
    return ProjectionMapping.model_validate({**base, **fields[profile_id]}).model_dump()


def admit_plan(profile: str, group: str, value: dict) -> TrialPlan:
    """Verify original prespecification before any workload can execute."""
    plan = TrialPlan.model_validate(value)
    identity, configuration = calibration_identity(profile), calibration_configuration(profile)
    for name in ("collector_id", "collector_source_sha256", "workload_id", "target_kind"):
        if getattr(plan, name) != identity[name]:
            raise ValueError("trial plan differs from native " + name)
    if (
        plan.mapping_sha256 != mapping_identity(calibration_mapping(profile))
        or plan.workload_configuration_sha256 != configuration["workload_configuration_sha256"]
    ):
        raise ValueError("trial mapping/configuration differs from admitted collector")
    if group not in plan.fit_groups + plan.validation_groups + plan.test_groups:
        raise ValueError("native collection group is absent from plan")
    if plan.boot_id != Path("/proc/sys/kernel/random/boot_id").read_text().strip():
        raise ValueError("target boot differs from original trial plan")
    from active_computeference.campaigns.query_models import load_empirical_model

    if load_empirical_model(profile)["semantic_sha256"] != plan.model_semantic_sha256:
        raise ValueError("native query differs from parsed GNN semantic identity")
    return plan


def _payload(field: str, value, mapping: dict) -> dict:
    return {field: TypedValue(mapping["value_kind"], value, mapping["width_bits"], mapping["units"])}


def build_batch(profile: str, group: str, raw: dict, plan: TrialPlan, started_at: str) -> dict:
    """Create evidence under the original admitted hash inside the native worker."""
    mapping = calibration_mapping(profile)
    identity = calibration_identity(profile)
    clocks = clock_identity(profile, raw, plan.boot_id)
    events, references = [], []
    run_id = str(uuid.uuid4())
    source = (
        raw.get("additional", {}).get("projection")
        if profile in {"H09", "H11", "H14"}
        else raw.get("projection")
    )
    pairs = []
    if profile in {"H09", "H11", "H13", "H14"}:
        for row in (source or {}).get("trials", []):
            native = row["native"]
            if profile == "H09":
                payload = _payload("errno", native["errno"], mapping)
                payload["return_value"] = TypedValue("sint", native["return_value"], 64, "bytes")
            elif profile in {"H11", "H13"}:
                payload = _payload(mapping["field"], native[mapping["field"]], mapping)
            else:
                payload = (
                    _payload(mapping["field"], row["event_observed"], mapping)
                    if row["event_observed"] is not None
                    else {}
                )
                payload["native_open_return"] = TypedValue(
                    "sint", native["open_return"], 64, "file descriptor or -1"
                )
                payload["native_errno"] = TypedValue("uint", native["errno"], 32, "POSIX errno")
            pairs.append(
                (
                    payload,
                    row["reference"],
                    row["event_observed"] is not None,
                    native["begin_ns"],
                    native["end_ns"],
                    row.get("model_context", CONTEXTS[profile][0]),
                    {"native_receipt": native, "trial_id": row["trial_id"]},
                )
            )
    elif profile == "H10":
        text = raw["executions"][0]["stdout"]
        for line in text.splitlines():
            if line.startswith("AC_TIMING="):
                value = json.loads(line[10:])
                duration = value["duration_ns"]
                payload = _payload("deadline_exceeded", int(duration > 1_000_000), mapping)
                payload["native_duration_ns"] = TypedValue("uint", duration, 64, "ns")
                payload["deadline_ns"] = TypedValue("uint", 1_000_000, 64, "ns")
                pairs.append(
                    (
                        payload,
                        {
                            "role": "actual same-clock interval and prespecified deadline; no fabricated reference latency",
                            "deadline_ns": 1_000_000,
                        },
                        raw.get("additional", {}).get("trace", {}).get("outcome") == "passed",
                        value["begin_ns"],
                        value["end_ns"],
                        CONTEXTS[profile][0],
                        {"trial_id": value["trial_id"], "native_call": "sched_yield", "tracing": True},
                    )
                )
    elif profile == "H12":
        for case in raw.get("cases", []):
            if case.get("phase") != "write_durable":
                continue
            observation = case.get("recovery", {}).get("recovery")
            reference = case.get("reference", {})
            relation = (
                "unknown"
                if observation is None
                else "missing"
                if observation.get("exists") is False
                else "exact"
                if observation.get("observed_bytes") == reference.get("expected_bytes")
                and observation.get("observed_sha256") == reference.get("expected_payload_sha256")
                else "different"
            )
            payload = _payload("recovery_relation", relation, mapping)
            if observation and type(observation.get("observed_bytes")) is int:
                payload["native_recovered_bytes"] = TypedValue(
                    "uint", observation["observed_bytes"], 64, "bytes"
                )
            pairs.append(
                (
                    payload,
                    {
                        "expected_bytes": reference.get("expected_bytes"),
                        "expected_payload_sha256": reference.get("expected_payload_sha256"),
                        "role": "independent prepared bytes, journal replay and separate Linux recovery",
                    },
                    observation is not None
                    and case.get("original_crash_unchanged") is True
                    and case.get("replay", {}).get("check_complete") is True,
                    None,
                    None,
                    CONTEXTS[profile][0],
                    {"request_id": case.get("request_id"), "phase": case.get("phase")},
                )
            )
    elif profile == "S01":
        for trial in raw.get("families", {}).get("abi", {}).get("trials", []):
            reference_by_index = {x["seed_index"]: x for x in trial["reference"]}
            for native in trial["observed"]:
                expected = reference_by_index[native["seed_index"]]
                aggregate = (int(native["uint64"]) << 32) | int(native["uint32"])
                reference_aggregate = (int(expected["uint64"]) << 32) | int(expected["uint32"])
                payload = _payload("native_aggregate_uint96", aggregate, mapping)
                payload["reference_aggregate_uint96"] = TypedValue(
                    "uint", reference_aggregate, 96, mapping["units"]
                )
                payload["native_uint64"] = TypedValue("uint", int(native["uint64"]), 64, "dimensionless")
                payload["native_uint32"] = TypedValue("uint", int(native["uint32"]), 32, "dimensionless")
                payload["input_seed_uint64"] = TypedValue(
                    "uint", int(trial["seeds_uint64"][native["seed_index"]]), 64, "dimensionless"
                )
                payload["build_identity"] = TypedValue(
                    "text", digest(trial["program_sources"]), units="SHA256 exact program source set"
                )
                pairs.append(
                    (
                        payload,
                        expected,
                        True,
                        None,
                        None,
                        trial["model_context"],
                        {
                            "seed_index": native["seed_index"],
                            "program_sources": trial["program_sources"],
                            "case_id": trial["case_id"],
                            "executed_binary_sha256": trial["executions"][-1].get("executable_sha256"),
                        },
                    )
                )
    elif profile == "S02":
        for trial in raw.get("trials", []):
            if not trial.get("instrumented"):
                continue
            for pause in (trial.get("jfr_measurement_attribution") or {}).get("measurement_gc_pauses", []):
                duration = int(pause["duration_ns"])
                payload = _payload("deadline_exceeded", int(duration > 100_000_000), mapping)
                payload["native_pause_duration_ns"] = TypedValue("uint", duration, 64, "ns")
                payload["deadline_ns"] = TypedValue("uint", 100_000_000, 64, "ns")
                payload["recording_sha256"] = TypedValue(
                    "text", trial["raw_jfr"]["sha256"], units="SHA256 native JFR recording"
                )
                payload["recording_event_index"] = TypedValue(
                    "uint", pause["recording_event_index"], 64, "native JFR event ordinal"
                )
                pairs.append(
                    (
                        payload,
                        {
                            "deadline_ns": 100_000_000,
                            "jfr_native_event": pause,
                            "role": "JFR native duration and prespecified deadline; no cross-clock subtraction",
                        },
                        True,
                        None,
                        None,
                        trial["collector"] + "_" + trial["heap"],
                        {
                            "case_id": trial["case_id"],
                            "recording_sha256": trial["raw_jfr"]["sha256"],
                            "native_jfr_pause": pause,
                            "collector": trial["collector"],
                            "heap": trial["heap"],
                        },
                    )
                )
    else:
        for trial in (source or {}).get("trials", []):
            observed = trial["observed"]
            payload = _payload("native_core_outcome", observed["kind"], mapping)
            payload["native_core_value_or_trap"] = TypedValue(
                "text",
                observed.get("value", observed.get("reason", "unavailable")),
                units="exact native Core value or attributed trap",
            )
            payload["module_sha256"] = TypedValue(
                "text", source["module_sha256"], units="SHA256 admitted Core module"
            )
            pairs.append(
                (
                    payload,
                    trial["reference"],
                    observed["kind"] in {"value", "trap"},
                    None,
                    None,
                    trial["model_context"],
                    {
                        "operation": trial["operation"],
                        "inputs_uint32": trial["inputs_uint32"],
                        "trial_id": trial["trial_id"],
                    },
                )
            )
    for index, (payload, reference, observed, begin, end, context, native_context) in enumerate(pairs):
        if context not in CONTEXTS[profile]:
            raise ValueError("native event context differs from the prespecified GNN population")
        if len(CONTEXTS[profile]) > 1:
            payload["model_context"] = TypedValue("text", context)
        outer_boot = clocks["outer"]["boot_id"]
        inner_missing = profile in INNER_C_CLOCKS and clocks["inner"]["outcome"] != "observed"
        event_id = run_id + ":" + str(index)
        references.append(
            {
                "event_id": event_id if outer_boot is not None else None,
                "native_trial_id": run_id + ":native:" + str(index),
                "model_context": context,
                "reference": reference,
                "native_context": native_context,
                "native_clock_bracket_ns": {"begin": begin, "end": end},
                "selected_event_emitted": outer_boot is not None,
            }
        )
        if outer_boot is None:
            continue
        if begin is not None and end is not None and not inner_missing:
            clock = ClockStamp(
                ("outer-Linux-CLOCK_MONOTONIC-native-bracket:" + str(outer_boot))
                if profile == "H09"
                else "inner-Linux-CLOCK_MONOTONIC-native-bracket:" + clocks["inner"]["boot_id"],
                Fraction(begin + end, 2),
                Fraction(end - begin, 2),
                "empirical",
            )
        else:
            clock = ClockStamp(
                "outer-native-observer-packaging-CLOCK_MONOTONIC-ns:" + str(outer_boot),
                time.monotonic_ns(),
                0,
                "empirical",
            )
        events.append(
            Event(
                event_id,
                mapping["source"],
                mapping["destination"],
                mapping["event_kind"],
                event_id + ":transaction",
                index,
                clock,
                payload,
                outcome="observed" if observed and not inner_missing else "missing",
            ).to_dict()
        )
    configured = calibration_configuration(profile)["configuration"]["groups"][group]
    expected_count = (
        256
        if profile in {"H09", "H11", "H13"}
        else 128
        if profile == "H14"
        else 640
        if profile == "S03"
        else configured["yield_trials"]
        if profile == "H10"
        else configured["fresh_crash_pairs"]
        if profile == "H12"
        else 384
        if profile == "S01"
        else len(pairs)
    )
    store = Store(state_root())
    artifacts = {
        "native_events": store.publish(events),
        "source_level_references": store.publish(references),
        "original_native_collector": store.publish(raw),
        "native_clock_identity": store.publish(clocks),
    }
    batch = EventBatch.model_validate(
        {
            "batch_id": str(uuid.uuid4()),
            "run_id": run_id,
            "target_id": plan.target_id,
            "target_kind": plan.target_kind,
            "boot_id": plan.boot_id,
            "workload_id": identity["workload_id"],
            "workload_configuration_sha256": plan.workload_configuration_sha256,
            "group": group,
            "protocol_sha256": plan_identity(plan.model_dump()),
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "collector_id": identity["collector_id"],
            "collector_source_sha256": identity["collector_source_sha256"],
            "raw_artifacts": artifacts,
            "expected_counts": {mapping["event_kind"]: expected_count},
            "trace_complete": bool(pairs)
            and len(pairs) == expected_count
            and all(row[2] for row in pairs)
            and clocks["outcome"] == "observed"
            and raw.get("outcome") == "passed",
            "events": events,
            "metadata": {
                "configuration": calibration_configuration(profile)["configuration"],
                "source_level_references": references,
                "raw_collection_outcome": raw.get("outcome"),
                "event_count_contract": "fixed prespecified native calls/accesses, except S02 actual variable-cardinality GC events in complete recorded measurement windows; no synthetic per-byte/per-IO trials",
                "mapping": mapping,
                "clock_identity": clocks,
                "probe_verdicts_used_as_observations": False,
                "clock_contract": "Native C brackets require their observed boot owner; otherwise an admitted outer packaging timestamp records receipt packaging only, never native/JFR latency. Missing clock ownership prevents complete observation.",
                "independence_limitations": [
                    "shared kernels/runtimes and controlled stimuli induce dependence",
                    "one crash/recovery is one H12 trial; bytes and subprocess oracle passes do not create extra trials",
                    "negative fault controls remain separate from empirical durable-write query",
                ],
            },
        }
    ).model_dump()
    batch_artifact = store.publish(batch)
    return {
        "batch": batch,
        "batch_sha256": digest(batch),
        "batch_artifact": batch_artifact,
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [{"sha256": value, "role": name} for name, value in artifacts.items()]
            + [{"sha256": batch_artifact, "role": "native-plan-bound-event-batch"}],
            "files": [],
        },
    }
