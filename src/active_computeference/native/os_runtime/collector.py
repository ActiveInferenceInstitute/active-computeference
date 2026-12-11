"""VM-only independent layer collectors with retained native outputs."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from active_computeference.lab import is_guest
from active_computeference.native.os_runtime import contracts, inner
from active_computeference.paths import project_root
from active_computeference.provenance import source_identity
from active_computeference.stack.harness import target_fingerprint


def complete(result: dict, accepted=(0,)) -> bool:
    return (
        result.get("returncode") in accepted
        and result.get("termination_reason") is None
        and result.get("output_truncated") is False
        and result.get("executable_unchanged") is True
    )


def _selected(profile: str) -> list[str]:
    return json.loads((project_root() / "profiles/selected_capabilities.json").read_text())["profiles"][
        profile
    ]


def _fixture(directory: Path, profile_id: str = "H11") -> dict:
    assets = project_root() / "lab/native-assets/os-runtime"
    key = hashlib.sha256(
        "".join(
            inner.sha(p) for p in (assets / "os_matrix.c", assets / "init", Path(inner.__file__))
        ).encode()
        + (b"nvme" if profile_id == "H13" else b"os")
    ).hexdigest()
    root = Path.home() / ".local/share/computeference/os-runtime-v4/fixtures" / key
    manifest = root / "manifest.json"
    if manifest.is_file():
        value = json.loads(manifest.read_text())
        if (
            value["workload_source_sha256"] != inner.sha(assets / "os_matrix.c")
            or value["init_source_sha256"] != inner.sha(assets / "init")
            or value["builder_source_sha256"] != inner.sha(Path(inner.__file__))
        ):
            raise ValueError("preserving stale fixture; create a new campaign directory")
        return value
    return inner.build(root, nvme=profile_id == "H13")


def _ltp(directory: Path, run: Callable, group: str) -> dict:
    from .ltp import GROUP_CASES, provision_ltp

    installation = provision_ltp(jobs=2)
    if installation["outcome"] != "passed":
        return {
            "outcome": "unavailable",
            "installation": installation,
            "cases": [],
            "reason": "exact pinned standalone LTP build unavailable",
        }
    revision = installation["recipe"]["source"]["revision"]
    root = Path(installation["source_directory"])
    # Independent upstream tests cover errno, EOF/count, descriptor close,
    # directed signal handling and process termination/status.
    cases = GROUP_CASES
    records = []
    for name in cases[group]:
        binary = root / "testcases/kernel/syscalls" / name
        if not binary.is_file():
            records.append(
                {"case_id": name, "outcome": "unavailable", "reason": "exact upstream test binary absent"}
            )
            continue
        root_reference = None
        if name == "kill/kill05":
            from .root_reference import BINARY_SHA256, execute

            fixed = execute(run)
            result, root_reference = fixed["execution"], fixed["root_reference"]
            actual_binary_sha256 = BINARY_SHA256
        else:
            result = run([str(binary)], timeout=20)
            actual_binary_sha256 = inner.sha(binary)
        counts = {
            name: int(value)
            for name, value in re.findall(
                r"^(passed|failed|broken|skipped|warnings)\s+([0-9]+)$",
                result.get("stdout", "") + result.get("stderr", ""),
                re.M,
            )
        }
        records.append(
            {
                "case_id": name,
                "execution": result,
                "summary": counts,
                "binary_sha256": actual_binary_sha256,
                "build_source_binary_sha256": inner.sha(binary),
                "root_reference": root_reference,
                "upstream_revision": revision,
                "outcome": "passed"
                if complete(result)
                and (root_reference is None or root_reference["validation"]["outcome"] == "passed")
                and counts.get("failed", 0) == 0
                and counts.get("broken", 0) == 0
                and (counts.get("passed", 0) > 0 or "TPASS" in result.get("stdout", ""))
                else "unsupported"
                if result.get("returncode") == 32
                else "failed",
            }
        )
    return {
        "cases": records,
        "installation": installation,
        "outcome": "passed" if records and all(x["outcome"] == "passed" for x in records) else "failed",
        "reference_role": "unmodified independent upstream Linux Test Project expected-return/status checks, separate from project C collector",
    }


def _os(profile_id: str, directory: Path, run: Callable, group: str) -> dict:
    if profile_id == "H09":
        fixture = inner.compile_matrix(directory / "matrix")
        result = run([fixture["binary"], profile_id, group], timeout=30)
    else:
        fixture = _fixture(directory, profile_id)
        result = inner.execute(fixture, profile_id, directory / "inner", group=group)
    text = result.get("stdout", "").replace("\r\n", "\n")
    rows = contracts.parse_rows(text, profile_id)
    oracle = contracts.check_rows(profile_id, rows, group)
    extra = {}
    if profile_id in {"H09", "H10"}:
        from .blocked_reference import assess

        extra["blocked_handshake"] = assess(text, profile_id)
    if profile_id == "H09":
        from .blocked_reference import assess_release

        extra["release_handshake"] = assess_release(text)
        extra["ltp"] = _ltp(directory, run, group)
    elif profile_id == "H10":
        extra["trace"] = contracts.trace_observations(text)
        untraced = inner.execute(
            fixture, profile_id, directory / "untraced-control", group=group, tracing=False
        )
        untraced_rows = contracts.parse_rows(untraced.get("stdout", ""), profile_id)
        control_oracle = contracts.check_rows(profile_id, untraced_rows, group)
        extra["untraced_control"] = {
            "outcome": "passed" if complete(untraced) and control_oracle["outcome"] == "passed" else "failed",
            "execution": untraced,
            "observations": untraced_rows,
            "reference": control_oracle,
            "method": "fresh inner guest, identical workload, ftrace disabled; raw same-clock duration samples retained without invented correction or causal speedup claim",
        }
    if profile_id in {"H09", "H11", "H14"}:
        extra["projection"] = _projection(text, profile_id, group)
    good = (
        complete(result)
        and (profile_id == "H09" or "AC_OS_DONE=1" in text and "AC_OS_EXIT=0" in text)
        and oracle["outcome"] == "passed"
        and all(x["outcome"] in {"passed", "completed"} for x in extra.values())
    )
    return {
        "outcome": "passed" if good else "failed",
        "observations": rows,
        "reference": oracle,
        "executions": [result],
        "additional": extra,
        "fixture": {key: value for key, value in fixture.items() if key != "base"},
        "clock_domain": "outer-Linux-boot" if profile_id == "H09" else "fresh-inner-Linux-boot",
        "limitations": [
            "Exact bounded virtual Linux cases; no physical TLB, scheduler tail or all Linux ABI claim."
        ],
    }


def _projection(text: str, profile: str, group: str) -> dict:
    try:
        return contracts.projection_observations(text, profile, group)
    except (ValueError, TypeError, KeyError) as error:
        return {
            "outcome": "failed",
            "reason": "native receipt schema/reference admission: " + str(error),
            "trials": [],
            "native_raw_retained": "executions[0].stdout",
        }


def _nvme(directory: Path, run: Callable, group: str) -> dict:
    fixture = _fixture(directory, "H13")
    disk = directory / "nvme.raw"
    with disk.open("xb") as stream:
        stream.truncate(64 * 1024 * 1024)
    before = inner.sha(disk)
    jobs = {"fit": 1, "validation": 3, "heldout": 5}[group]
    result = inner.execute(fixture, "H13", directory / "inner", disk=disk, jobs=jobs, group=group)
    text = result.get("stdout", "").replace("\r\n", "\n")
    records = {}
    diagnostics = {}
    for name, begin, end in (
        ("verify", "AC_FIO_BEGIN", "AC_FIO_END"),
        ("error", "AC_FIO_ERROR_BEGIN", "AC_FIO_ERROR_END"),
    ):
        match = re.search(begin + r"\n(.*?)\n" + end, text, re.S)
        try:
            parsed = contracts.fio_document(match[1]) if match else None
            records[name] = parsed["document"] if parsed else None
            diagnostics[name] = parsed["diagnostics"] if parsed else []
        except ValueError:
            records[name] = None
    verify = records.get("verify") or {}
    errors = records.get("error") or {}
    write_jobs = verify.get("jobs", [])
    error_jobs = errors.get("jobs", [])
    identity = re.search(r"AC_NVME_ID_BEGIN\n(.*?)AC_NVME_ID_END", text, re.S)
    stat = re.search(r"AC_BLOCK_STAT=([^\n]+)", text)
    block_stat = [int(x) for x in stat[1].split()] if stat and re.fullmatch(r"[ 0-9]+", stat[1]) else None
    command_rows = contracts.parse_rows(text, "H13")
    command_values = {row["case_id"]: row["value"] for row in command_rows}
    projection = _projection(text, "H13", group)
    rejected = re.search(r"AC_FIO_ERROR_EXIT=([0-9]+)", text)
    # Fio verifies independently generated CRC payloads. A separate exact
    # Linux block-accounting observation establishes actual completed I/O;
    # A distinct deliberately unaligned direct read must fail with Linux EINVAL.
    # Device error behavior is independently witnessed by real NVMe ioctls above.
    valid = (
        complete(result)
        and "AC_OS_DONE=1" in text
        and "AC_FIO_EXIT=0" in text
        and identity is not None
        and "AC-CALIBRATION-V4" in identity[1]
        and write_jobs
        and all(
            x.get("error") == 0 and x.get("write", {}).get("io_bytes", 0) >= 8 * 1024 * 1024
            for x in write_jobs
        )
        and error_jobs
        and rejected is not None
        and int(rejected[1]) != 0
        and all(x.get("error") == 22 for x in error_jobs)
        and all(x.get("read", {}).get("io_bytes", 0) == 0 for x in error_jobs)
        and block_stat is not None
        and len(block_stat) >= 17
        and block_stat[4] > 0
        and block_stat[15] > 0
        and command_values.get("invalid-admin-status") in (1, 16385)
        and command_values.get("invalid-admin-errno") == 0
        and command_values.get("flush-command-status") == 0
        and command_values.get("flush-command-errno") == 0
        and projection["outcome"] == "completed"
    )
    return {
        "outcome": "passed" if valid else "failed",
        "executions": [result],
        "observations": records,
        "fio_diagnostics": diagnostics,
        "native_commands": command_rows,
        "projection": projection,
        "fio_misaligned_direct_read": {
            "returncode": int(rejected[1]) if rejected else None,
            "role": "unaligned direct read offset1 must return Linux EINVAL22; separate from NVMe completion errors",
        },
        "native_identity": identity[1] if identity else None,
        "block_stat": block_stat,
        "configuration": {
            "numjobs": jobs,
            "iodepth": 4,
            "bytes_per_job": 8 * 1024 * 1024,
            "disk_bytes": disk.stat().st_size,
            "cache": "QEMU raw writeback; Linux fio direct I/O, CRC32C verification, fsync_on_close",
        },
        "disk_before_sha256": before,
        "disk_after_sha256": inner.sha(disk),
        "reference": {
            "role": "fio independent CRC32C data checker, Linux completed block counters and prespecified misaligned direct-I/O failure",
            "expected_error": "nonzero exit, job EINVAL22 and zero successful read bytes at unaligned offset1",
        },
        "fixture": {key: value for key, value in fixture.items() if key != "base"},
        "limitations": [
            "Virtual NVMe queue/flush/error profile; does not establish power-loss behavior or NVMe specification-wide compliance."
        ],
    }


def _language(profile_id: str, directory: Path, run: Callable, group: str) -> dict:
    from .languages import collect_language

    return collect_language(profile_id, directory, run, group)


def collect(
    profile_id: str,
    directory: Path,
    run: Callable,
    group: str,
    repetition: int = 0,
    *,
    trial_plan: dict | None = None,
) -> dict:
    """Collect one frozen fit/validation/held-out group in the dedicated VM."""
    if not is_guest():
        raise RuntimeError("native layer calibration requires dedicated VM")
    if (
        group not in contracts.GROUPS
        or profile_id not in {*contracts.EXACT, "H12", "H13", "S01", "S02", "S03"}
        or type(repetition) is not int
        or not 0 <= repetition < 4
    ):
        raise ValueError("fixed profile, group and repetition bounds required")
    plan = None
    if group == "heldout" and trial_plan is None:
        raise ValueError("reserved heldout collection requires its original pre-admitted trial plan")
    if trial_plan is not None:
        from .calibration import admit_plan

        plan = admit_plan(profile_id, group, trial_plan)
    started_at = datetime.now(timezone.utc).isoformat()
    directory = Path(directory)
    if directory.exists() and (not directory.is_dir() or any(directory.iterdir())):
        raise ValueError("native collector requires a new or empty owned directory")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    before = source_identity()
    if profile_id in contracts.EXACT:
        result = _os(profile_id, directory, run, group)
    elif profile_id == "H13":
        result = _nvme(directory, run, group)
    elif profile_id == "H12":
        from .storage import collect_storage

        result = collect_storage(directory, run, group)
    else:
        result = _language(profile_id, directory, run, group)
    result.update(
        {
            "schema_version": "1.0.0",
            "campaign_id": "os-runtime-calibration-v4",
            "collection_id": str(uuid.uuid4()),
            "profile_id": profile_id,
            "group": group,
            "repetition": repetition,
            "selected_capabilities": _selected(profile_id),
            "native_clauses": contracts.CLAUSES[profile_id],
            "source_before": before,
            "source_after": source_identity(),
            "target": target_fingerprint(),
            "qualification": "not-assessed; independent assurance admission required",
            "regression_adoption": "separate explicit review required",
        }
    )
    if result["source_before"] != result["source_after"]:
        result["outcome"] = "inconclusive"
        result["source_changed"] = True
    from active_computeference.paths import state_root
    from active_computeference.store import Store

    from .artifacts import portable_companions

    # Publication failure must not erase native observations or raw failure files.
    (directory / "raw-native-result.json").write_text(json.dumps(result, indent=2) + "\n")
    try:
        result["evidence_references"] = portable_companions(Store(state_root()), directory, result)
    except (OSError, ValueError) as error:
        result["native_outcome_before_companion_publication"] = result["outcome"]
        result["outcome"] = "inconclusive"
        result["companion_error"] = {"type": type(error).__name__, "message": str(error)}
    if plan is not None:
        from .calibration import build_batch

        (directory / "raw-native-result.json").write_text(json.dumps(result, indent=2) + "\n")
        bound = build_batch(profile_id, group, result, plan, started_at)
        references = result.get(
            "evidence_references", {"schema_version": "1.0.0", "artifacts": [], "files": []}
        )
        references["artifacts"] = references["artifacts"] + bound.pop("evidence_references")["artifacts"]
        result.update(bound)
        result["evidence_references"] = references
    (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return result
