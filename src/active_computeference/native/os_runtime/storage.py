"""Application-to-ext4 crash matrix with independent retained-image oracles."""

from __future__ import annotations

import base64
import gzip
import hashlib
import os
import shutil
import subprocess
import uuid
from pathlib import Path

from active_computeference.native.kernel_fixture import boot_storage_trial, prepare_fixture
from active_computeference.native.storage_composition import (
    _replay_oracle,
    archive_image,
    persistence_witness,
)
from active_computeference.paths import project_root, state_root
from active_computeference.store import Store

CONFIGURATIONS = {
    "fit": {
        "payload_bytes": 1537,
        "pattern_offset": 77,
        "negative_completed_calls": 0,
        "fresh_crash_pairs": 8,
    },
    "validation": {
        "payload_bytes": 6145,
        "pattern_offset": 139,
        "negative_completed_calls": 1,
        "fresh_crash_pairs": 4,
    },
    "heldout": {
        "payload_bytes": 12291,
        "pattern_offset": 211,
        "negative_completed_calls": 3,
        "fresh_crash_pairs": 4,
    },
}


def payload(configuration: dict) -> bytes:
    return bytes(
        (index + configuration["pattern_offset"]) % 251 for index in range(configuration["payload_bytes"])
    )


def oracle(configuration: dict, durable: bool, witness: dict, replay: dict, recovery: dict | None) -> dict:
    expected = payload(configuration)
    wanted = hashlib.sha256(expected).hexdigest()
    calls = witness.get("selected_calls", [])
    roles = [x["role"] for x in calls]
    values = [x["return_value"] for x in calls]
    complete = roles == ["write", "file_fsync", "rename", "directory_fsync"] and values == [
        str(len(expected)),
        "0",
        "0",
        "0",
    ]
    length = 4 if durable else configuration["negative_completed_calls"]
    native_sequence = (
        roles == ["write", "file_fsync", "rename", "directory_fsync"][:length]
        and values == [str(len(expected)), "0", "0", "0"][:length]
    )
    violations = []
    if not native_sequence:
        violations.append("actual native persistence calls differ from the declared crash cut")
    if not replay.get("check_complete") or recovery is None:
        violations.append("independent replay or separate kernel recovery unavailable")
    else:
        for value in (replay, recovery):
            if value.get("exists"):
                if value.get("observed_bytes") != len(expected) or value.get("observed_sha256") != wanted:
                    violations.append("present recovery content differs from exact prepared bytes")
            elif durable:
                violations.append("durably acknowledged bytes absent after recovery")
        if replay.get("exists") != recovery.get("exists") or replay.get("observed_sha256") != recovery.get(
            "observed_sha256"
        ):
            violations.append("userspace journal replay and independent Linux recovery disagree")
        if not durable and length == 0 and replay.get("exists") is not False:
            violations.append("pre-write negative control unexpectedly has a target file")
    return {
        "outcome": "passed" if not violations else "failed",
        "violations": violations,
        "native_completed_chain": complete,
        "ack_contract_accepted": complete,
        "expected_ack_contract_accepted": durable,
        "expected_payload_sha256": wanted,
        "expected_bytes": len(expected),
        "allowed_nondeterminism": "incomplete persistence chain may recover present exact bytes or an absent target; loss is never inferred from omitted fsync alone",
        "reference_role": "actual syscall order/returns plus independent e2fsck/debugfs and fresh Linux recovery; original crash image remains unchanged",
    }


def _fixture(directory: Path, config: dict) -> dict:
    base = prepare_fixture(directory / "base")
    tree = directory / "tree"
    tree.mkdir()
    with gzip.open(base["initramfs"], "rb") as stream:
        result = subprocess.run(
            ["cpio", "-id", "--no-absolute-filenames"],
            input=stream.read(),
            cwd=tree,
            capture_output=True,
            timeout=30,
        )
    if result.returncode:
        raise RuntimeError("disposable storage fixture extraction failed")
    template = (project_root() / "lab/native-assets/linux-storage/workload.py").read_text()
    template = template.replace("payload = bytes(range(256)) * 16", "payload = " + repr(payload(config)))
    template = template.replace(
        'if phase == "write_durable":',
        f'if phase == "write_durable" or {config["negative_completed_calls"]} > 0:',
    )
    # The write, fsync and rename stages remain real kernel calls. Fixed
    # source-generation branches admit the three exact negative cut positions.
    template = template.replace(
        '        os.fsync(fd)\n        calls["file_fsync"] = 0',
        f'        if phase == "write_durable" or {config["negative_completed_calls"]} >= 2:\n            os.fsync(fd)\n            calls["file_fsync"] = 0',
    )
    template = template.replace(
        '        os.rename(temporary, target)\n        calls["rename"] = 0',
        f'        if phase == "write_durable" or {config["negative_completed_calls"]} >= 3:\n            os.rename(temporary, target)\n            calls["rename"] = 0',
    )
    template = template.replace(
        '        os.fsync(directory)\n        calls["directory_fsync"] = 0',
        '        if phase == "write_durable":\n            os.fsync(directory)\n            calls["directory_fsync"] = 0',
    )
    (tree / "workload.py").write_text(template)
    names = ["."] + sorted(str(path.relative_to(tree)) for path in tree.rglob("*"))
    for name in names:
        os.utime(tree / name, (0, 0))
    result = subprocess.run(
        ["cpio", "--null", "-o", "-H", "newc", "--owner=0:0", "--reproducible"],
        input=("\0".join(names) + "\0").encode(),
        cwd=tree,
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError("disposable storage initramfs creation failed")
    archive = directory / "storage-initramfs.cpio.gz"
    with (
        archive.open("xb") as output,
        gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as stream,
    ):
        stream.write(result.stdout)
    return {
        **base,
        "initramfs": str(archive),
        "initramfs_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "derived_workload_sha256": hashlib.sha256(template.encode()).hexdigest(),
        "derived_configuration": config,
    }


def collect_storage(directory: Path, run, group: str) -> dict:
    config = CONFIGURATIONS[group]
    fixture_dir = directory / "fixture"
    fixture_dir.mkdir(mode=0o700)
    fixture = _fixture(fixture_dir, config)
    tools = {name: shutil.which(name) for name in ("mke2fs", "e2fsck", "debugfs")}
    if any(not value for value in tools.values()):
        return {"outcome": "unavailable", "reason": "required exact filesystem oracle tool absent"}
    seed = directory / "seed.ext4"
    with seed.open("xb") as stream:
        stream.truncate(32 * 1024 * 1024)
    creation = run(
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
            str(seed),
        ],
        timeout=20,
    )
    if creation.get("returncode") != 0:
        return {"outcome": "failed", "creation": creation}
    images = directory / "images"
    images.mkdir()
    archive_image(seed, images)
    cases = []
    schedule = [
        (phase, repetition)
        for repetition in range(config["fresh_crash_pairs"])
        for phase in ("write_durable", "write_early_ack")
    ]
    for phase, repetition in schedule:
        request = str(uuid.uuid4())
        case_dir = directory / (phase + "-" + str(repetition))
        case_dir.mkdir()
        write = boot_storage_trial(fixture, seed, case_dir / "write", phase, request, timeout=45)
        case = {
            "case_id": phase + "-" + str(repetition),
            "phase": phase,
            "fresh_crash_repetition": repetition,
            "request_id": request,
            "write": write,
        }
        cases.append(case)
        if write.get("image_path") and Path(write["image_path"]).is_file():
            case["crash_image_companion"] = archive_image(Path(write["image_path"]), images)
        if write.get("status") != "completed" or not write.get("actual_sigkill"):
            case["outcome"] = "failed"
            continue
        crash = Path(write["image_path"])
        replay = _replay_oracle(crash, case_dir, request, tools, maximum_payload_bytes=config["payload_bytes"])
        recovered = boot_storage_trial(fixture, crash, case_dir / "recovery", "recover", request, timeout=45)
        witness = persistence_witness(
            Path(write["uart_path"]).read_text(), request, write["checkpoint"]["pid"]
        )
        independent = oracle(
            config,
            phase == "write_durable",
            witness,
            replay,
            recovered.get("recovery") if recovered.get("status") == "completed" else None,
        )
        case.update(
            {
                "replay": replay,
                "recovery": recovered,
                "native_witness": witness,
                "reference": independent,
                "outcome": independent["outcome"],
                "original_crash_unchanged": hashlib.sha256(crash.read_bytes()).hexdigest()
                == write["image_sha256"],
            }
        )
        if not case["original_crash_unchanged"]:
            case["outcome"] = "failed"
        case["recovered_image_companion"] = archive_image(Path(recovered["image_path"]), images)
    store = Store(state_root())
    raw = []
    paths = (
        sorted(images.glob("*.gz"))
        + sorted(directory.glob("write_*/write/uart.log"))
        + sorted(directory.glob("write_*/recovery/uart.log"))
        + [fixture_dir / "tree/workload.py"]
    )
    for path in paths:
        body = path.read_bytes()
        if len(body) > 32 * 1024 * 1024:
            raise ValueError("storage companion exceeds fixed artifact budget")
        artifact = store.publish(
            {
                "schema_version": "active-computeference.native-bytes.v1",
                "encoding": "base64",
                "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
                "payload": base64.b64encode(body).decode(),
            }
        )
        raw.append(
            {
                "sha256": artifact,
                "role": "storage-"
                + (
                    "raw-uart"
                    if path.name == "uart.log"
                    else "generated-workload"
                    if path.suffix == ".py"
                    else "reconstructible-filesystem-image"
                ),
            }
        )
    return {
        "outcome": "passed"
        if len(cases) == len(schedule) and all(x.get("outcome") == "passed" for x in cases)
        else "failed",
        "configuration": config,
        "cases": cases,
        "fixture": fixture,
        "creation": creation,
        "evidence_references": {"schema_version": "1.0.0", "artifacts": raw, "files": []},
        "capabilities": [
            "H12:disposable-ext4",
            "H12:namespace-content-checks",
            "H12:bounded-crash",
            "H12:recovery",
        ],
        "composition": [
            "storage:runtime",
            "storage:syscall",
            "storage:ext4",
            "storage:block-device",
            "storage:crash",
            "storage:recovered-state",
        ],
        "limitations": [
            "Distinct fixed sizes/patterns and crash cuts use an inner TCG Virtio raw/writeback device. Crash is QEMU process SIGKILL, never outer VM or physical power loss. Incomplete chains have explicit allowed recovery nondeterminism."
        ],
    }
