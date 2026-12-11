"""Prespecify a complete source/target-bound cohort before native qualification.

Preparing a cohort admits experiments, never observations or successful claims.
Native collection, independent predicates, inference and held-out evaluation are
separate retained operations. Required missing evidence keeps the gate failed.
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import shutil
import sys
import uuid
from pathlib import Path

from ..assurance import DIMENSIONS, QualificationPlan
from ..contracts import CalibrationProtocol
from ..lab import is_guest
from ..paths import project_root, state_root
from ..provenance import source_identity
from ..stack.harness import adapter_source_digest, run_bounded, target_fingerprint
from ..store import Store, digest, now
from .catalogue import profile_metadata, trial_plan


def _hash(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1048576):
            value.update(chunk)
    return value.hexdigest()


def runtime_lock():
    if not is_guest():
        raise PermissionError("native runtime admission requires the dedicated guest")
    root = project_root()
    tools = {}
    for name in (
        "/usr/bin/python3",
        "/usr/bin/unshare",
        "/usr/bin/sudo",
        "qemu-system-aarch64",
        "qemu-system-x86_64",
        "qemu-system-riscv32",
        "qemu-aarch64",
        "qemu-x86_64",
        "gcc",
        "clang",
        "riscv64-linux-gnu-gcc",
        "aarch64-linux-gnu-gcc",
        "x86_64-linux-gnu-gcc",
        "spike",
        "gem5",
        "herd7",
        "wasmtime",
        "java",
        "javac",
        "jfr",
        "csmith",
        "alive-tv",
        "alive2-standalone",
        "fio",
        "strace",
        "ip",
        "etcd",
        "etcdctl",
        "psql",
        "openssl",
        "curl",
        "dig",
        "tcpdump",
        "chronyd",
        "dnsmasq",
        "quiche-client",
        "vtysh",
        "c++",
        "g++",
        "pkg-config",
        "/usr/lib/frr/bgpd",
        "/usr/lib/frr/vtysh",
        "/usr/lib/postgresql/16/bin/initdb",
        "/usr/lib/postgresql/16/bin/pg_ctl",
        "/usr/lib/postgresql/16/bin/postgres",
    ):
        found = shutil.which(name)
        if found is None:
            tools[name] = {"status": "unavailable", "path": None}
            continue
        path = Path(found).resolve()
        linked = run_bounded(["/usr/bin/ldd", str(path)], timeout=5)
        libraries = {}
        for native in re.findall(r"(?:=>\s+|\s)(/[^\s()]+)", linked.get("stdout", "")):
            library = Path(native)
            if library.is_file():
                libraries[str(library.resolve())] = _hash(library.resolve())
        tools[name] = {
            "status": "observed",
            "path": str(path),
            "sha256": _hash(path),
            "bytes": path.stat().st_size,
            "dynamic_linkage": linked,
            "library_sha256": libraries,
        }
    helper_paths = {
        "lab/network_experiment.py": "/opt/computeference/network-experiment.py",
        "lab/network-action.py": "/usr/local/sbin/computeference-network-action",
        "lab/k3s_container_experiment.py": "/opt/computeference/k3s-container-experiment.py",
        "lab/container-action.py": "/usr/local/sbin/computeference-container-action",
        "lab/kvm-admission.rules": "/etc/udev/rules.d/91-computeference-kvm.rules",
        "lab/cgroup-admission.py": "/opt/computeference/cgroup-admission.py",
        "lab/kubelet-target-admission.py": "/opt/computeference/kubelet-target-admission.py",
        "lab/request-network-experiment.py": "/opt/computeference/request-network-experiment.py",
        "lab/request-network-action.py": "/usr/local/sbin/computeference-request-network-action",
        "src/active_computeference/native/request_fixture.py": "/opt/computeference/request-fixture.py",
    }
    from ..native.os_runtime.root_reference import runtime_requirements

    helper_paths.update(runtime_requirements())
    helpers, errors = {}, []
    for source, deployed in helper_paths.items():
        path = Path(deployed)
        if not path.is_file() or path.is_symlink():
            helpers[source] = {"status": "unavailable", "path": deployed}
            errors.append(source + ": admitted fixed helper absent")
            continue
        stat = path.stat()
        expected = _hash(root / source)
        helpers[source] = {
            "path": deployed,
            "sha256": _hash(path),
            "expected_sha256": expected,
            "uid": stat.st_uid,
            "mode": oct(stat.st_mode & 0o777),
        }
        if helpers[source]["sha256"] != expected or stat.st_uid != 0 or stat.st_mode & 0o022:
            errors.append(source + ": deployed bytes/ownership differ from reviewed provisioning")
    pins = {
        "request-network-experiment.py": _hash(root / "lab/request-network-experiment.py"),
        "request-fixture.py": _hash(root / "src/active_computeference/native/request_fixture.py"),
    }
    from ..native.network_trials.conformance import PACKETDRILL_BINARY_SHA256

    network_pins = json.loads((root / "profiles/network-native-tool-lock.json").read_text())
    extra = {
        "request-helper-pin-set": (
            "/opt/computeference/request-network-pins.json",
            hashlib.sha256(json.dumps(pins, sort_keys=True).encode()).hexdigest(),
        ),
        "versioned-native-packetdrill": (
            "/opt/computeference/packetdrill-" + PACKETDRILL_BINARY_SHA256[:16],
            PACKETDRILL_BINARY_SHA256,
        ),
        "fixed-container-oci-image": (
            "/opt/computeference/computeference-busybox-v1.oci.tar",
            network_pins["oci"]["oci_tar_sha256"],
        ),
    }
    for name, (deployed, expected) in extra.items():
        path = Path(deployed)
        if not path.is_file() or path.is_symlink():
            helpers[name] = {"status": "unavailable", "path": deployed}
            errors.append(name + ": admitted fixed payload absent")
            continue
        info = path.stat()
        helpers[name] = {
            "path": deployed,
            "sha256": _hash(path),
            "expected_sha256": expected,
            "uid": info.st_uid,
            "mode": oct(info.st_mode & 0o777),
        }
        if helpers[name]["sha256"] != expected or info.st_uid != 0 or info.st_mode & 0o022:
            errors.append(name + ": fixed payload bytes/ownership differ")
    packages = run_bounded(
        ["/usr/bin/dpkg-query", "-W", "-f=${Package}\t${Version}\t${Architecture}\n"], timeout=15
    )
    if packages.get("returncode") != 0 or packages.get("output_truncated") is not False:
        errors.append("complete Ubuntu package inventory unavailable")
    selected_libraries = {}
    for pattern in ("libns3*.so*", "librocksdb.so*", "libjemalloc.so*", "libssl.so*", "libcrypto.so*"):
        for candidate in Path("/usr/lib/aarch64-linux-gnu").glob(pattern):
            path = candidate.resolve()
            if path.is_file():
                selected_libraries[str(path)] = _hash(path)
    from ..native.os_runtime.readiness import LANGUAGE_TOOLS, language_readiness

    return {
        "schema_version": "active-computeference.native-runtime-lock.v1",
        "created_at": now(),
        "target": target_fingerprint(),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "python": {
            "version": sys.version,
            "executable": str(Path(sys.executable).resolve()),
            "sha256": _hash(Path(sys.executable).resolve()),
        },
        "libc": list(platform.libc_ver()),
        "tools": tools,
        "language_readiness": {profile: language_readiness(profile) for profile in LANGUAGE_TOOLS},
        "native_libraries": selected_libraries,
        "fixed_helpers": helpers,
        "packages": packages,
        "cgroup_controllers": {
            n: Path("/sys/fs/cgroup", n).read_text().strip()
            for n in ("cgroup.controllers", "cgroup.subtree_control")
        },
        "kernel_parameters": {
            name: (Path("/proc/sys") / name).read_text().strip()
            for name in (
                "vm/overcommit_memory",
                "vm/panic_on_oom",
                "kernel/panic",
                "kernel/panic_on_oops",
                "kernel/keys/root_maxkeys",
                "kernel/keys/root_maxbytes",
            )
        },
        "errors": errors,
        "outcome": "failed" if errors else "completed",
        "scope": "Actual guest software/ABI identities; complete per-native-execution tool/source/asset receipts remain required",
    }


def prepare_cohort(*, cohort_id=None, store=None):
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "qualification cohort admission requires the dedicated VM",
        }
    cohort_id = str(uuid.UUID(cohort_id)) if cohort_id is not None else str(uuid.uuid4())
    store = store or Store(state_root())
    before = source_identity()
    lock = runtime_lock()
    from ..native.build_evidence import publish_build_evidence
    from ..native.network_bootstrap import resolve_network_tools

    try:
        toolchain = resolve_network_tools()
        custody = publish_build_evidence(store, toolchain["manifest"])
        custody_sha = store.publish(custody)
        lock["native_network_build"] = {
            name: toolchain[name] for name in ("mode", "admission", "manifest_sha256", "recipe_sha256")
        }
        lock["native_network_build"]["custody_artifact"] = custody_sha
        lock["evidence_references"] = {
            "schema_version": "1.0.0",
            "artifacts": [{"sha256": custody_sha, "role": "prespecified-native-build-custody"}],
            "files": [],
        }
        if custody["outcome"] != "passed":
            lock["errors"].append("native build source/log/lock/binary custody incomplete")
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        lock["errors"].append(
            "native immutable build admission failed: " + type(error).__name__ + ": " + str(error)
        )
    if lock["errors"]:
        lock["outcome"] = "failed"
    lock_sha = store.publish(lock)
    if lock["errors"]:
        return {
            "status": "inconclusive",
            "executed": True,
            "runtime_lock_artifact": lock_sha,
            "reasons": lock["errors"],
            "full_stack_qualified": False,
        }
    source, boot, adapter = before["sha256"], lock["boot_id"], adapter_source_digest()
    design = json.loads((project_root() / "profiles/qualification_protocols.json").read_text())
    metadata, trial_plans, admissions, configurations, protocols = {}, {}, [], {}, {}
    for profile in [f"H{x:02}" for x in range(1, 15)] + [f"S{x:02}" for x in range(1, 17)]:
        data = profile_metadata(profile)
        metadata[profile] = data
        config_sha = store.publish(data["configuration"]["configuration"])
        configurations[profile] = config_sha
        plan = trial_plan(data, cohort_id=cohort_id, boot_id=boot, admitted_at=now())
        trial_plans[profile] = plan
        common = {
            "target": data["target_id"],
            "target_kind": data["target_kind"],
            "fit_groups": data["groups"]["fit"],
            "validation_groups": data["groups"]["validation"],
            "test_groups": data["groups"]["test"],
            "overhead_method": plan["observation_overhead"],
            "missingness_method": "reject every missing/censored/not-modeled selected event and incomplete native trace",
            "drift_triggers": [
                "source/collector/model/dependency/target/boot identity change",
                "declared prediction threshold failure",
                "new target configuration",
            ],
        }
        reference = CalibrationProtocol.model_validate(
            {
                **common,
                "protocol_id": cohort_id + "/" + profile + "/native-reference",
                "model_digest": data["normative_semantic_sha256"],
                "metrics": [design["reference_metric"]],
                "thresholds": {design["reference_metric"]: design["reference_threshold"]},
                "observation_contract": "Every selected native capability predicate is recomputed from retained raw numerical/native outputs and independently implemented bounded references; failure fraction must be zero. This is a conformance/reference check, never a pass-rate posterior.",
            }
        ).model_dump(mode="json")
        empirical = CalibrationProtocol.model_validate(
            {
                **common,
                "protocol_id": cohort_id + "/" + profile + "/empirical",
                "model_digest": data["empirical_semantic_sha256"],
                "metrics": list(plan["thresholds"]),
                "thresholds": plan["thresholds"],
                "observation_contract": data["mapping"]["query_description"]
                + "; "
                + data["mapping"]["native_clause"],
            }
        ).model_dump(mode="json")
        reference_id = store.add_record("CalibrationProtocol", reference)
        empirical_id = store.add_record("CalibrationProtocol", empirical)
        protocols[profile] = {
            "reference_record_id": reference_id,
            "empirical_record_id": empirical_id,
            "reference": reference,
            "empirical": empirical,
        }
        admissions.append(
            {
                "profile_id": profile,
                "target": data["target_id"],
                "target_kind": data["target_kind"],
                "profile_sha256": digest(data["profile"]),
                "model_sha256": data["normative_semantic_sha256"],
                "normative_model_ref": data["normative_model_ref"],
                "empirical_model_ref": data["empirical_model_ref"],
                "empirical_model_sha256": data["empirical_semantic_sha256"],
                "comparison_relation": {
                    "kind": "normative_empirical_comparison",
                    "normative_model_sha256": data["normative_semantic_sha256"],
                    "empirical_model_sha256": data["empirical_semantic_sha256"],
                    "observation_contract": data["mapping"]["query_description"],
                    "comparison_method": "Native exact/range/allowed-set reference predicates remain independent of the empirical rate projection. Compare source-bound native evidence and descriptive GNN predictions under the separately admitted calibration protocols; never replace normative transitions with observed frequencies.",
                    "limitations": data["mapping"]["assumptions"],
                },
                "adapter_sha256": adapter,
                "native_lock_sha256": lock_sha,
                "configuration_sha256": config_sha,
                "native_clauses": [data["mapping"]["native_clause"]],
                "oracle": plan["oracle_role"],
                "measurement": plan["measurement_role"],
                "calibration_protocol": empirical_id,
                "reference_protocol": reference_id,
                "claims": {
                    dimension: cohort_id + "/" + profile + "/" + dimension for dimension in DIMENSIONS
                },
            }
        )
    plan_body = QualificationPlan.model_validate(
        {
            "plan_id": cohort_id,
            "source_sha256": source,
            "target": "lima:active-computeference",
            "target_kind": "virtual",
            "profiles": admissions,
            "compositions": {
                name: cohort_id + "/composition/" + name
                for name in ("storage", "request", "dma", "boot", "retry")
            },
            "limitations": [
                "Physical silicon, PHY, electrical behavior and physical power-loss durability remain unqualified.",
                "Finite selected virtual/emulated native profiles and sampled schedules only; no complete computing-stack implementation claim.",
                design["scope"],
                design["uncertainty"],
                "Discrepancies never automatically become adopted regression tests.",
            ],
        }
    ).model_dump(mode="json")
    after = source_identity()
    if before != after:
        return {
            "status": "inconclusive",
            "executed": True,
            "reason": "source changed during cohort admission",
            "source_before": before,
            "source_after": after,
            "runtime_lock_artifact": lock_sha,
            "full_stack_qualified": False,
        }
    qualification_id = store.add_record("QualificationPlan", plan_body)
    body = {
        "schema_version": "active-computeference.native-cohort-admission.v1",
        "cohort_id": cohort_id,
        "source_sha256": source,
        "boot_id": boot,
        "admitted_at": now(),
        "runtime_lock_artifact": lock_sha,
        "qualification_plan_record_id": qualification_id,
        "qualification_plan": plan_body,
        "trial_plans": trial_plans,
        "metadata": metadata,
        "calibration_protocols": protocols,
        "backend_routes": design["backend_routes"],
        "backend_configuration": design["backend_configuration"],
        "configuration_artifacts": configurations,
        "scientific_inputs_executed": False,
        "full_stack_qualified": False,
    }
    admission_sha = store.publish(body)
    record_id = store.add_record("NativeCohortAdmission", body)
    return {
        "status": "completed",
        "executed": True,
        "cohort_id": cohort_id,
        "admission_record_id": record_id,
        "admission_artifact": admission_sha,
        "qualification_plan_record_id": qualification_id,
        "profiles_admitted": 30,
        "source_sha256": source,
        "boot_id": boot,
        "full_stack_qualified": False,
        "next_step": "Execute each original TrialPlan fit first, then independent validation, then heldout only after fit/validation freeze; native profiles/compositions and negative controls remain required.",
    }
