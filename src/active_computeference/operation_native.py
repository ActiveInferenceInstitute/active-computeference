"""Canonical fixed native, semantic-reference and VM campaign adapters.

These implementations do not bypass the public registry's empirical admission.
Native collection, profiling and backend execution retain their VM requirements.
"""

from pathlib import Path

from .paths import state_root
from .store import Store, digest


def _profile_runtime(parameters, compiled=None):
    from .performance.runner import run_profile

    return run_profile(parameters, compiled)

def _profiles(parameters, compiled=None):
    from .stack import list_profiles

    return {"status": "completed", "profiles": list_profiles()}

def _profile(parameters, compiled=None):
    from .stack import run_profile

    receipt = run_profile(parameters["profile_id"])
    return {
        "status": "completed" if receipt["outcome"] == "passed" else receipt["outcome"],
        "profile_id": receipt["profile_id"],
        "outcome": receipt["outcome"],
        "native_receipt": receipt,
    }

def _describe(parameters, compiled=None):
    from .stack import list_profiles

    found = [p for p in list_profiles() if p.get("profile_id", p.get("id")) == parameters["profile_id"]]
    if not found:
        raise ValueError("unknown profile")
    return {"status": "completed", "profile": found[0]}

def _campaign(parameters, compiled=None):
    from .stack import run_campaign

    return run_campaign(parameters["campaign"])

def _cpu(parameters, compiled=None):
    from .native.rv32i import RV32I, ByteMemory

    memory = ByteMemory(size=parameters["memory_size"])
    cpu = RV32I(memory)
    if parameters["checkpoint"] is not None:
        cpu.restore(parameters["checkpoint"])
    else:
        memory.load(bytes.fromhex(parameters["program_hex"]))
    trace = [step.to_dict() for step in cpu.run(parameters["steps"])] if parameters["steps"] else []
    return {
        "status": "completed",
        "plane": "semantic-test",
        "target_kind": "reference",
        "state": cpu.observe(),
        "checkpoint": cpu.checkpoint(),
        "trace": trace,
    }

def _cpu_operation(name):
    def execute(parameters, compiled=None):
        if name not in ("step", "replay") and parameters["steps"] != 0:
            raise ValueError("initialize/observe/checkpoint/restore do not step the process")
        if name == "restore" and parameters["checkpoint"] is None:
            raise ValueError("restore requires an explicit checkpoint")
        if name == "initialize" and parameters["checkpoint"] is not None:
            raise ValueError("initialize does not restore a checkpoint")
        result = _cpu(parameters, compiled)
        if name in ("step", "replay"):
            actual = digest(result["trace"])
            result["trace_sha256"] = actual
            expected = parameters.get("expected_trace_sha256")
            result["replay_match"] = actual == expected if expected is not None else None
            if expected is not None and actual != expected:
                result["status"] = "failed"
        return result

    return execute

def _run_suite(parameters, compiled=None):
    from .stack import list_profiles, qualify, run_campaigns, run_profile

    results = [run_profile(profile["profile_id"]) for profile in list_profiles()]
    campaigns = run_campaigns()
    gate = qualify(results)
    return {
        "status": "completed",
        "outcome": gate["outcome"],
        "profiles": results,
        "campaigns": campaigns,
        "qualification": gate,
        "interpretation": "probe and semantic campaign receipts; no inferred empirical qualification",
    }

def _language_trials(parameters, compiled=None):
    import shutil
    import tempfile
    import uuid

    from .native.language_trials import run_language_trials
    from .stack.harness import run_bounded, target_fingerprint

    temporary = Path(tempfile.mkdtemp(prefix="computeference-language-"))
    result = None
    try:
        result = run_language_trials(parameters["family"], temporary, run_bounded)
        result["native_target"] = target_fingerprint()
        return result
    except Exception as error:
        from .native.probes import ProbeUnavailable

        result = {
            "status": "unavailable" if isinstance(error, ProbeUnavailable) else "failed",
            "outcome": "unavailable" if isinstance(error, ProbeUnavailable) else "failed",
            "error": {"type": type(error).__name__, "message": str(error)},
        }
        return result
    finally:
        if result is not None and result.get("outcome") == "passed":
            shutil.rmtree(temporary)
        else:
            root = state_root() / "native-failures"
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            retained = root / ("language-" + uuid.uuid4().hex)
            shutil.move(str(temporary), retained)
            retained.chmod(0o700)
            if result is not None:
                result["retained_failure"] = str(retained)

def _collect_syscall_trials(parameters, compiled=None):
    from .native.syscall_trials import collect_syscall_trials

    return collect_syscall_trials(
        parameters["plan"],
        parameters["mapping"],
        group=parameters["group"],
        trials=parameters["trials"],
        seed=parameters["seed"],
        configuration=parameters["configuration"],
    )

def _native_composition(parameters, compiled=None):
    from .campaigns.cohort_composition_execution import run_composition

    return run_composition(**parameters)

def _collect_layer_campaign(parameters, compiled=None):
    from .campaigns.runner import collect_layer

    return collect_layer(parameters)

def _provision_network(parameters, compiled=None):
    from .native.build_evidence import publish_build_evidence
    from .native.network_bootstrap import provision_network_tools

    receipt = provision_network_tools(jobs=parameters["jobs"])
    store = Store(state_root())
    custody = publish_build_evidence(store, receipt)
    custody_key = store.publish(custody)
    key = store.publish(receipt)
    manifest = Path(receipt["manifest_path"]) if receipt.get("manifest_path") else None
    manifest_sha = (
        __import__("hashlib").sha256(manifest.read_bytes()).hexdigest()
        if manifest is not None and manifest.is_file()
        else None
    )
    return {
        "recipe_sha256": digest(receipt["recipe"]) if "recipe" in receipt else None,
        "manifest_sha256": manifest_sha,
        "status": "completed" if receipt.get("outcome") == "passed" else "failed",
        "executed": receipt.get("executed", True),
        "receipt_artifact": key,
        "custody_artifact": custody_key,
        "custody_outcome": custody["outcome"],
        **{
            name: receipt[name]
            for name in (
                "outcome",
                "error",
                "recipe_sha256",
                "manifest_path",
                "tools_directory",
                "packetdrill_produced_sha256",
                "paths",
            )
            if name in receipt
        },
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [
                {"sha256": key, "role": "complete-native-network-provisioning-receipt"},
                {"sha256": custody_key, "role": "explicit-native-build-byte-custody"},
            ],
            "files": [],
        },
    }

def _prepare_native_cohort(parameters, compiled=None):
    from .campaigns.qualification import prepare_cohort

    return prepare_cohort(cohort_id=parameters["cohort_id"])

def _run_cohort_layer(parameters, compiled=None):
    from .campaigns.cohort_execution import run_profile_phase

    return run_profile_phase(**parameters)

def _assess_cohort(parameters, compiled=None):
    from .campaigns.cohort_evidence import assess_cohort

    return assess_cohort(**parameters, store=compiled)

def _profile_network_collector(parameters, compiled=None):
    from .native.network_profile import run_profile

    return run_profile(parameters)
