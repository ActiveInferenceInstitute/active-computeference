"""Pre-execution request protocol and exact observed executable/source locks."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from active_computeference.paths import project_root
from active_computeference.store import digest

from ..request_composition import PROTOCOL as LOOPBACK_PROTOCOL

GROUPS = ("dev-fit-01", "dev-validation-01", "qual-fit-01", "qual-validation-01", "qual-heldout-01")
OBLIGATIONS = {
    "request:naming": ["seven actual DNS Ethernet question/answer pairs and typed native dig rcode"],
    "request:tls": ["actual TLS1.3 secure socket and verified native curl certificate/hostname outcome"],
    "request:service": [
        "seven declared histories, exact idempotency/body/commit oracle including false ACK rejection"
    ],
    "request:transport": [
        "six actual TCP four-tuples with SYN/SYNACK and duplex TLS bytes in Ethernet capture"
    ],
    "request:kernel": ["native strace network syscalls and exact collector write ownership/TID/byte links"],
    "request:virtual-network": [
        "actual two-netns veth, fixed MAC/IP identities, complete independently decoded Ethernet PCAP"
    ],
    "request:correlated-response": [
        "request UUID/server-event HTTP headers, socket four-tuples and actual PCAP frames"
    ],
}


def implementation_identity() -> dict:
    root = project_root()
    names = (
        "lab/request-network-action.py",
        "lab/request-network-experiment.py",
        "src/active_computeference/native/request_fixture.py",
        "src/active_computeference/native/request_composition.py",
        "src/active_computeference/native/composition_admission.py",
        "src/active_computeference/stack/native_trials.py",
        "src/active_computeference/campaigns/trace_controls.py",
    )
    names += tuple(
        "src/active_computeference/native/request_network/" + name
        for name in ("collector.py", "assessment.py", "pcap.py", "protocol.py", "trace.py")
    )
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}


def composition_dependencies() -> dict:
    from active_computeference.provenance import source_identity

    identities = {
        "source_sha256": source_identity()["sha256"],
        "implementation_sha256": digest(implementation_identity()),
    }
    for name in ("sudo", "strace", "openssl", "dig", "curl", "tcpdump", "ip", "setpriv", "python3"):
        path = shutil.which(name)
        identities["executable/" + name] = (
            hashlib.sha256(Path(path).read_bytes()).hexdigest() if path else "unavailable"
        )
    for name, path in (
        ("action", "/usr/local/sbin/computeference-request-network-action"),
        ("helper", "/opt/computeference/request-network-experiment.py"),
        ("fixture", "/opt/computeference/request-fixture.py"),
        ("provisioning_pin", "/opt/computeference/request-network-pins.json"),
    ):
        target = Path(path)
        identities["deployed/" + name] = (
            hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else "unavailable"
        )
    return identities


def composition_protocol(group: str, dependencies: dict | None = None) -> dict:
    if group not in GROUPS:
        raise ValueError("fixed request-network group required")
    return {
        "id": "native-request-veth-composition-v2",
        "group": group,
        "cases": LOOPBACK_PROTOCOL["cases"],
        "source_identities": implementation_identity(),
        "dependency_identities": composition_dependencies() if dependencies is None else dependencies,
        "selected_obligations": OBLIGATIONS,
        "application_uid": 501,
        "target": "two disposable network namespaces, fixed192.0.2.1/24↔192.0.2.2/24 Ethernet MAC pair, actual DNS/TLS1.3/HTTP/TCP/kernel/PCAP",
        "assumptions": [
            "Fixed public test PKI; private key never exported",
            "Native tuple/UUID/header and syscall ownership joins; no timestamp-proximity causality",
            "PCAP CLOCK_REALTIME and application CLOCK_MONOTONIC stay separate",
            "Virtual Ethernet only; no physical PHY or production claim",
        ],
        "negative_controls": [
            "types",
            "units",
            "ordering",
            "clocks",
            "trace_completeness",
            "dependency_identities",
        ],
        "prespecified_qualification": False,
        "admission_policy": "Final qualification requires exact original NativeCohortCompositionIntent and NativeCohortAdmission before execution",
        "source_clauses": [
            {
                "url": "https://www.rfc-editor.org/rfc/rfc1035.html#section-4.1.1",
                "clause": "bounded DNS ID/question/RCODE correspondence",
            },
            {
                "url": "https://www.rfc-editor.org/rfc/rfc8446.html#section-4.4",
                "clause": "declared TLS1.3 native peer authentication checks",
            },
            {
                "url": "https://www.rfc-editor.org/rfc/rfc9110.html#section-15",
                "clause": "HTTP status semantics; idempotency is a separate project contract",
            },
            {
                "url": "https://www.man7.org/linux/man-pages/man7/network_namespaces.7.html",
                "clause": "independent network stacks and virtual Ethernet communication",
            },
        ],
    }
