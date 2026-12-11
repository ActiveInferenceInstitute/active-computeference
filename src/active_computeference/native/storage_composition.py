"""Native application/runtime/syscall/ext4/Virtio crash and recovery campaign.

The inner Linux target is explicit emulated hardware. Images are never mounted
in the outer VM; originals survive every check, and recovery uses independent
copies. No physical power-loss or timing claim follows from a campaign pass.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import shutil
import stat
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

from active_computeference.files import read_regular
from active_computeference.paths import state_root
from active_computeference.stack.events import ClockStamp, Event, TypedValue
from active_computeference.stack.harness import run_bounded, target_fingerprint
from active_computeference.stack.native_trials import parse_strace, syscall_events
from active_computeference.store import digest

from .composition_admission import BootIdentityUnavailable, boot_identity_failure, read_boot_id

PROTOCOL = {
    "id": "native-storage-composition-v1",
    "groups": ["pilot-storage-01"],
    "image_bytes": 32 * 1024 * 1024,
    "bounds": {
        "controller_seconds": 360,
        "inner_boot_seconds": 45,
        "seed_creation_seconds": 20,
        "e2fsck_seconds": 15,
        "debugfs_seconds": 10,
    },
    "payload": "bytes0through255-repeated16times",
    "filesystem": "ext4,data=ordered,4096byte-blocks,initialized-journal-and-inode-tables",
    "fixture_cache_policy": "owned private native state cache; exact current builder/assets/runtime/pins/payload checks; legacy caches and modes preserved",
    "virtual_block_cache": "QEMU raw writeback; inner Linux file and directory fsync required by selected contract",
    "cases": ["write_durable", "write_early_ack"],
    "cut": "SIGKILL owned QEMU group only after an exact UUID raw UART ACK marker",
    "oracles": [
        "e2fsck-readonly-original",
        "e2fsck-replay-copy-plus-debugfs-exact-bytes",
        "separate-inner-Linux-recovery-copy",
    ],
    "expected_counts": {
        "storage.persistence.return": 4,
        "storage.acknowledged": 2,
        "storage.crash": 2,
        "storage.recovery": 2,
    },
    "independence": "predefined pilot; no fit/validation/heldout or physical timing qualification",
    "early_ack_fault": "ACK before any write/fsync/rename, explicitly unissued calls remain null; never infer that omitted fsync alone guarantees data loss",
}


def _sha(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            value.update(chunk)
    return value.hexdigest()


def _complete(receipt: dict, accepted=(0,)) -> bool:
    return (
        receipt.get("returncode") in accepted
        and receipt.get("termination_reason") is None
        and receipt.get("output_truncated") is False
        and receipt.get("executable_unchanged") is True
    )


def archive_image(path: Path, directory: Path) -> dict:
    """Preserve image bytes in a reconstructible content-addressed companion."""
    source_sha = _sha(path)
    destination = directory / (source_sha + ".ext4.gz")
    if not destination.exists():
        temporary = directory / (".image-" + uuid.uuid4().hex)
        with (
            path.open("rb") as source,
            temporary.open("xb") as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as output,
        ):
            shutil.copyfileobj(source, output)
        temporary.rename(destination)
    if _sha(path) != source_sha:
        raise ValueError("image changed during forensic archival")
    with gzip.open(destination, "rb") as stream:
        reconstructed = hashlib.sha256()
        total = 0
        while chunk := stream.read(1024 * 1024):
            total += len(chunk)
            if total > PROTOCOL["image_bytes"]:
                raise ValueError("occupied image companion expands beyond selected image budget")
            reconstructed.update(chunk)
    if reconstructed.hexdigest() != source_sha or total != path.stat().st_size:
        raise ValueError("occupied image companion does not reconstruct retained image")
    return {
        "path": str(destination),
        "encoding": "gzip",
        "compressed_bytes": destination.stat().st_size,
        "compressed_sha256": _sha(destination),
        "original_path": str(path),
        "bytes": total,
        "sha256": source_sha,
        "reconstruction_verified": True,
    }


def storage_oracle(phase: str, checkpoint: dict | None, replay: dict, recovery: dict | None) -> dict:
    """Independent exact contract oracle; native target assertion bits ignored."""
    errors, faults = [], []
    if (
        checkpoint is None
        or checkpoint.get("acknowledged") is not True
        or checkpoint.get("expected_bytes") != 4096
    ):
        errors.append("missing complete acknowledged application operation")
    calls = (checkpoint or {}).get("syscall_returns", {})
    complete_chain = calls == {"write": 4096, "file_fsync": 0, "rename": 0, "directory_fsync": 0}
    expected_sha = hashlib.sha256(bytes(range(256)) * 16).hexdigest()
    observed_matches = (
        replay.get("exists") is True
        and replay.get("observed_bytes") == 4096
        and replay.get("observed_sha256") == expected_sha
    )
    if not replay.get("check_complete") or recovery is None:
        errors.append("independent replay or separate kernel recovery is incomplete")
    elif phase == "write_durable":
        if not complete_chain:
            errors.append("ACK preceded the required successful persistence chain")
        if not observed_matches:
            errors.append("acknowledged durable bytes absent or different after independent journal recovery")
        if (
            recovery.get("exists") is not True
            or recovery.get("observed_bytes") != 4096
            or recovery.get("observed_sha256") != expected_sha
        ):
            errors.append("separate kernel recovery disagrees with exact durable bytes")
    elif phase == "write_early_ack":
        if (
            complete_chain
            or any(value is not None for value in calls.values())
            or set(calls) != {"write", "file_fsync", "rename", "directory_fsync"}
        ):
            errors.append("early-ACK fault control did not precede the persistence chain")
        else:
            faults.append("ack-before-write-and-persistence-chain")
        if replay.get("exists") is not False or recovery.get("exists") is not False:
            errors.append("pre-write negative-control absence differs between independent oracles")
    else:
        raise ValueError("unknown selected storage phase")
    return {
        "outcome": "passed" if not errors else "failed",
        "violations": errors,
        "expected_faults_rejected": faults,
        "expected_payload_sha256": expected_sha,
        "scope": "selected write/fsync/rename/directory-fsync ACK contract under an inner-VM SIGKILL; no general fsync or physical-device qualification",
    }


def _native_uart_lines(uart: str) -> list[tuple[int, str]]:
    return [
        (index, line)
        for index, line in enumerate(uart.splitlines(), 1)
        if re.match(r"^(?:\d+\s+)?[0-9]{1,20}\.[0-9]+ ", line)
    ]


def persistence_witness(uart: str, request_id: str, pid: int) -> dict:
    """Extract the exact successful persistence chain from native strace.

    Only retained complete syscall records for the measured workload PID count.
    Application marker claims and kernel boot messages cannot supply a call.
    """
    target = "/target/acknowledged-" + str(uuid.UUID(request_id))
    pending = target + ".pending"
    retained = _native_uart_lines(uart)
    lines = [line for _, line in retained]
    observations, missing = parse_strace("\n".join(lines), default_pid=pid)
    selected = []
    for observation in observations:
        if observation.pid != pid:
            continue
        role = None
        if observation.name == "write" and observation.descriptor_path == pending:
            role = "write"
        elif observation.name == "fsync" and observation.descriptor_path == pending:
            role = "file_fsync"
        elif observation.name in ("rename", "renameat", "renameat2"):
            source = lines[observation.source_lines[0] - 1]
            if re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', source) == [pending, target]:
                role = "rename"
        elif observation.name == "fsync" and observation.descriptor_path == "/target":
            role = "directory_fsync"
        if role:
            selected.append(
                {
                    "role": role,
                    "return_value": str(observation.return_value)
                    if observation.return_value is not None
                    else None,
                    "source_document": "raw-uart",
                    "source_lines": [retained[index - 1][0] for index in observation.source_lines],
                    "pid": observation.pid,
                    "entry_seconds": str(observation.entry_time),
                    "exit_seconds": str(observation.exit_time),
                    "clock_uncertainty_seconds": str(observation.clock_uncertainty),
                }
            )
    roles = [row["role"] for row in selected]
    return {
        "complete_chain": roles == ["write", "file_fsync", "rename", "directory_fsync"]
        and [row["return_value"] for row in selected] == ["4096", "0", "0", "0"],
        "selected_calls": selected,
        "missingness": [
            {**row, "line": retained[row["line"] - 1][0], "source_document": "raw-uart"} for row in missing
        ],
        "native_syscall_count": len(observations),
        "basis": "exact UUID paths, workload PID, actual successful native syscall returns and per-thread execution order; marker claims excluded",
    }


def _replay_payload(dump: Path, diagnostic: str, maximum_bytes: int) -> dict:
    """Distinguish confirmed absence from a present file whose bytes could not be read."""
    if type(maximum_bytes) is not int or not 0 < maximum_bytes <= 16 * 1024:
        raise ValueError("invalid bounded replay payload size")
    observation = {"exists": None, "observed_bytes": None, "observed_sha256": None}
    try:
        info = dump.lstat()
    except FileNotFoundError:
        if "File not found" in diagnostic:
            observation.update(exists=False, observed_bytes=0)
        return observation
    if not stat.S_ISREG(info.st_mode):
        return observation
    observation["exists"] = True
    try:
        contents = read_regular(dump, maximum_bytes)
    except (OSError, ValueError):
        return observation
    observation.update(observed_bytes=len(contents), observed_sha256=hashlib.sha256(contents).hexdigest())
    return observation


def _replay_oracle(
    crash: Path, directory: Path, request_id: str, tools: dict, *, maximum_payload_bytes: int = 8192
) -> dict:
    original = _sha(crash)
    readonly = run_bounded([tools["e2fsck"], "-fn", str(crash)], timeout=15)
    replay = directory / "oracle-replay.ext4"
    shutil.copyfile(crash, replay)
    repaired = run_bounded([tools["e2fsck"], "-fy", str(replay)], timeout=15)
    dump = directory / "oracle-payload.bin"
    command = f"dump /acknowledged-{request_id} {dump}"
    dumped = run_bounded([tools["debugfs"], "-R", command, str(replay)], timeout=10)
    observation = _replay_payload(dump, dumped["stderr"], maximum_payload_bytes)
    return {
        "readonly_check": readonly,
        "replay_check": repaired,
        "debugfs": dumped,
        "original_image_sha256": original,
        "original_unchanged": _sha(crash) == original,
        "replay_image": str(replay),
        "replay_image_sha256": _sha(replay),
        **observation,
        "check_complete": _complete(readonly, (0, 4))
        and _complete(repaired, (0, 1, 2, 3))
        and _complete(dumped)
        and observation["observed_bytes"] is not None
        and _sha(crash) == original,
    }


def _compressed(path: Path) -> dict:
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("UART exceeds selected bounded raw observation size")
    raw = path.read_bytes()
    body = gzip.compress(raw, mtime=0)
    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "encoding": "gzip+base64",
        "compressed_sha256": hashlib.sha256(body).hexdigest(),
        "payload": base64.b64encode(body).decode(),
    }


def recovery_payload(observation: dict) -> dict[str, TypedValue]:
    """Absence is a measured state, never an invented zero file length."""
    if observation.get("exists") is False:
        return {
            "file_state": TypedValue("text", "absent"),
            "missing_reason": TypedValue(
                "text", "target path was absent; no file length or content digest was observed"
            ),
        }
    if (
        observation.get("exists") is not True
        or type(observation.get("observed_bytes")) is not int
        or not 0 <= observation["observed_bytes"] <= 8192
        or not isinstance(observation.get("observed_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", observation.get("observed_sha256", ""))
    ):
        raise ValueError("complete native recovery state/length/content identity required")
    return {
        "file_state": TypedValue("text", "present"),
        "observed_bytes": TypedValue("uint", observation["observed_bytes"], 32, units="bytes"),
        "observed_sha256": TypedValue("text", observation["observed_sha256"]),
    }


def run_storage_composition(*, group: str = "pilot-storage-01", output_dir: Path | None = None) -> dict:
    from active_computeference.lab import is_guest

    from .kernel_fixture import FixtureUnavailable, boot_storage_trial, prepare_fixture

    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "native storage composition requires the marked dedicated Linux VM",
            "host_empirical_execution": False,
        }
    if group not in PROTOCOL["groups"]:
        raise ValueError("only the committed pilot-storage-01 group is admitted")
    tools = {name: shutil.which(name) for name in ("mke2fs", "e2fsck", "debugfs", "qemu-system-aarch64")}
    if any(value is None for value in tools.values()):
        return {
            "status": "unavailable",
            "executed": False,
            "missing_tools": [k for k, value in tools.items() if value is None],
        }
    try:
        boot = read_boot_id()
    except BootIdentityUnavailable as error:
        return boot_identity_failure(error, group=group, host_empirical_execution=False)
    run_id = str(uuid.uuid4())
    directory = (
        Path(output_dir) / run_id if output_dir is not None else state_root() / "native-storage" / run_id
    )
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    companions = directory / "images"
    companions.mkdir()
    started = datetime.now(timezone.utc).isoformat()
    target = target_fingerprint()
    target["outer_target_kind"] = target["target_kind"]
    target["target_kind"] = "emulated"
    target["kind"] = "emulated"
    target["tools"] = {name: _sha(Path(path).resolve()) for name, path in tools.items()}
    cases, artifacts, events, failure, fixture, seed_receipt = [], {}, [], None, None, None
    try:
        fixture = prepare_fixture(state_root() / "native-storage-fixture-cache")
        target["kernel_sha256"], target["initramfs_sha256"] = (
            fixture["kernel_sha256"],
            fixture["initramfs_sha256"],
        )
        seed = directory / "seed.ext4"
        with seed.open("xb") as stream:
            stream.truncate(PROTOCOL["image_bytes"])
        seed_receipt = run_bounded(
            [
                tools["mke2fs"],
                "-q",
                "-F",
                "-t",
                "ext4",
                "-b",
                "4096",
                "-E",
                "lazy_itable_init=0,lazy_journal_init=0",
                "-L",
                "ACSTORE",
                str(seed),
            ],
            timeout=20,
        )
        if not _complete(seed_receipt):
            raise ValueError("disposable ext4 seed creation incomplete")
        artifacts["seed.ext4"] = archive_image(seed, companions)
        for phase in PROTOCOL["cases"]:
            request_id = str(uuid.uuid4())
            case_dir = directory / phase
            case_dir.mkdir()
            write = boot_storage_trial(fixture, seed, case_dir / "write", phase, request_id, timeout=45)
            case = {"phase": phase, "request_id": request_id, "write": write}
            cases.append(case)
            crash = Path(write["image_path"])
            artifacts[phase + ".crash.ext4"] = archive_image(crash, companions)
            artifacts[phase + ".write.uart"] = _compressed(Path(write["uart_path"]))
            if (
                write["status"] != "completed"
                or not write["actual_sigkill"]
                or not write["input_image_unchanged"]
            ):
                raise ValueError("native QEMU crash did not occur at the complete selected ACK checkpoint")
            replay = _replay_oracle(crash, case_dir, request_id, tools)
            case["independent_replay"] = replay
            witness = persistence_witness(
                Path(write["uart_path"]).read_text(errors="replace"), request_id, write["checkpoint"]["pid"]
            )
            case["native_persistence_witness"] = witness
            artifacts[phase + ".oracle-replay.ext4"] = archive_image(Path(replay["replay_image"]), companions)
            recovered = boot_storage_trial(
                fixture, crash, case_dir / "recovery", "recover", request_id, timeout=45
            )
            case["recovery"] = recovered
            artifacts[phase + ".recovery.ext4"] = archive_image(Path(recovered["image_path"]), companions)
            artifacts[phase + ".recovery.uart"] = _compressed(Path(recovered["uart_path"]))
            case["oracle"] = storage_oracle(
                phase,
                write["checkpoint"],
                replay,
                recovered["recovery"] if recovered["status"] == "completed" else None,
            )
            if (phase == "write_durable" and not witness["complete_chain"]) or (
                phase == "write_early_ack" and witness["selected_calls"]
            ):
                case["oracle"]["outcome"] = "failed"
                case["oracle"]["violations"].append(
                    "actual native syscall persistence witness differs from selected phase"
                )
            if _sha(crash) != write["image_sha256"]:
                raise ValueError("preserved raw crash image changed during oracle or recovery")
            checkpoint = write["checkpoint"]
            domain = "inner-linux.monotonic:" + checkpoint["inner_boot_id"]
            ack_id, crash_id = f"{phase}:ack", f"{phase}:crash"
            preceding = None
            for call_index, call in enumerate(witness["selected_calls"]):
                identity = f"{phase}:persistence:{call_index}"
                payload = {
                    "role": TypedValue("text", call["role"]),
                    "pid": TypedValue("uint", call["pid"], 32),
                }
                if call["return_value"] is not None:
                    payload["return_value"] = TypedValue("sint", int(call["return_value"]), 64)
                events.append(
                    Event(
                        identity,
                        "inner.cpython",
                        "inner.linux.kernel",
                        "storage.persistence.return",
                        request_id,
                        len(events),
                        ClockStamp(
                            "inner-linux.realtime:" + checkpoint["inner_boot_id"],
                            call["exit_seconds"],
                            call["clock_uncertainty_seconds"],
                            "empirical",
                        ),
                        payload,
                        (preceding,) if preceding else (),
                        outcome="observed" if call["return_value"] is not None else "censored",
                    )
                )
                preceding = identity
            events.append(
                Event(
                    ack_id,
                    "native.application",
                    "native.uart-collector",
                    "storage.acknowledged",
                    request_id,
                    len(events),
                    ClockStamp(domain, Fraction(int(checkpoint["monotonic_ns"]), 10**9), kind="empirical"),
                    {
                        "expected_bytes": TypedValue("uint", checkpoint["expected_bytes"], 32, units="bytes"),
                        "phase": TypedValue("text", phase),
                    },
                    (preceding,) if preceding else (),
                    outcome="observed",
                )
            )
            outer_stamp = write.get("outer_clock", {}).get("sigkill_sent_ns")
            if outer_stamp is None:
                raise ValueError("exact outer SIGKILL stamp is unavailable")
            events.append(
                Event(
                    crash_id,
                    "native.uart-collector",
                    "native.qemu-control",
                    "storage.crash",
                    request_id,
                    len(events),
                    ClockStamp(
                        "outer-linux.monotonic:"
                        + Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                        Fraction(int(outer_stamp), 10**9),
                        kind="empirical",
                    ),
                    {
                        "qemu_returncode": TypedValue("sint", write["process_returncode"], 32),
                        "raw_image_sha256": TypedValue("text", write["image_sha256"]),
                    },
                    (ack_id,),
                    outcome="observed",
                )
            )
            observation = recovered.get("recovery")
            if observation is None:
                raise ValueError("native recovery observation missing")
            recovered_values = {**recovery_payload(observation), "phase": TypedValue("text", phase)}
            events.append(
                Event(
                    f"{phase}:recovery",
                    "native.recovery-application",
                    "native.uart-collector",
                    "storage.recovery",
                    request_id,
                    len(events),
                    ClockStamp(
                        "inner-linux.monotonic:" + observation["inner_boot_id"],
                        Fraction(int(observation["monotonic_ns"]), 10**9),
                        kind="empirical",
                    ),
                    recovered_values,
                    (crash_id,),
                    outcome="observed",
                )
            )
            # Retain exploratory inner syscall events separately from the fixed
            # three selected application/control outcomes per case.
            native_pid = checkpoint.get("pid")
            if type(native_pid) is int:
                retained_lines = _native_uart_lines(Path(write["uart_path"]).read_text(errors="replace"))
                text = "\n".join(line for _, line in retained_lines)
                parsed, missing = parse_strace(text, default_pid=native_pid)
                case["exploratory_syscall_events"] = [
                    event.to_dict()
                    for event in syscall_events(
                        parsed,
                        transaction_id=request_id,
                        component="inner.cpython",
                        boot_id=checkpoint["inner_boot_id"],
                        id_prefix=phase + ":syscall",
                    )
                ]
                case["trace_missingness"] = [
                    {**row, "line": retained_lines[row["line"] - 1][0], "source_document": "raw-uart"}
                    for row in missing
                ]
                case["syscall_event_source_lines"] = {
                    f"{phase}:syscall:{index}": [
                        retained_lines[line - 1][0] for line in observation.source_lines
                    ]
                    for index, observation in enumerate(parsed)
                }
    except (OSError, ValueError, KeyError, TypeError, FixtureUnavailable) as error:
        failure = f"{type(error).__name__}: {error}"
    trace_complete = (
        failure is None
        and len(cases) == 2
        and len(events) == sum(PROTOCOL["expected_counts"].values())
        and all(case.get("independent_replay", {}).get("check_complete") for case in cases)
        and all(event.outcome == "observed" for event in events)
    )
    observed_counts = Counter(event.kind for event in events)
    for kind, expected in PROTOCOL["expected_counts"].items():
        if observed_counts[kind] != expected:
            trace_complete = False
        for missing_index in range(max(0, expected - observed_counts[kind])):
            events.append(
                Event(
                    f"missing:{kind}:{missing_index}",
                    "native.storage-collector",
                    "native.storage-observer",
                    kind,
                    run_id,
                    len(events),
                    ClockStamp(
                        "outer-linux.monotonic:" + boot,
                        Fraction(time.monotonic_ns(), 10**9),
                        kind="empirical",
                    ),
                    {
                        "missing_reason": TypedValue(
                            "text",
                            "prespecified event has no retained native observation; timestamp marks collection, not an inferred event",
                        )
                    },
                    outcome="missing",
                )
            )
    raw_hashes = {name: value["sha256"] for name, value in artifacts.items()}
    if not raw_hashes:
        raw_hashes["collection-error"] = digest({"failure": failure})
    batch = {
        "schema_version": "active-computeference.native-trials.v1",
        "batch_id": str(uuid.uuid4()),
        "run_id": run_id,
        "target_id": digest(target),
        "target_kind": "emulated",
        "boot_id": boot,
        "workload_id": PROTOCOL["id"],
        "workload_configuration_sha256": digest({"protocol": PROTOCOL, "target": target}),
        "group": group,
        "protocol_sha256": digest(PROTOCOL),
        "started_at": started,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "collector_id": "native.storage-composition",
        "collector_source_sha256": digest(
            {
                "storage": _sha(Path(__file__)),
                "fixture": _sha(Path(__file__).with_name("kernel_fixture.py")),
                "workload": fixture["assets"] if fixture else None,
            }
        ),
        "raw_artifacts": raw_hashes,
        "expected_counts": PROTOCOL["expected_counts"],
        "trace_complete": trace_complete,
        "events": [event.to_dict() for event in events],
        "metadata": {
            "observed_counts_before_missing_placeholders": dict(observed_counts),
            "clock_domains": "each inner boot and outer controller monotonic domain are separate; no timestamp synchronization inferred",
            "causality": "exact UUID raw UART checkpoint received before owned QEMU SIGKILL; retained-image custody precedes independent copy recovery",
            "group_role": "pilot only",
            "full_syscall_stream": "exploratory; retained raw UART; no fixed event-rate denominator inferred",
        },
    }
    result = {
        "schema_version": "1.0.0",
        "status": "completed",
        "executed": True,
        "outcome": "passed"
        if trace_complete and all(case.get("oracle", {}).get("outcome") == "passed" for case in cases)
        else "failed",
        "campaign": PROTOCOL["id"],
        "execution_kind": "native-composition",
        "target_kind": "emulated",
        "run_id": run_id,
        "protocol": PROTOCOL,
        "batch": batch,
        "target": target,
        "target_fingerprint": target,
        "fixture": fixture,
        "seed_creation": seed_receipt,
        "cases": cases,
        "raw_artifacts": artifacts,
        "failure": failure,
        "retained_directory": str(directory),
        "scientifically_qualified": False,
        "whole_layer_qualification": False,
        "limitations": [
            "Actual inner Linux/CPython/ext4/Virtio under TCG; no physical block-device, NVMe or power-loss qualification",
            "QEMU writeback backing cache is an explicit selected target; outer filesystem is never crashed",
            "Pilot cases cannot be relabeled as independent calibration or heldout groups",
            "Independent oracle checks exact acknowledged bytes and a deliberately pre-write ACK fault; omission of fsync alone is not assumed to imply data loss",
        ],
    }
    full = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    retained = directory / ("result-" + hashlib.sha256(full).hexdigest() + ".json")
    retained.write_bytes(full)
    # The complete trace is source-bound and retained, while public transport
    # carries bounded application events and compressed raw UART/companion IDs.
    public_cases = [
        {key: value for key, value in case.items() if key != "exploratory_syscall_events"} for case in cases
    ]
    return {
        **result,
        "cases": public_cases,
        "complete_result": {
            "path": str(retained),
            "sha256": hashlib.sha256(full).hexdigest(),
            "bytes": len(full),
        },
    }
