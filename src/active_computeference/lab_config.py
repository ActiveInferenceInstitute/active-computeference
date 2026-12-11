"""Generate deployment config from readable fixed guest helper sources."""

import base64
import hashlib
import json
from pathlib import Path

import yaml

from .native.network_trials.conformance import PACKETDRILL_BINARY_SHA256
from .native.os_runtime.root_reference import provisioning_script as os_reference_provisioning_script
from .paths import project_root


def qualification_provision(root: Path | None = None) -> dict:
    """Install one reviewed fixed network operation, retaining exact source pins."""
    root = root or project_root()
    helper = (root / "lab/network_experiment.py").read_bytes()
    action = (root / "lab/network-action.py").read_bytes()
    script = """#!/bin/sh
set -eu
install -d -m 0755 /opt/computeference
printf '%s' NETWORK_HELPER | base64 -d > /opt/computeference/network-experiment.py
printf '%s' NETWORK_ACTION | base64 -d > /usr/local/sbin/computeference-network-action
printf '%s\\n' NETWORK_SHA > /opt/computeference/network-experiment.sha256
chown root:root /opt/computeference/network-experiment.py /opt/computeference/network-experiment.sha256 /usr/local/sbin/computeference-network-action
chmod 0644 /opt/computeference/network-experiment.py /opt/computeference/network-experiment.sha256
chmod 0755 /usr/local/sbin/computeference-network-action
lab_user=$(getent passwd 501 | cut -d: -f1)
test -n "$lab_user"
printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/computeference-network-action\\n' "$lab_user" > /etc/sudoers.d/computeference-network
chmod 0440 /etc/sudoers.d/computeference-network
visudo -cf /etc/sudoers.d/computeference-network
"""
    for name, value in (
        ("NETWORK_HELPER", base64.b64encode(helper).decode()),
        ("NETWORK_ACTION", base64.b64encode(action).decode()),
        ("NETWORK_SHA", hashlib.sha256(helper).hexdigest()),
    ):
        script = script.replace(name, "'" + value + "'")
    build = json.loads((root / "profiles/network-native-build-admission.json").read_bytes())
    network = json.loads((root / "profiles/network-native-tool-lock.json").read_bytes())
    pins = {
        "recipe_sha256": build["recipe_sha256"],
        "manifest_sha256": build["manifest_sha256"],
        "packetdrill_sha256": PACKETDRILL_BINARY_SHA256,
        "oci_sha256": network["oci"]["oci_tar_sha256"],
    }
    installer = (root / "lab/network-payloads.py").read_text()
    if "NETWORK_PAYLOAD_INSTALL" in installer or len(installer.encode()) > 65536:
        raise ValueError("network payload provision source is not a bounded fixed script")
    script += (
        "/usr/bin/timeout 60 /usr/bin/python3 -I - <<'NETWORK_PAYLOAD_INSTALL'\n"
        + installer + "\ninstall_reviewed_payloads(" + repr(pins) + ")\nNETWORK_PAYLOAD_INSTALL\n"
    )
    return {"mode": "system", "script": script}


def request_network_provision(root: Path | None = None) -> dict:
    """Install the fixed, checksum-bound two-namespace request experiment."""
    root = root or project_root()
    sources = {
        "request-network-experiment.py": (root / "lab/request-network-experiment.py").read_bytes(),
        "request-fixture.py": (root / "src/active_computeference/native/request_fixture.py").read_bytes(),
    }
    action = (root / "lab/request-network-action.py").read_bytes()
    pins = {name: hashlib.sha256(payload).hexdigest() for name, payload in sources.items()}
    sources["request-network-pins.json"] = json.dumps(pins, sort_keys=True).encode()
    lines = ["#!/bin/sh", "set -eu", "install -d -m 0755 /opt/computeference"]
    for name, payload in sources.items():
        target = "/opt/computeference/" + name
        lines.extend(
            [
                "printf '%s' '" + base64.b64encode(payload).decode() + "' | base64 -d > " + target,
                "chown root:root " + target,
                "chmod 0644 " + target,
            ]
        )
    target = "/usr/local/sbin/computeference-request-network-action"
    lines.extend(
        [
            "printf '%s' '" + base64.b64encode(action).decode() + "' | base64 -d > " + target,
            "chown root:root " + target,
            "chmod 0755 " + target,
            "lab_user=$(getent passwd 501 | cut -d: -f1)",
            'test -n "$lab_user"',
            "printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/computeference-request-network-action\\n' \"$lab_user\" > /etc/sudoers.d/computeference-request-network",
            "chmod 0440 /etc/sudoers.d/computeference-request-network",
            "visudo -cf /etc/sudoers.d/computeference-request-network",
        ]
    )
    return {"mode": "system", "script": "\n".join(lines) + "\n"}


def container_provision(root: Path | None = None) -> dict:
    """Admit fixed private-namespace OCI campaigns and stable guest KVM access."""
    root = root or project_root()
    helper = (root / "lab/k3s_container_experiment.py").read_bytes()
    action = (root / "lab/container-action.py").read_bytes()
    rule = (root / "lab/kvm-admission.rules").read_bytes()
    controllers = (root / "lab/cgroup-admission.py").read_bytes()
    kernel_target = (root / "lab/kubelet-target-admission.py").read_bytes()
    script = """#!/bin/sh
set -eu
install -d -m 0755 /opt/computeference
printf '%s' CONTAINER_HELPER | base64 -d > /opt/computeference/k3s-container-experiment.py
printf '%s' CONTAINER_ACTION | base64 -d > /usr/local/sbin/computeference-container-action
printf '%s\\n' CONTAINER_SHA > /opt/computeference/k3s-container-experiment.sha256
chown root:root /opt/computeference/k3s-container-experiment.py /opt/computeference/k3s-container-experiment.sha256 /usr/local/sbin/computeference-container-action
chmod 0644 /opt/computeference/k3s-container-experiment.py /opt/computeference/k3s-container-experiment.sha256
chmod 0755 /usr/local/sbin/computeference-container-action
(umask 022; /usr/bin/python3 -I /opt/computeference/k3s-container-experiment.py --provision-rancher-mountpoint)
lab_user=$(getent passwd 501 | cut -d: -f1)
test -n "$lab_user"
printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/computeference-container-action\\n' "$lab_user" > /etc/sudoers.d/computeference-container
chmod 0440 /etc/sudoers.d/computeference-container
visudo -cf /etc/sudoers.d/computeference-container
printf '%s' KVM_RULE | base64 -d > /etc/udev/rules.d/91-computeference-kvm.rules
chown root:root /etc/udev/rules.d/91-computeference-kvm.rules
chmod 0644 /etc/udev/rules.d/91-computeference-kvm.rules
udevadm control --reload-rules
udevadm trigger --action=change --subsystem-match=misc --sysname-match=kvm
udevadm settle --timeout=20
printf '%s' CGROUP_ADMISSION | base64 -d > /opt/computeference/cgroup-admission.py
chown root:root /opt/computeference/cgroup-admission.py
chmod 0644 /opt/computeference/cgroup-admission.py
/usr/bin/python3 -I /opt/computeference/cgroup-admission.py
printf '%s' KUBELET_TARGET | base64 -d > /opt/computeference/kubelet-target-admission.py
chown root:root /opt/computeference/kubelet-target-admission.py
chmod 0644 /opt/computeference/kubelet-target-admission.py
/usr/bin/python3 -I /opt/computeference/kubelet-target-admission.py
"""
    for name, value in (
        ("CONTAINER_HELPER", base64.b64encode(helper).decode()),
        ("CONTAINER_ACTION", base64.b64encode(action).decode()),
        ("CONTAINER_SHA", hashlib.sha256(helper).hexdigest()),
        ("KVM_RULE", base64.b64encode(rule).decode()),
        ("CGROUP_ADMISSION", base64.b64encode(controllers).decode()),
        ("KUBELET_TARGET", base64.b64encode(kernel_target).decode()),
    ):
        script = script.replace(name, "'" + value + "'")
    return {"mode": "system", "script": script}


def render_config(root: Path | None = None) -> dict:
    root = root or project_root()
    config = yaml.safe_load((root / "lab/lima-base.yaml").read_text())
    privileged = base64.b64encode((root / "lab/privileged-action.py").read_bytes()).decode()
    experiment = base64.b64encode((root / "lab/k3s-experiment.py").read_bytes()).decode()
    script = """#!/bin/sh
set -eu
install -d -m 0755 /opt/computeference
printf '%s' ROOT_HELPER | base64 -d > /usr/local/sbin/computeference-action
chown root:root /usr/local/sbin/computeference-action
chmod 0755 /usr/local/sbin/computeference-action
printf '%s' K3S_HELPER | base64 -d > /opt/computeference/k3s-experiment.py
chown root:root /opt/computeference/k3s-experiment.py
chmod 0644 /opt/computeference/k3s-experiment.py
lab_user=$(getent passwd 501 | cut -d: -f1)
printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/computeference-action\\n' "$lab_user" > /etc/sudoers.d/computeference
chmod 0440 /etc/sudoers.d/computeference
visudo -cf /etc/sudoers.d/computeference
if command -v setfacl >/dev/null 2>&1; then /usr/local/sbin/computeference-action kvm-access; fi
""".replace("ROOT_HELPER", "'" + privileged + "'").replace("K3S_HELPER", "'" + experiment + "'")
    config["provision"] = config["provision"][:1] + [
        {"mode": "system", "script": script},
        qualification_provision(root),
        container_provision(root),
        request_network_provision(root),
        {"mode": "system", "script": os_reference_provisioning_script(root)},
    ]
    return config


def write_config(root: Path | None = None) -> Path:
    root = root or project_root()
    target = root / "lab/lima.yaml"
    target.write_text(yaml.safe_dump(render_config(root), sort_keys=False))
    return target
