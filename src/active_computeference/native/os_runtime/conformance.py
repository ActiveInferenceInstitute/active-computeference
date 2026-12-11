"""Pure selected-capability witnesses derived from retained native observations.

This assessor never runs a workload, infers an empirical event from a verdict,
or qualifies a profile. Source admission, artifact closure, empirical calibration
and compositions remain independent obligations of the whole-stack gate.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path

from active_computeference.native.compiler_refinement import (
    REFINEMENTS,
    classify_refinement,
    enumerate_refinement,
)
from active_computeference.stack.capabilities import required_capabilities
from active_computeference.store import digest

from . import contracts
from .languages import CSMITH_GROUP_SEED_OFFSETS, abi_reference
from .ltp import GROUP_CASES
from .official_wasm import integer, official_core_trap_matches
from .storage import CONFIGURATIONS
from .storage import oracle as storage_oracle


def _complete(value: dict | None, accepted=(0,)) -> bool:
    return bool(
        isinstance(value, dict)
        and type(value.get("returncode")) is int
        and value["returncode"] in accepted
        and value.get("termination_reason") is None
        and value.get("output_truncated") is False
        and value.get("executable_unchanged") is True
        and re.fullmatch(r"[0-9a-f]{64}", value.get("executable_sha256") or "")
    )


def _rows(raw: dict, profile: str) -> tuple[str, list[dict]]:
    executions = raw.get("executions", [])
    text = executions[0].get("stdout", "").replace("\r\n", "\n") if executions else ""
    return text, contracts.parse_rows(text, profile)


def _os(profile: str, raw: dict, emit):
    text, rows = _rows(raw, profile)
    group = raw["group"]
    expected = contracts.expected_rows(profile, group)

    def cases(capability, names, *, extra=True, role=None, blocked_state=None):
        wanted = {name: expected[name] for name in names}
        actual = {name: [row["value"] for row in rows if row["case_id"] == name] for name in names}
        from .population import yield_count

        count = yield_count(group)
        okay = all(
            len(values) == (count if name == "yield-latency-ns" else 1)
            and all(
                reference[0] <= value <= reference[1] if isinstance(reference, tuple) else value == reference
                for value in values
            )
            for name, values in actual.items()
            for reference in [wanted[name]]
        )
        observations = {"executions[0].stdout.AC_OS": actual}
        if blocked_state is not None:
            observations["executions[0].stdout.AC_BLOCKED"] = blocked_state["observed"]
            wanted = {**wanted, "blocked_state": blocked_state["reference"]}
        emit(
            capability,
            observations,
            wanted,
            okay and extra,
            role or "independent POSIX/Linux return, prepared-byte and child wait-status reference",
            "All named native fields must occur exactly once (yield once per declared trial) and equal the independent constant/range reference",
        )

    if profile == "H09":
        from .blocked_reference import assess as assess_blocked
        from .blocked_reference import assess_release

        blocked = assess_blocked(text, profile)
        release = assess_release(text)
        fixture, target = raw.get("fixture", {}), raw.get("target", {})
        libc = {k: v for k, v in fixture.get("compiler_input_files", {}).items() if k.endswith("/libc.a")}
        emit(
            "named-linux-libc-abi",
            {"target": target, "fixture.compiler_input_files.libc.a": libc},
            {
                "os": "Linux",
                "architecture": "aarch64",
                "abi": "LP64 static glibc, exact archive/header closure",
            },
            target.get("os") == "Linux"
            and target.get("architecture") == "aarch64"
            and bool(target.get("kernel"))
            and len(libc) == 1
            and all(re.fullmatch(r"[0-9a-f]{64}", value) for value in libc.values()),
            "Linux AArch64 LP64 ABI and independently retained compiler header/static libc archive identities",
            "The named actual outer Linux target and exact static libc/header closure must be retained",
        )
        ltp = raw.get("additional", {}).get("ltp", {}).get("cases", [])
        ltp_values = []
        for case in ltp:
            result = case.get("execution", {})
            output = result.get("stdout", "") + result.get("stderr", "")
            summary = dict(re.findall(r"^(passed|failed|broken)\s+([0-9]+)$", output, re.M))
            passed = int(summary.get("passed", "0")) > 0 or "TPASS" in output
            root = None
            if case.get("case_id") == "kill/kill05":
                from .root_reference import BINARY_SHA256, assess

                root = assess(
                    case.get("root_reference") or {},
                    kernel=raw.get("target", {}).get("kernel"),
                    boot_id=raw.get("batch", {}).get("boot_id"),
                )
                passed = passed and root["outcome"] == "passed" and case.get("binary_sha256") == BINARY_SHA256
            ltp_values.append(
                {
                    "case_id": case.get("case_id"),
                    "summary": summary,
                    "native_complete": _complete(result),
                    "positive_assertion_present": passed,
                    "fixed_root_reference": root,
                }
            )
        emit(
            "ltp-cases",
            {"additional.ltp.cases": ltp_values},
            {"case_count": 5 if group == "fit" else 4, "failed": 0, "broken": 0},
            len(ltp_values) == (5 if group == "fit" else 4)
            and {v["case_id"] for v in ltp_values} == set(GROUP_CASES[group])
            and all(
                v["native_complete"]
                and v["positive_assertion_present"]
                and int(v["summary"].get("failed", "0")) == 0
                and int(v["summary"].get("broken", "0")) == 0
                for v in ltp_values
            ),
            "unaltered pinned upstream Linux Test Project expected-return/status assertions",
            "Each selected independent LTP binary must execute completely with positive assertion witnesses and no failed/broken summary",
        )
        cases("errno", ["badfd-return", "badfd-errno", "pipe-eof"])
        cases(
            "signals",
            ["signal-count", "blocked-read-address-receipt-bytes", "signal-interrupt-blocked-read"],
            extra=blocked["outcome"] == "passed",
            role="Linux directed-signal/EINTR return contract plus independent exact owned read syscall/status/wchan admission before signal delivery",
            blocked_state=blocked,
        )
        cases(
            "blocking",
            [
                "blocking-before-write",
                "parent-release-count",
                "child-consumed-count",
                "blocking-release-count",
                "blocking-release-byte",
            ],
            extra=release["outcome"] == "passed",
            blocked_state=release,
        )
        cases("descriptors", ["descriptor-reused", "pipe-read-count", "pipe-read-byte", "pipe-eof"])
        cases("process-lifecycle", ["wait-exit-status"])
    elif profile == "H10":
        from .blocked_reference import assess as assess_blocked

        blocked = assess_blocked(text, profile)
        cases("guest-scheduler", ["scheduler-policy"])
        cases(
            "futexes",
            [name for name in expected if name.startswith("futex-")],
            extra=blocked["outcome"] == "passed",
            role="Linux futex return/errno contract plus independent exact owned queued futex syscall/status/wchan admission before wake",
            blocked_state=blocked,
        )
        cases("timers", [name for name in expected if name.startswith("timerfd-")])
        trace = contracts.trace_observations(text)
        emit(
            "ftrace-observations",
            trace,
            {"sched_switch_events_min": 1, "workload_events_min": 1},
            trace.get("sched_switch_events", 0) > 0 and trace.get("workload_events", 0) > 0,
            "independent parser of raw kernel sched_switch events",
            "Raw ftrace must contain scheduler transitions involving the actual os-matrix workload",
        )
        emit(
            "trace-loss-accounting",
            trace.get("per_cpu", []),
            {
                "recorded_loss": 0,
                "required_per_cpu": ["entries", "overrun", "commit overrun", "dropped events"],
            },
            trace.get("recorded_loss") == 0 and bool(trace.get("per_cpu")),
            "Linux per-CPU ftrace ring-buffer loss counters, separate from event count",
            "Every admitted CPU loss counter must be observed and report zero loss",
        )
        control = raw.get("additional", {}).get("untraced_control", {})
        control_check = contracts.check_rows(profile, control.get("observations", []), group)
        cases(
            "workload-conditioned-latency",
            ["yield-latency-ns"],
            extra=_complete(control.get("execution")) and not control_check["violations"],
            role="native CLOCK_MONOTONIC yield brackets and independent range/count oracle, paired tracing-disabled fresh guest control",
        )
    elif profile == "H11":
        cases("protection", ["mprotect-return", "protection-write-signal"])
        cases("mapping", ["mprotect-return", "shared-alias-byte"])
        cases("page-faults", ["minor-fault-delta"])
        cases("copy-on-write", ["cow-child", "cow-parent-byte"])
        cases("aliases", ["shared-alias-byte"])
        cases(
            "observable-tlb-revocation",
            ["revocation-return", "revoked-read-signal"],
            role="observable post-mprotect(PROT_NONE) child SIGSEGV; no internal TLB or physical revocation claim",
        )
    elif profile == "H14":
        cases("linux-capabilities", ["capability-drop-dac"])
        cases("namespaces", ["uts-namespace-isolation", "pid-namespace-init"])
        cases("access-control-policies", ["dac-denial", "owner-allow-bytes"])
        projection = contracts.projection_observations(text, profile, group)
        trials = projection.get("trials", [])
        emit(
            "negative-tests",
            {"executions[0].stdout.AC_POLICY": [t["native"] for t in trials]},
            {"trials": 128, "open_return": -1, "errno": 13, "receipt_bytes": 16, "child_status": 0},
            len(trials) == 128
            and all(
                t["native"].get("open_return") == -1
                and t["native"].get("errno") == 13
                and t["native"].get("receipt_bytes") == 16
                and t["native"].get("child_status") == 0
                for t in trials
            ),
            "independent prepared mode000 resource, unprivileged UID and Linux EACCES contract",
            "All forbidden opens retain actual return/errno and complete causal child receipts",
        )


def _nvme(raw: dict, emit):
    text, rows = _rows(raw, "H13")
    fields = {r["case_id"]: r["value"] for r in rows}
    identity = raw.get("native_identity") or ""
    execution = (raw.get("executions") or [{}])[0]
    argv = execution.get("argv", [])
    emit(
        "virtual-block-nvme",
        {
            "native_identity": identity,
            "qemu_argv": argv,
            "fixture.kernel_sha256": raw.get("fixture", {}).get("kernel_sha256"),
        },
        {"serial": "AC-CALIBRATION-V4", "device": "nvme", "disk_bytes": 67108864},
        "AC-CALIBRATION-V4" in identity
        and any("nvme," in arg for arg in argv)
        and raw.get("configuration", {}).get("disk_bytes") == 67108864,
        "independent QEMU machine/device launch identity plus Linux observed controller sysfs identity",
        "Actual guest serial and declared NVMe QEMU device/backing size must agree",
    )
    match = re.search(r"AC_FIO_BEGIN\n(.*?)\nAC_FIO_END", text, re.S)
    jobs = contracts.fio_document(match[1])["document"]["jobs"] if match else []
    emit(
        "fio-verification",
        jobs,
        {"error": 0, "write.io_bytes": 8388608, "read.io_bytes": 8388608, "verify": "crc32c"},
        bool(jobs)
        and "AC_FIO_EXIT=0" in text
        and all(
            j.get("error") == 0
            and j.get("write", {}).get("io_bytes", 0) >= 8388608
            and j.get("read", {}).get("io_bytes", 0) >= 8388608
            and j.get("job options", {}).get("verify") == "crc32c"
            for j in jobs
        ),
        "independent fio per-block CRC32C verification",
        "Every actual write job must complete and independently reread/verify its prepared CRC payload",
    )
    match = re.search(r"AC_BLOCK_STAT=([ 0-9]+)", text)
    counters = [int(x) for x in match[1].split()] if match else []
    emit(
        "queue-accounting",
        {
            "native_block_stat": counters,
            "fio_queues": [j.get("iodepth_level") for j in jobs],
            "configuration": raw.get("configuration"),
        },
        {"completed_writes_min": 1, "requested_iodepth": 4},
        len(counters) >= 17
        and counters[4] > 0
        and all(j.get("iodepth_level") for j in jobs)
        and raw.get("configuration", {}).get("iodepth") == 4,
        "Linux independently observed completed block counters and actual fio depth distribution",
        "Retain actual depth distribution and completed writes; requested depth alone never proves achieved parallelism",
    )
    emit(
        "flush",
        {"command_fields": fields, "block_stat": counters},
        {"flush_status": 0, "flush_errno": 0, "completed_flushes_min": 1},
        fields.get("flush-command-status") == 0
        and fields.get("flush-command-errno") == 0
        and len(counters) >= 17
        and counters[15] > 0,
        "Linux NVMe ioctl completion and independent block flush counter",
        "Actual flush command and completed flush accounting must both be present",
    )
    emit(
        "error-behavior",
        fields,
        {"invalid_opcode_status": [1, 16385], "invalid_opcode_errno": 0},
        fields.get("invalid-admin-status") in (1, 16385) and fields.get("invalid-admin-errno") == 0,
        "NVMe InvalidOpcode completion status with optional DNR bit; Linux ioctl status convention",
        "Invalid opcode must retain exact native completion and meaningful errno separately",
    )
    emit(
        "backing-cache-identity",
        {
            "native_identity": identity,
            "qemu_argv": argv,
            "disk_before_sha256": raw.get("disk_before_sha256"),
            "disk_after_sha256": raw.get("disk_after_sha256"),
        },
        {"cache": "writeback", "observed_cache": "write back"},
        "write back" in identity
        and any("cache=writeback" in arg and "format=raw" in arg for arg in argv)
        and bool(raw.get("disk_before_sha256"))
        and bool(raw.get("disk_after_sha256")),
        "independent source-bound QEMU backing configuration and Linux observed write-cache identity",
        "Both host-facing raw/writeback launch and guest-facing write-cache identity must be retained",
    )


def _storage(raw: dict, emit):
    config = CONFIGURATIONS[raw["group"]]
    cases = raw.get("cases", [])
    expected = Counter(
        {"write_durable": config["fresh_crash_pairs"], "write_early_ack": config["fresh_crash_pairs"]}
    )
    complete = Counter(c.get("phase") for c in cases) == expected
    fresh = len({c.get("request_id") for c in cases}) == len(cases)
    checks = [
        storage_oracle(
            config,
            c.get("phase") == "write_durable",
            c.get("native_witness", {}),
            c.get("replay", {}),
            c.get("recovery", {}).get("recovery"),
        )
        for c in cases
    ]
    emit(
        "disposable-ext4",
        {
            "creation": raw.get("creation"),
            "cases.write.image_sha256": [c.get("write", {}).get("image_sha256") for c in cases],
        },
        {"fs": "ext4", "distinct_request_count": len(cases)},
        complete
        and fresh
        and _complete(raw.get("creation"))
        and "ext4" in raw.get("creation", {}).get("argv", []),
        "actual mke2fs launch and per-case fresh disposable-image/request custody",
        "The declared matrix must use ext4 disposable images and unique crash request identities",
    )
    emit(
        "namespace-content-checks",
        {
            "cases": [
                {"replay": c.get("replay"), "recovery": c.get("recovery", {}).get("recovery")} for c in cases
            ]
        },
        {"payload_bytes": config["payload_bytes"], "oracle": checks},
        complete and all(not c["violations"] for c in checks),
        "independent exact generated bytes, e2fsck/debugfs image replay and separate fresh Linux recovery",
        "Independent namespace/payload observations must satisfy each admitted durable or explicitly nondeterministic early-ACK contract",
    )
    emit(
        "bounded-crash",
        {"cases.write": [c.get("write") for c in cases]},
        {"actual_sigkill": True, "image_unchanged_after_oracles": True},
        complete
        and fresh
        and all(
            c.get("write", {}).get("actual_sigkill") is True and c.get("original_crash_unchanged") is True
            for c in cases
        ),
        "owned inner-QEMU process termination receipt and independently rehashed original crash image",
        "Every isolated crash must be actual and bounded; recovery may not alter the original retained image",
    )
    emit(
        "recovery",
        {"independent_checks": checks},
        {"case_count": sum(expected.values()), "violations": []},
        complete and all(not c["violations"] for c in checks),
        "separate userspace journal replay and fresh Linux recovery, exact-byte oracle",
        "Every fresh crash must have both independent recovery routes with matching exact recovered contents or admitted absence",
    )


CSMITH_COMPILER_CASES = {
    (compiler, optimization) for compiler in ("clang", "gcc") for optimization in ("-O0", "-O2")
}


def _csmith_rows(rows):
    result = {(row["compiler"], row["optimization"]): row["receipt"] for row in rows}
    if len(rows) != len(CSMITH_COMPILER_CASES) or result.keys() != CSMITH_COMPILER_CASES:
        raise ValueError("one retained receipt per GCC/Clang optimization case required")
    return result


def _csmith_stimuli_match(csmith, group):
    trials = csmith.get("trials", [])
    if len(trials) != 3 or any(type(trial.get("seed")) is not int for trial in trials):
        return False
    if {trial["seed"] for trial in trials} != {1, 2, 3}:
        return False
    source_digests, binaries = set(), set()
    for trial in trials:
        generator = trial["generator"]
        argv = generator["argv"]
        source = hashlib.sha256(generator["stdout"].encode()).hexdigest()
        seed = str(CSMITH_GROUP_SEED_OFFSETS[group] + trial["seed"])
        if (
            not _complete(generator)
            or argv.count("--seed") != 1
            or argv[argv.index("--seed") + 1 : argv.index("--seed") + 2] != [seed]
            or source != trial["source_sha256"]
            or source in source_digests
        ):
            return False
        source_digests.add(source)
        builds = _csmith_rows(trial["builds"])
        executions = _csmith_rows(trial["executions"])
        checksums = set()
        for (compiler, optimization), build in builds.items():
            execution = executions[compiler, optimization]
            command = build["argv"]
            binary = command[-1]
            checksum = execution["stdout"].strip()
            if (
                not _complete(build)
                or not _complete(execution)
                or Path(command[0]).name != compiler
                or optimization not in command
                or command[-2] != "-o"
                or execution["argv"] != [binary]
                or binary in binaries
                or re.fullmatch(r"checksum = [0-9A-Fa-f]+", checksum) is None
            ):
                return False
            binaries.add(binary)
            checksums.add(checksum)
        if len(checksums) != 1:
            return False
    return csmith.get("runtime_headers", {}).get("unchanged") is True


def _languages(profile: str, raw: dict, emit):
    if profile == "S01":
        families = raw.get("families", {})
        abi = families.get("abi", {})
        from .population import CONTEXTS, abi_seeds

        wanted = {
            context: [
                {"seed_index": i, "uint64": str(abi_reference(s)[0]), "uint32": str(abi_reference(s)[1])}
                for i, s in enumerate(abi_seeds(raw["group"], context))
            ]
            for context in CONTEXTS[profile]
        }
        trials = abi.get("trials", [])
        good = (
            len(trials) == 8
            and [t.get("model_context") for t in trials] == list(CONTEXTS[profile])
            and all(
                t.get("observed") == wanted[t["model_context"]]
                and all(_complete(e) for e in t.get("executions", []))
                and len(t.get("executions", [])) == 3
                for t in trials
            )
        )
        for capability in ("defined-behavior-c-abi", "compiler-differentials"):
            emit(
                capability,
                {"families.abi.trials": trials},
                wanted,
                good,
                "independent unbounded-integer modulo64/modulo32 oracle for aggregate C return across separate GCC/Clang translation units",
                "All 8 caller/callee/optimization contexts must match all48 distinct independently evaluated aggregate-return invocations",
            )
        csmith = families.get("csmith", {})
        generated = csmith.get("trials", [])
        try:
            complete = _csmith_stimuli_match(csmith, raw["group"])
        except (KeyError, ValueError, TypeError, IndexError, AttributeError):
            complete = False
        emit(
            "csmith-stimuli",
            {"families.csmith.trials": generated},
            {"generator_count": 3, "compiler_checksums_each": 4},
            complete,
            "pinned independent Csmith generator/runtime and GCC/Clang O0/O2 differential checksums; shared bugs remain possible",
            "Three complete generated source programs and all four actual checksum executions must agree, without claiming independent semantic proof",
        )
        refinements = families.get("alive2", {}).get("trials", [])
        checks = []
        for trial in refinements:
            reference = enumerate_refinement(trial["workload"])
            observed = classify_refinement(trial.get("native_execution", {}))
            checks.append(
                {
                    "workload": trial["workload"],
                    "observed": observed,
                    "reference": reference,
                    "matches": observed
                    == ("proved" if reference["equivalent_for_defined_inputs"] else "refuted"),
                }
            )
        emit(
            "bounded-alive2",
            checks,
            {"proofs": 4, "refutations": 2, "enumerated_inputs_each": 256},
            len(checks) == 6
            and {c["workload"] for c in checks} == {item[0] for item in REFINEMENTS}
            and all(c["matches"] for c in checks)
            and _complete(families.get("alive2", {}).get("version"))
            and all(_complete(t.get("native_execution")) for t in refinements),
            "independent exhaustive256-value defined-i8 reference versus actual Alive2 solver proof/refutation text",
            "All six fixed refinements must match exhaustive reference semantics; poison/undef remain excluded",
        )
    elif profile == "S02":
        version = raw.get("version", {})
        trials = raw.get("trials", [])
        emit(
            "openjdk25",
            {"version": version, "build": raw.get("build")},
            {"major": 25},
            _complete(version)
            and bool(re.search(r'version "25(?:\.|\")', version.get("stderr", "")))
            and _complete(raw.get("build")),
            "actual Java runtime version plus exact compiler executable/source identities",
            "The real selected OpenJDK25 runtime and build must execute without fallback",
        )
        recorded = [t for t in trials if t.get("instrumented") is True]
        for capability, field in (
            ("gc-workloads", "gc_pauses"),
            ("jit-workloads", "compilations"),
            ("jfr", "gc_pauses"),
        ):
            emit(
                capability,
                {
                    "recorded_trials": [
                        {
                            "case_id": t.get("case_id"),
                            "jfr": t.get("jfr"),
                            "raw_jfr": t.get("raw_jfr"),
                            "attribution": t.get("jfr_measurement_attribution"),
                        }
                        for t in recorded
                    ]
                },
                {"fresh_recorded_regimes": 2, "required_events": field, "data_loss": 0},
                len(recorded) == 2
                and all(
                    _complete(t.get("execution"))
                    and _complete(t.get("export_execution"))
                    and t.get("jfr", {}).get(field)
                    and t.get("raw_jfr", {}).get("bytes", 0) > 0
                    and t.get("jfr_measurement_attribution", {}).get("measurement_gc_pauses")
                    and not t.get("jfr_measurement_attribution", {}).get("data_loss_events")
                    and isinstance(t.get("jfr_measurement_attribution", {}).get("data_loss_events"), list)
                    for t in recorded
                ),
                "actual OpenJDK JFR recording with independent JSON event reader and exact checksum reference",
                "Each selected GC/heap regime must retain actual event-bearing JFR and complete loss-free measurement attribution",
            )
        emit(
            "fresh-process-repeats",
            {
                "trials.executions": [t.get("execution") for t in trials],
                "regimes": [[t.get("collector"), t.get("heap"), t.get("instrumented")] for t in trials],
            },
            {"fresh_processes": 4, "regimes": ["G1/32m", "Serial/64m"], "instrumented": [False, True]},
            len(trials) == 4
            and len({(t.get("collector"), t.get("heap"), t.get("instrumented")) for t in trials}) == 4
            and all(_complete(t.get("execution")) for t in trials),
            "distinct actual subprocess launch receipts for recording-on/off paired workloads",
            "Each pair must execute in separate bounded native processes with explicit GC/heap and recording flags",
        )
        checks = []
        for trial in trials:
            phases = trial.get("phases", [])
            count = trial.get("work_iterations", 0)
            checksum = str(count * 10000 * 9999 // 2)
            checks.append(
                len(phases) == 3
                and [p.get("phase") for p in phases] == ["warmup", "measurement", "measurement"]
                and all(
                    p.get("checksum") == checksum and int(p["end_ns"]) >= int(p["begin_ns"]) for p in phases
                )
            )
        emit(
            "warmup-accounting",
            {"trials.phases": [t.get("phases") for t in trials]},
            {"phases": ["warmup", "measurement", "measurement"], "checksum": "independent arithmetic series"},
            len(checks) == 4 and all(checks),
            "exact arithmetic-series oracle and actual separate nanoTime/JFR phase boundaries",
            "Warmup and measurement remain separate and every actual phase returns the exact independent checksum; no cross-clock subtraction",
        )
    else:
        core, wasi = raw.get("core", {}), raw.get("wasi", {})
        trials = core.get("trials", [])
        checks = []
        for trial in trials:
            reference, result = trial.get("reference", {}), trial.get("execution", {})
            if reference.get("kind") == "value":
                output = result.get("stdout", "").strip()
                passed = (
                    _complete(result)
                    and re.fullmatch(r"-?[0-9]+", output) is not None
                    and str(integer(output)) == reference.get("int32")
                )
            else:
                passed = (
                    reference.get("kind") == "trap"
                    and _complete(result, (134,))
                    and official_core_trap_matches(result, reference.get("message"))
                )
            checks.append(passed)
        for capability in ("admitted-core-features", "official-tests"):
            emit(
                capability,
                {
                    "core.trials": trials,
                    "source_pin": core.get("source_pin"),
                    "source_file_sha256": core.get("source_file_sha256"),
                },
                {"source": "unaltered pinned i32.wast expected values/traps", "unadmitted_assertions": []},
                bool(trials)
                and all(checks)
                and not core.get("unadmitted")
                and bool(core.get("source_file_sha256")),
                "independent pinned official WebAssembly Core expected-result/trap assertions",
                "Every selected official assertion must execute with exact result/trap; unsupported syntax cannot be silently skipped",
            )
        host = wasi.get("trials", [])
        emit(
            "separate-wasi-host-profile",
            {"wasi.trials": host, "source_pin": wasi.get("source_pin"), "admission": wasi.get("admission")},
            {"official_Preview1_binaries": 9, "returncode": 0, "preopens": [], "network": []},
            len(host) == 9
            and any(
                "fd_write-to-stdout" in t.get("case_id", "")
                and t.get("reference", {}).get("stdout") == "hello"
                and bool(t.get("reference", {}).get("configuration_source_sha256"))
                for t in host
            )
            and all(
                _complete(t.get("execution"))
                and bool(t.get("binary_sha256"))
                and all(
                    t.get("execution", {}).get(name) == t["reference"][name]
                    for name in ("stdout", "stderr")
                    if t.get("reference", {}).get(name) is not None
                )
                for t in host
            ),
            "separately pinned official Preview1 binary self-checks; no Core assertions discharge host obligations",
            "All nine selected no-preopen host tests must run completely and retain exact binary identities",
        )
        traps = [
            (t, good)
            for t, good in zip(trials, checks, strict=True)
            if t.get("reference", {}).get("kind") == "trap"
        ]
        emit(
            "trap-checks",
            {"core.trap_trials": [t for t, _ in traps]},
            {"integer_divide_by_zero_or_overflow": "attributed Wasmtime trap, exit134"},
            bool(traps) and all(good for _, good in traps),
            "official expected Core trap messages against actual Wasmtime native stderr and termination",
            "At least one actual expected trap must occur; arbitrary subprocess failure is never a trap",
        )


def assess_native(profile: str, raw: dict) -> dict:
    """Expose exact observed/reference predicates for every required capability."""
    supported = set(contracts.EXACT) | {"H12", "H13", "S01", "S02", "S03"}
    if profile not in supported:
        raise ValueError("selected OS/runtime profile required")
    required = required_capabilities(profile)
    witnesses, reasons = {}, []

    def emit(name, observed, reference, passed, role, predicate):
        capability = profile + ":" + name
        if capability not in required or capability in witnesses:
            raise ValueError("unexpected or duplicate native capability witness")
        witnesses[capability] = {
            "outcome": "passed" if passed else "failed",
            "observed": observed,
            "reference": reference,
            "predicate": predicate,
            "independent_reference_role": role,
            "source_clauses": contracts.CLAUSES[profile],
            "reasons": []
            if passed
            else [
                "required actual observations are absent, incomplete, or differ from the independent reference"
            ],
        }

    if raw.get("profile_id") != profile or raw.get("group") not in contracts.GROUPS:
        reasons.append("native profile/group identity is absent or differs")
    elif raw.get("source_before") != raw.get("source_after") or not raw.get("source_before", {}).get(
        "sha256"
    ):
        reasons.append("actual native source identity is absent or changed")
    else:
        try:
            if profile in contracts.EXACT:
                _os(profile, raw, emit)
            elif profile == "H13":
                _nvme(raw, emit)
            elif profile == "H12":
                _storage(raw, emit)
            else:
                _languages(profile, raw, emit)
        except (ValueError, TypeError, KeyError, IndexError) as error:
            reasons.append("native observation schema/reference assessment failed: " + str(error))
    if raw.get("outcome") != "passed":
        reasons.append("native collection retained an unsuccessful outcome; no relabelling performed")
    from .query_reference import CAPABILITIES
    from .query_reference import assess as assess_query

    if profile in CAPABILITIES:
        query = assess_query(profile, raw)
        for suffix in CAPABILITIES[profile]:
            capability = profile + ":" + suffix
            if capability not in witnesses:
                continue
            witness = witnesses[capability]
            witness["observed"] = {
                "selected_native_observations": witness["observed"],
                "fresh_query_reference_checks": query["checks"],
            }
            witness["reference"] = {
                "selected_reference": witness["reference"],
                "fresh_query_native_reference_failure_fraction": 0.0,
                "independent_reference_role": query["reference_role"],
            }
            if query["outcome"] != "passed":
                witness["outcome"] = "failed"
                witness["reasons"].append(
                    "fresh native per-trial independent references are missing, incomplete or disagree"
                )
        if query["outcome"] != "passed":
            reasons.append("fresh query native-reference calibration is unsuccessful")
    if profile in {*contracts.EXACT, "H13"} and not all(_complete(e) for e in raw.get("executions", [])):
        reasons.append("one or more native execution receipts is incomplete")
    for capability in required:
        if capability not in witnesses:
            witnesses[capability] = {
                "outcome": "unavailable",
                "observed": None,
                "reference": None,
                "predicate": "required selected native capability requires actual scoped observations",
                "independent_reference_role": None,
                "source_clauses": contracts.CLAUSES[profile],
                "reasons": ["required actual native capability witness is absent"],
            }
    return {
        "schema_version": "active-computeference.native-conformance.v1",
        "profile_id": profile,
        "outcome": "passed"
        if not reasons and all(w["outcome"] == "passed" for w in witnesses.values())
        else "failed",
        "native_result_sha256": digest(raw),
        "assessor_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "required_capabilities": required,
        "capabilities": witnesses,
        "reasons": reasons,
        "profile_qualified": False,
        "limitations": [
            "Pure assessment of retained scoped native observations; no artifact authentication, empirical calibration, composition or physical qualification is inferred."
        ],
    }
