"""Fixed, guest-only dispatcher for modular hardware experiment collectors."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .contracts import PROFILES


def run_hardware_campaign(
    profile: str, directory: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    from active_computeference.lab import is_guest

    if profile not in PROFILES:
        raise ValueError("profile is outside the fixed hardware campaign registry")
    if not is_guest():
        raise RuntimeError("hardware campaigns require the dedicated Linux lab VM")
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError("hardware campaign needs an existing regular scratch directory")
    if profile in {"H01", "H02"}:
        from .isa import run_alternative_isa, run_rv32i

        return (run_rv32i if profile == "H01" else run_alternative_isa)(
            directory, run, qualification=qualification, phase=phase
        )
    if profile in {"H03", "H04"}:
        from .simulation import run_simulation

        return run_simulation(profile, directory, run, qualification=qualification, phase=phase)
    from .virtual import run_virtual

    return run_virtual(profile, directory, run, qualification=qualification, phase=phase)


def collect(
    profile_id: str,
    directory: Path,
    run: Callable,
    group: str,
    repetition: int = 0,
    *,
    trial_plan: dict | None = None,
) -> dict:
    """Bridge fixed hardware campaigns into the shared calibration protocol.

    Group selection is applied to preserved per-partition raw observations;
    unavailable native obligations remain explicit and are never synthesized.
    """
    if (
        group not in {"fit", "validation", "heldout"}
        or type(repetition) is not int
        or not 0 <= repetition < 16
    ):
        raise ValueError("invalid hardware calibration group or repetition")
    partition = "held-out" if group == "heldout" else group
    import time

    from active_computeference.provenance import source_identity

    from .events import admit_trial_plan, bound_event_batch

    admitted = admit_trial_plan(profile_id, group, trial_plan) if trial_plan is not None else None
    source_before = source_identity()
    before_ns = time.monotonic_ns()
    repeated = admitted is not None and profile_id in {"H04", "H05", "H06", "H07", "H08", "S15"}
    from .populations import REPEATS

    executions = REPEATS[profile_id] if repeated else 1
    result = None
    for native_index in range(executions):
        selected_directory = directory / f"native-execution-{native_index:02d}" if repeated else directory
        if repeated:
            selected_directory.mkdir()
        try:
            observed = run_hardware_campaign(
                profile_id, selected_directory, run, qualification=admitted is not None, phase=partition
            )
        except Exception as exc:
            from .contracts import envelope

            observed = envelope(
                profile_id,
                [
                    {
                        "partition": partition,
                        "outcome": "failed",
                        "reason": f"{type(exc).__name__}: {exc}",
                        "native_directory": str(selected_directory),
                    }
                ],
            )
        for item in observed["observations"]:
            item["native_execution_index"] = native_index
        if result is None:
            result = observed
        else:
            result["observations"].extend(observed["observations"])
    result["native_execution_count"] = executions
    result["sampling_scope"] = (
        "Separate fresh native processes on the declared phase workload/configuration. Repeated deterministic stimuli do not establish production incidence or independent physical samples; mathematical/native conformance and empirical incidence remain separate."
    )
    after_ns = time.monotonic_ns()
    source_after = source_identity()
    cases = []
    for index, observation in enumerate(result["observations"]):
        if observation["partition"] != partition:
            continue
        capabilities = observation.get("capabilities", result.get("capabilities_exercised", []))
        cases.append(
            {
                "case_id": f"{profile_id}-{group}-{repetition}-{index}",
                "capabilities": capabilities,
                "native_clauses": observation.get("native_clauses", []),
                "actual_observables": observation.get(
                    "actual_observables",
                    observation.get("observed_uint64", observation.get("observed_scalars", [])),
                ),
                "reference_values": observation.get(
                    "reference_values",
                    observation.get("expected_uint64", observation.get("expected_states", [])),
                ),
                "oracle": observation.get(
                    "oracle",
                    {
                        "role": "independent architectural mathematical/reference execution",
                        "source": "source-bound hardware calibration reference",
                    },
                ),
                "raw_run_receipts": observation,
                "case_outcome": observation.get("outcome", "inconclusive"),
            }
        )
    response = {
        "profile_id": profile_id,
        "group": group,
        "repetition": repetition,
        "cases": cases,
        "campaign": result,
        "calibratable": admitted is not None,
        "execution_source_before": source_before,
        "execution_source_after": source_after,
        "execution_source_stable": source_before == source_after,
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if Path("/proc/sys/kernel/random/boot_id").is_file()
        else None,
    }
    if admitted is not None:
        plan, mapping, started = admitted
        response.update(
            bound_event_batch(profile_id, group, result, plan, mapping, started, before_ns, after_ns)
        )
    return response
