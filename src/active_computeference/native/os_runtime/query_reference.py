"""Independent admission of every fresh query observation and its raw reference."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import contracts
from .jfr_clock import measurement_pauses
from .official_wasm import assess_integer_projection
from .population import CONTEXTS, MINIMUM, abi_seeds

CAPABILITIES = {
    "H09": ("errno",),
    "H11": ("protection", "page-faults"),
    "H13": ("flush", "error-behavior"),
    "H14": ("negative-tests",),
    "S01": ("defined-behavior-c-abi", "compiler-differentials"),
    "S02": ("gc-workloads", "jfr", "warmup-accounting"),
    "S03": ("admitted-core-features", "trap-checks"),
}


def assess(profile: str, raw: dict) -> dict:
    """Never accepts a stored verdict or posterior as a native oracle."""
    checks, reasons = [], []
    try:
        group = raw["group"]
        if profile in {"H09", "H11", "H13", "H14"}:
            result = contracts.projection_observations(raw["executions"][0]["stdout"], profile, group)
            checks = [
                {
                    "trial_id": row["trial_id"],
                    "model_context": row["model_context"],
                    "observed": row["native"],
                    "reference": row["reference"],
                    "matches": row["reference_matches"],
                }
                for row in result.get("trials", [])
            ]
            if result["outcome"] != "completed":
                reasons.append("fresh native reference outcomes are incomplete or disagree")
        elif profile == "S03":
            result = assess_integer_projection(raw.get("projection", {}), group)
            checks, reasons = result["checks"], result["reasons"]
        elif profile == "S01":
            from .languages import abi_reference

            trials = raw.get("families", {}).get("abi", {}).get("trials", [])
            if [t.get("model_context") for t in trials] != list(CONTEXTS[profile]):
                reasons.append("all eight declared ABI build contexts required in original order")
            for trial in trials:
                context = trial.get("model_context")
                seeds = abi_seeds(group, context)
                expected = [
                    {"seed_index": i, "uint64": str(abi_reference(s)[0]), "uint32": str(abi_reference(s)[1])}
                    for i, s in enumerate(seeds)
                ]
                sources = trial.get("program_sources", {})
                executions = trial.get("executions", [])
                caller, callee, optimization = context.split("_")
                native = executions[-1] if len(executions) == 3 else {}
                parsed = []
                for line in native.get("stdout", "").splitlines():
                    if not re.fullmatch(r"[0-9]+ [0-9]+ [0-9]+", line):
                        reasons.append("ABI native stdout contains an unclassified result line")
                        continue
                    ordinal, a, b = line.split()
                    parsed.append({"seed_index": int(ordinal), "uint64": a, "uint32": b})
                worker_argv = executions[0].get("argv", []) if len(executions) == 3 else []
                caller_argv = executions[1].get("argv", []) if len(executions) == 3 else []
                build_identity = (
                    len(worker_argv) == len(caller_argv) == 9
                    and Path(worker_argv[0]).name == callee
                    and Path(caller_argv[0]).name == caller
                    and worker_argv[1:6] == ["-std=c17", "-" + optimization, "-Wall", "-Werror", "-c"]
                    and caller_argv[1:5] == ["-std=c17", "-" + optimization, "-Wall", "-Werror"]
                    and Path(worker_argv[6]).name == "worker.c"
                    and Path(caller_argv[5]).name == context + ".c"
                    and worker_argv[7] == caller_argv[7] == "-o"
                    and worker_argv[8] == caller_argv[6]
                    and native.get("argv") == [caller_argv[8]]
                )
                identities = (
                    trial.get("seeds_uint64") == [str(s) for s in seeds]
                    and len(sources) == 3
                    and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in sources.values())
                    and build_identity
                    and parsed == trial.get("observed")
                )
                observed = trial.get("observed", [])
                if len(observed) != MINIMUM[profile]:
                    reasons.append("48 actual complete ABI calls required per compiler context")
                for index, (actual, reference) in enumerate(zip(observed, expected)):
                    checks.append(
                        {
                            "model_context": context,
                            "trial_id": index,
                            "observed": actual,
                            "reference": reference,
                            "matches": bool(
                                identities and actual == reference and trial.get("reference") == expected
                            ),
                        }
                    )
        elif profile == "S02":
            recorded = [t for t in raw.get("trials", []) if t.get("instrumented") is True]
            if [t.get("collector", "") + "_" + t.get("heap", "") for t in recorded] != list(
                CONTEXTS[profile]
            ):
                reasons.append("both separately named fresh JVM recording contexts required")
            for trial in recorded:
                context = trial["collector"] + "_" + trial["heap"]
                actual = measurement_pauses(json.loads(trial.get("export_execution", {}).get("stdout", "")))
                pauses = actual["measurement_gc_pauses"]
                recording = trial.get("raw_jfr", {}).get("sha256", "")
                argv = trial.get("execution", {}).get("argv", [])
                native_context = (
                    len(argv) == 9
                    and argv[1:4]
                    == [
                        "-Xms" + trial["heap"],
                        "-Xmx" + trial["heap"],
                        "-XX:+Use" + trial["collector"] + "GC",
                    ]
                    and argv[4] == "-cp"
                    and argv[6] == "Trial"
                    and argv[8] == "true"
                    and argv[7] == trial.get("raw_jfr", {}).get("path")
                )
                identities = (
                    isinstance(recording, str)
                    and bool(re.fullmatch(r"[0-9a-f]{64}", recording))
                    and not actual["data_loss_events"]
                    and trial.get("jfr_measurement_attribution") == actual
                    and len({p["recording_event_index"] for p in pauses}) == len(pauses)
                    and native_context
                )
                if len(pauses) < MINIMUM[profile]:
                    reasons.append("at least8 real measurement pauses required in each GC context")
                for pause in pauses:
                    checks.append(
                        {
                            "model_context": context,
                            "recording_sha256": recording,
                            "trial_id": pause["recording_event_index"],
                            "observed": pause,
                            "reference": {
                                "attribution": "wholly contained in exactly one native JFR measurement window",
                                "deadline_ns": 100_000_000,
                            },
                            "matches": bool(identities and int(pause["duration_ns"]) >= 0),
                        }
                    )
        else:
            raise ValueError("profile has no separately admitted fresh-query reference route")
    except (ValueError, KeyError, TypeError, IndexError) as error:
        reasons.append("fresh query reference admission: " + str(error))
    failures = sum(not c["matches"] for c in checks)
    return {
        "outcome": "passed" if checks and not reasons and not failures else "failed",
        "checks": checks,
        "reasons": reasons,
        "native_reference_failures": failures,
        "native_reference_failure_fraction": failures / len(checks) if checks else None,
        "reference_role": "independently regenerated exact native input/output/identity oracle or separately reparsed native JFR attribution; no fitted posterior or stored assertion bit",
    }
