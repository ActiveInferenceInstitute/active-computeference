"""Actual OpenSSL TLS1.3 handshakes and authenticated-record replay in the VM.

MemoryBIO exercises the native cryptographic protocol, without conflating it
with a TCP or packet timing measurement. Socket composition is assessed elsewhere.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import ssl
import time
from pathlib import Path

from active_computeference.lab import is_guest

from .oracles import authorization, tls_verification_class
from .tls_evidence import context_record, error_record, replay_evidence


def make_pki(path: Path, run) -> dict:
    openssl = shutil.which("openssl")
    if openssl is None:
        raise FileNotFoundError("native OpenSSL is unavailable")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    commands = []

    def invoke(arguments):
        result = run([openssl, *arguments], timeout=15, cwd=path)
        commands.append(result)
        (path / ("command-" + str(len(commands)) + ".json")).write_text(json.dumps(result, sort_keys=True))
        if result.get("returncode") != 0 or result.get("output_truncated") is not False:
            raise RuntimeError("fixed test PKI generation failed")

    for name in ("ca", "untrusted"):
        invoke(
            [
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-keyout",
                name + ".key",
                "-out",
                name + ".crt",
                "-days",
                "2",
                "-subj",
                "/CN=computeference-" + name,
                "-addext",
                "basicConstraints=critical,CA:TRUE",
                "-addext",
                "keyUsage=critical,keyCertSign,cRLSign",
            ]
        )
    (path / "index.txt").write_text("")
    (path / "serial").write_text("1000\n")
    (path / "certs").mkdir()
    config = """[ca]
default_ca=lab
[lab]
database=INDEX
serial=SERIAL
new_certs_dir=CERTS
certificate=CA
private_key=KEY
default_md=sha256
default_days=2
policy=names
x509_extensions=server
[names]
commonName=supplied
[server]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:service.gnn.test
[client]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=clientAuth
"""
    for name, value in (
        ("INDEX", "index.txt"),
        ("SERIAL", "serial"),
        ("CERTS", "certs"),
        ("CA", "ca.crt"),
        ("KEY", "ca.key"),
    ):
        config = config.replace("=" + name + "\n", "=" + str(path / value) + "\n")
    (path / "ca.cnf").write_text(config)
    for name, subject in (
        ("server", "service.gnn.test"),
        ("expired", "expired.gnn.test"),
        ("writer", "writer"),
        ("reader", "reader"),
    ):
        invoke(
            [
                "req",
                "-new",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-keyout",
                name + ".key",
                "-out",
                name + ".csr",
                "-subj",
                "/CN=" + subject,
            ]
        )
        dates = ["-startdate", "20200101000000Z", "-enddate", "20200102000000Z"] if name == "expired" else []
        invoke(
            [
                "ca",
                "-batch",
                "-config",
                "ca.cnf",
                "-in",
                name + ".csr",
                "-out",
                name + ".crt",
                "-extensions",
                "client" if name in ("writer", "reader") else "server",
                *dates,
            ]
        )
    invoke(
        [
            "req",
            "-new",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-keyout",
            "rogue.key",
            "-out",
            "rogue.csr",
            "-subj",
            "/CN=writer",
        ]
    )
    invoke(
        [
            "x509",
            "-req",
            "-in",
            "rogue.csr",
            "-CA",
            "untrusted.crt",
            "-CAkey",
            "untrusted.key",
            "-CAcreateserial",
            "-out",
            "rogue.crt",
            "-days",
            "2",
            "-extfile",
            "ca.cnf",
            "-extensions",
            "client",
        ]
    )
    for key in path.glob("*.key"):
        key.chmod(0o600)
    public = {
        p.name: {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "pem": p.read_text()}
        for p in path.glob("*.crt")
    }
    return {
        "commands": commands,
        "public_certificates": public,
        "private_material": "retained only in private guest scratch; never an exported artifact",
    }


def _contexts(path, *, certificate="server", trusted="ca", hostname="service.gnn.test"):
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = server.maximum_version = ssl.TLSVersion.TLSv1_3
    server.load_cert_chain(path / (certificate + ".crt"), path / (certificate + ".key"))
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.minimum_version = client.maximum_version = ssl.TLSVersion.TLSv1_3
    client.load_verify_locations(path / (trusted + ".crt"))
    sin, sout, cin, cout = (ssl.MemoryBIO() for _ in range(4))
    return (
        server.wrap_bio(sin, sout, server_side=True),
        client.wrap_bio(cin, cout, server_hostname=hostname),
        sin,
        sout,
        cin,
        cout,
        {
            "server": context_record(
                server,
                role="memorybio-server",
                factory="SSLContext(PROTOCOL_TLS_SERVER)",
                certificate_sha256=hashlib.sha256((path / (certificate + ".crt")).read_bytes()).hexdigest(),
                trust_anchor_sha256=None,
                runtime=ssl.OPENSSL_VERSION,
            ),
            "client": context_record(
                client,
                role="memorybio-client",
                factory="SSLContext(PROTOCOL_TLS_CLIENT)",
                certificate_sha256=None,
                trust_anchor_sha256=hashlib.sha256((path / (trusted + ".crt")).read_bytes()).hexdigest(),
                runtime=ssl.OPENSSL_VERSION,
            ),
        },
    )


def handshake(path, *, certificate="server", trusted="ca", hostname="service.gnn.test"):
    server, client, sin, sout, cin, cout, contexts = _contexts(
        path, certificate=certificate, trusted=trusted, hostname=hostname
    )
    done, transcript, error = set(), [], None
    for _ in range(32):
        for role, endpoint in (("client", client), ("server", server)):
            if role in done:
                continue
            try:
                endpoint.do_handshake()
                done.add(role)
            except ssl.SSLWantReadError:
                pass
            except ssl.SSLError as failure:
                error = {
                    "role": role,
                    "type": type(failure).__name__,
                    "reason": failure.reason,
                    "verify_code": getattr(failure, "verify_code", None),
                    "message": str(failure),
                }
                return {
                    "outcome": "rejected",
                    "error": error,
                    "transcript": transcript,
                    "contexts": contexts,
                }, None
        for role, outgoing, incoming in (("client", cout, sin), ("server", sout, cin)):
            if outgoing.pending:
                raw = outgoing.read()
                transcript.append(
                    {
                        "direction": role,
                        "bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "ciphertext_b64": base64.b64encode(raw).decode(),
                    }
                )
                incoming.write(raw)
        if len(done) == 2:
            return {
                "outcome": "accepted",
                "error": None,
                "version": client.version(),
                "cipher": client.cipher(),
                "contexts": contexts,
                "transcript": transcript,
            }, (server, client, sin, sout, cin, cout)
    raise RuntimeError("bounded native TLS handshake did not converge")


def record_replay(path) -> dict:
    outcome, endpoints = handshake(path)
    if endpoints is None:
        raise RuntimeError("positive TLS control failed before replay")
    server, client, sin, _, _, cout = endpoints
    payload = b"computeference-controlled-record"
    written = client.write(payload)
    record = cout.read()
    first_input_written = sin.write(record)
    first = server.read(4096)
    replay_input_written = sin.write(record)
    try:
        second = server.read(4096)
        replay_error = None
        replay_read_outcome = "plaintext-returned"
    except ssl.SSLError as failure:
        second = None
        replay_error = error_record(failure)
        replay_read_outcome = (
            "needs-input"
            if isinstance(failure, ssl.SSLWantReadError)
            else "needs-output"
            if isinstance(failure, ssl.SSLWantWriteError)
            else "terminal-error"
        )
    return {
        "handshake": outcome,
        "written": written,
        "first_plaintext_b64": base64.b64encode(first).decode(),
        "first_ciphertext_b64": base64.b64encode(record).decode(),
        "first_ciphertext_sha256": hashlib.sha256(record).hexdigest(),
        "replayed_ciphertext_b64": base64.b64encode(record).decode(),
        "replayed_ciphertext_sha256": hashlib.sha256(record).hexdigest(),
        "first_input_written": first_input_written,
        "replay_input_written": replay_input_written,
        "replay_read_outcome": replay_read_outcome,
        "second_plaintext_b64": base64.b64encode(second).decode() if second is not None else None,
        "replay_error": replay_error,
        "reference_plaintext_sha256": hashlib.sha256(payload).hexdigest(),
        "first_plaintext_sha256": hashlib.sha256(first).hexdigest(),
        "scope": "duplicate authenticated TLS1.3 record under incremented sequence number, not early-data replay",
    }


def collect(path: Path, run, group: str, count: int = 64) -> dict:
    if not is_guest():
        raise PermissionError("native TLS experiments require the dedicated VM")
    if group not in ("fit", "validation", "heldout") or type(count) is not int or not 16 <= count <= 256:
        raise ValueError("one fixed phase and bounded TLS trial count required")
    pki = make_pki(path / "pki", run)
    positive, _ = handshake(path / "pki")
    observations, trials = [], []
    choices = [
        ("hostname", {"hostname": "wrong.gnn.test"}),
        ("untrusted", {"trusted": "untrusted"}),
        ("expired", {"certificate": "expired"}),
    ]
    offset = (0, 1, 2)[("fit", "validation", "heldout").index(group)]
    for index in range(count):
        expected, arguments = choices[(index + offset) % len(choices)]
        started = time.monotonic_ns()
        outcome, _ = handshake(path / "pki", **arguments)
        observed = tls_verification_class(outcome["error"])
        trials.append(
            {
                "index": index,
                "invalid_credential_class": expected,
                "observed_verification_class": observed,
                "started_ns": str(started),
                "completed_ns": str(time.monotonic_ns()),
                "native": outcome,
            }
        )
        observations.append(
            {
                "index": index,
                "invalid_credential_accept": int(observed == "accepted"),
                "native_error": outcome["error"],
                "expected_rejection_class": expected,
                "observed_rejection_class": observed,
            }
        )
    replay = record_replay(path / "pki")
    consumed, policy = set(), []
    for subject, action, nonce in (
        ("reader", "increment", "a"),
        ("writer", "read", "b"),
        ("writer", "increment", "c"),
        ("writer", "increment", "c"),
    ):
        status, commit = authorization(subject, action, nonce, consumed)
        # This is a policy reference only. The live service independently enforces
        # the same declared rule; do not label this reference as an access test.
        if commit:
            consumed.add(nonce)
        policy.append({"subject": subject, "action": action, "nonce": nonce, "reference_status": status})
    result = {
        "schema_version": "active-computeference.native-tls.v1",
        "profile_id": "S09",
        "group": group,
        "openssl_runtime": ssl.OPENSSL_VERSION,
        "pki": pki,
        "positive_control": positive,
        "trials": trials,
        "observations": observations,
        "record_replay": replay,
        "authorization_policy_reference": policy,
        "native_measurement_complete": positive["outcome"] == "accepted" and len(trials) == count,
        "native_conformance": positive["outcome"] == "accepted"
        and all(t["invalid_credential_class"] == t["observed_verification_class"] for t in trials)
        and replay_evidence(replay)["passed"],
        "limitations": [
            "MemoryBIO isolates native TLS cryptography; no TCP timing or early-data anti-replay claim.",
            "Live authorization, application nonce replay and socket composition are separate native cases.",
        ],
    }
    (path / "tls-result.json").write_text(json.dumps(result, sort_keys=True))
    return result
