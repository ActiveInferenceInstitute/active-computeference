"""Fixed privileged reference admission; never accepts a command or caller path."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import project_root
from active_computeference.store import digest

OPERATION = "ltp-kill05"
BINARY_SHA256 = "e05f5b633d2ce550f1888461afd4748fb8e02f0e30e361c22ee09cfd1442578a"
SOURCE_SHA256 = "e8ce4fde8674fb18af6e0b414c340bc9431321a783500f24f6f01daafc1650db"
HELPER = "/usr/local/sbin/computeference-os-reference-action"
BINARY = "/opt/computeference/ltp-kill05"
COMMAND = ["/usr/bin/sudo", "-n", HELPER, OPERATION]
NAMESPACE_COMMAND = [
    "/usr/bin/unshare",
    "--mount",
    "--pid",
    "--ipc",
    "--net",
    "--fork",
    "--kill-child=KILL",
    "--mount-proc",
    "/usr/bin/python3",
    "-I",
    HELPER,
    "--namespace-worker",
]
DEPLOYMENTS = {
    "lab/os-reference-action.py": (HELPER, "0755"),
    "lab/os-reference-pins.json": ("/opt/computeference/os-reference-pins.json", "0644"),
    "lab/native-assets/os-reference/ltp-kill05": (BINARY, "0755"),
}


def identities(root: Path | None = None) -> dict:
    root = root or project_root()
    hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in DEPLOYMENTS}
    if hashes["lab/native-assets/os-reference/ltp-kill05"] != BINARY_SHA256:
        raise ValueError("retained pinned LTP reference binary differs")
    return {
        "helper_sha256": hashes["lab/os-reference-action.py"],
        "pins_sha256": hashes["lab/os-reference-pins.json"],
        "binary_sha256": BINARY_SHA256,
        "source_sha256": SOURCE_SHA256,
    }


def runtime_requirements() -> dict:
    """Pure paths for the common runtime lock; observed root identity is separate."""
    return {source: target for source, (target, _) in DEPLOYMENTS.items()}


def provisioning_script(root: Path | None = None) -> str:
    """Return fixed reviewed payloads; deployment never executes the heldout test."""
    root = root or project_root()
    identities(root)
    lines = ["#!/bin/sh", "set -eu", "umask 077", "install -d -o root -g root -m 0755 /opt/computeference"]
    for source, (target, mode) in DEPLOYMENTS.items():
        body = (root / source).read_bytes()
        # Keep YAML/CLI input lines bounded even for the pinned native ELF.
        encoded = base64.encodebytes(body).decode().rstrip("\n")
        sha = hashlib.sha256(body).hexdigest()
        lines += [
            "temporary=$(mktemp /opt/computeference/.os-reference.XXXXXX)",
            "printf '%s' '" + encoded + '\' | base64 -d > "$temporary"',
            "printf '%s  %s\\n' '" + sha + '\' "$temporary" | sha256sum -c -',
            "test ! -L '" + target + "'",
            "install -o root -g root -m " + mode + ' "$temporary" \'' + target + "'",
            'rm -f "$temporary"',
        ]
    lines += [
        "lab_user=$(getent passwd 501 | cut -d: -f1)",
        "case \"$lab_user\" in ''|*[!a-zA-Z0-9_-]*) exit 1;; esac",
        "printf '%s ALL=(root) NOPASSWD: "
        + HELPER
        + " "
        + OPERATION
        + '\\n\' "$lab_user" > /etc/sudoers.d/computeference-os-reference',
        "chown root:root /etc/sudoers.d/computeference-os-reference",
        "chmod 0440 /etc/sudoers.d/computeference-os-reference",
        "visudo -cf /etc/sudoers.d/computeference-os-reference",
    ]
    return "\n".join(lines) + "\n"


def assess(value: dict, *, kernel: str | None = None, boot_id: str | None = None) -> dict:
    """Recheck the actual helper transport, worker, namespaces and cleanup."""
    reasons = []
    try:
        receipt, transport = value["receipt"], value["transport"]
        expected = identities()
        if (
            transport["argv"] != COMMAND
            or type(transport.get("returncode")) is not int
            or transport.get("returncode") != 0
            or transport.get("termination_reason") is not None
            or transport.get("output_truncated") is not False
            or transport.get("executable_unchanged") is not True
            or not re.fullmatch(r"[0-9a-f]{64}", transport.get("executable_sha256") or "")
            or json.loads(transport["stdout"]) != receipt
        ):
            reasons.append("actual fixed privileged transport is absent, changed or unsuccessful")
        if (
            receipt.get("schema_version") != "active-computeference.os-root-reference.v1"
            or receipt.get("operation") != OPERATION
            or receipt.get("heldout_test_executed") is not True
            or receipt.get("deployment_before") != expected
            or receipt.get("deployment_after") != expected
        ):
            reasons.append("actual fixed source/binary/helper identity differs")
        admission, worker = receipt["admission"], receipt["worker"]
        if (
            admission.get("operation") != OPERATION
            or worker.get("schema_version") != "active-computeference.os-root-reference-worker.v1"
            or worker.get("operation") != OPERATION
            or worker.get("nonce") != admission.get("nonce")
            or not isinstance(admission.get("nonce"), str)
            or type(worker.get("euid")) is not int
            or worker.get("euid") != 0
            or type(worker.get("pid")) is not int
            or worker.get("pid") != 1
            or worker.get("deployment_before") != expected
            or worker.get("deployment_after") != expected
            or worker.get("user_namespace_unchanged") is not True
        ):
            reasons.append("native root worker admission or deployment differs")
        for name in ("pid", "ipc", "mnt", "net"):
            actual = worker["namespaces"][name]
            outer = admission["outer_namespaces"][name]
            if (
                not re.fullmatch(name + r":\[\d+\]", actual)
                or actual == outer
                or worker["isolated_namespaces"].get(name) is not True
            ):
                reasons.append("fresh disposable " + name + " namespace was not observed")
        if worker["namespaces"]["user"] != admission["outer_namespaces"]["user"]:
            reasons.append("UID namespace changed the declared cross-UID Linux semantics")
        if kernel is not None and admission.get("outer_kernel") != kernel:
            reasons.append("root reference kernel differs from the admitted native target")
        if boot_id is not None and admission.get("boot_id") != boot_id:
            reasons.append("root reference boot differs from the original observation batch")
        nested, native = receipt["transport"], worker["native"]
        if (
            nested.get("argv") != NAMESPACE_COMMAND
            or type(nested["returncode"]) is not int
            or nested["returncode"] != 0
            or nested["termination_reason"] is not None
            or nested["output_truncated"] is not False
            or json.loads(nested["stdout"]) != worker
            or native["argv"] != [BINARY]
            or type(native["returncode"]) is not int
            or native["returncode"] != 0
            or native["termination_reason"] is not None
            or native["output_truncated"] is not False
            or native["executable_sha256"] != BINARY_SHA256
            or native["executable_unchanged"] is not True
            or int(native["end_monotonic_ns"]) < int(native["begin_monotonic_ns"])
        ):
            reasons.append("actual pinned LTP native execution is absent, changed or unsuccessful")
        for process in (nested, native):
            if (
                process["cleanup"]["observed_children_after"] != []
                or process["cleanup"]["ownership"] != "fresh supervisor descendants only"
            ):
                reasons.append("owned native descendant cleanup was not observed complete")
        if receipt["namespace_cleanup"] != {
            "observed_namespace_members_after": [],
            "unreadable_processes": [],
        }:
            reasons.append("disposable namespace cleanup is missing or incomplete")
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
        reasons.append("fixed root reference receipt admission: " + type(error).__name__ + ": " + str(error))
    return {
        "outcome": "passed" if not reasons else "failed",
        "reasons": reasons,
        "receipt_sha256": digest(value),
    }


def execute(run):
    """Launch the one fixed operation. No caller-controlled command or path."""
    if not is_guest():
        raise RuntimeError("fixed OS root reference requires the dedicated VM")
    transport = run(list(COMMAND), timeout=35)
    try:
        receipt = json.loads(transport.get("stdout", ""))
    except (ValueError, TypeError):
        receipt = None
    result = {"receipt": receipt, "transport": transport}
    validation = assess(result)
    result["validation"] = validation
    worker = receipt.get("worker") if isinstance(receipt, dict) else None
    native = worker.get("native") if isinstance(worker, dict) else None
    execution = (
        dict(native)
        if isinstance(native, dict)
        else {
            "returncode": None,
            "stdout": "",
            "stderr": transport.get("stderr", ""),
            "termination_reason": "fixed root reference unavailable",
            "output_truncated": False,
            "executable_unchanged": False,
        }
    )
    return {"execution": execution, "root_reference": result, "outcome": validation["outcome"]}
