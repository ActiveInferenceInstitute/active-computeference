"""Small real guest probes, run in a separately admitted Linux VM process.

These probes return their bounded assertions and explicit omissions. They are
neither complete upstream suites nor whole-layer conformance certificates.
"""

from __future__ import annotations

import ctypes
import errno
import hashlib
import http.server
import importlib.metadata
import json
import mmap
import os
import platform
import shutil
import socket
import ssl
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .distributed import probe_etcd, probe_k3s, probe_quic
from .microarchitecture import probe_gem5
from .networking import probe_frr_routing, probe_ns3_link
from .references import probe_firmware, probe_nested_kvm, probe_replay, probe_virtio_mmio
from .spike import probe_spike

if __name__ == "__main__":
    # References import the canonical name lazily; keep one exception/helper identity.
    sys.modules.setdefault("active_computeference.native.probes", sys.modules[__name__])


class ProbeUnavailable(RuntimeError):
    pass


def _check(assertion: str, passed: bool) -> dict[str, Any]:
    return {"assertion": assertion, "passed": bool(passed)}


def _tool(name: str) -> str:
    executable = shutil.which(name)
    if executable is None:
        raise ProbeUnavailable(f"required native tool is unavailable: {name}")
    return executable


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def probe_rv32i(path: Path, run: Callable) -> dict[str, Any]:
    clang, qemu = _tool("clang"), _tool("qemu-system-riscv32")
    # QEMU virt's test finisher reports pass at 0x100000. No host device access.
    source = r""".section .text
.globl _start
_start:
 li t0,-1
 addi t1,t0,1
 bnez t1,fail
 slti t1,t0,0
 li t2,1
 bne t1,t2,fail
 srli t1,t0,31
 bne t1,t2,fail
 srai t1,t0,31
 bne t1,t0,fail
 la t3,scratch
 sw t0,0(t3)
 lbu t1,0(t3)
 li t2,255
 bne t1,t2,fail
 lh t1,0(t3)
 bne t1,t0,fail
 fence rw,rw
 li t0,0x100000
 li t1,0x5555
 sw t1,0(t0)
1: j 1b
fail:
 li t0,0x100000
 li t1,0x13333
 sw t1,0(t0)
2: j 2b
.section .data
.balign 4
scratch: .word 0
"""
    assembly, executable = path / "rv32i.S", path / "rv32i.elf"
    assembly.write_text(source)
    compiled = run(
        [
            clang,
            "--target=riscv32-none-elf",
            "-march=rv32i",
            "-mabi=ilp32",
            "-nostdlib",
            "-fuse-ld=lld",
            "-Wl,-Ttext=0x80000000",
            str(assembly),
            "-o",
            str(executable),
        ],
        timeout=20,
    )
    if compiled["outcome"] != "passed":
        return {
            "assertions": [_check("independent RV32I fixture compiles", False)],
            "scope": "compiler/toolchain fixture admission",
        }
    result = run(
        [
            qemu,
            "-machine",
            "virt",
            "-nographic",
            "-bios",
            "none",
            "-kernel",
            str(executable),
            "-m",
            "32M",
            "-smp",
            "1",
        ],
        timeout=10,
    )
    comparison = probe_spike(path, run)
    return {
        "assertions": [
            _check(
                "independent RV32I arithmetic/sign-extension/memory/fence fixture reaches pass finisher",
                result["outcome"] == "passed",
            ),
            *comparison["assertions"],
        ],
        "scope": "bounded QEMU finisher plus all-40-mnemonic U-mode exact Spike step/register/memory/trap differential; complete ISA/physical/timing qualification remains separate",
        "target_kind": "reference",
        "evidence_plane": "reference-comparison",
        "fixture_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "independent_spike_comparison": comparison,
    }


def probe_alternative_isa(path: Path, run: Callable) -> dict[str, Any]:
    clang = _tool("clang")
    checks = []
    fixtures = [
        (
            "x86_64-linux-gnu",
            "qemu-x86_64",
            ".globl _start\n_start:\n mov $-1,%rax\n add $1,%rax\n jne fail\n mov $60,%rax\n xor %rdi,%rdi\n syscall\nfail:\n mov $60,%rax\n mov $1,%rdi\n syscall\n",
        ),
        (
            "aarch64-linux-gnu",
            "qemu-aarch64",
            ".globl _start\n_start:\n mov x0,#-1\n adds x0,x0,#1\n b.ne fail\n mov x8,#93\n svc #0\nfail:\n mov x0,#1\n mov x8,#93\n svc #0\n",
        ),
    ]
    for target, binary, source in fixtures:
        qemu = _tool(binary)
        assembly, executable = path / f"{target}.S", path / f"{target}.elf"
        assembly.write_text(source)
        compiled = run(
            [
                clang,
                "--target=" + target,
                "-nostdlib",
                "-static",
                "-fuse-ld=lld",
                str(assembly),
                "-o",
                str(executable),
            ],
            timeout=20,
        )
        executed = run([qemu, str(executable)], timeout=5) if compiled["outcome"] == "passed" else compiled
        checks.append(
            _check(f"{target}: native integer wrap and controlled exit", executed["outcome"] == "passed")
        )
    return {
        "assertions": checks,
        "scope": "one bounded integer fixture per architecture, no cross-ISA semantic equivalence claim",
        "target_kind": "emulated",
        "evidence_plane": "simulator-comparison",
    }


def probe_herd(path: Path, run: Callable) -> dict[str, Any]:
    tool = _tool("herd7")
    litmus = path / "SB.litmus"
    litmus.write_text(
        "RISCV SB\n{ x=0; y=0; 0:x1=x; 0:x3=y; 1:x1=y; 1:x3=x; }\nP0 | P1 ;\nli x2,1 | li x2,1 ;\nsw x2,0(x1) | sw x2,0(x1) ;\nlw x4,0(x3) | lw x4,0(x3) ;\nexists (0:x4=0 /\\ 1:x4=0)\n"
    )
    result = run([tool, "-model", "riscv.cat", str(litmus)], timeout=20)
    return {
        "assertions": [
            _check(
                "selected RVWMO store-buffer litmus admits independent outcome enumeration",
                result["outcome"] == "passed" and "Observation" in result["stdout"],
            )
        ],
        "scope": "one bounded RVWMO litmus, source model identity admission still required",
        "evidence_plane": "semantic-test",
        "target_kind": "reference",
    }


def probe_syscalls(path: Path, run: Callable) -> dict[str, Any]:
    descriptor, writer = os.pipe()
    os.write(writer, b"gnn\x00syscall")
    os.close(writer)
    received = os.read(descriptor, 64)
    eof = os.read(descriptor, 1)
    os.close(descriptor)
    bad_fd = False
    try:
        os.read(-1, 1)
    except OSError as error:
        bad_fd = error.errno == errno.EBADF
    file = path / "descriptor"
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.write(fd, b"lifecycle")
    os.close(fd)
    return {
        "assertions": [
            _check("pipe preserves exact bytes and EOF", received == b"gnn\x00syscall" and eof == b""),
            _check("invalid descriptor reports EBADF", bad_fd),
            _check("file descriptor lifecycle preserves bytes", file.read_bytes() == b"lifecycle"),
        ],
        "scope": "real guest pipe/read/write/open/close/errno observations; selected LTP and Linux ABI coverage remains pending",
    }


def probe_scheduler(path: Path, run: Callable) -> dict[str, Any]:
    samples = []
    for _ in range(32):
        start = time.monotonic_ns()
        os.sched_yield()
        samples.append(time.monotonic_ns() - start)
    return {
        "assertions": [
            _check("observed monotonic yield intervals are nonnegative", all(x >= 0 for x in samples))
        ],
        "measurements": {
            "yield_duration_ns": samples,
            "policy": os.sched_getscheduler(0),
            "affinity": sorted(os.sched_getaffinity(0)),
        },
        "scope": "32 guest sched_yield calls; intervals include Python overhead, not wake-to-run/fairness bounds",
    }


def probe_virtual_memory(path: Path, run: Callable) -> dict[str, Any]:
    page = mmap.mmap(-1, mmap.PAGESIZE, prot=mmap.PROT_READ | mmap.PROT_WRITE)
    page[:4] = b"GNNU"
    address = ctypes.addressof(ctypes.c_char.from_buffer(page))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mprotect.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    protected = libc.mprotect(address, mmap.PAGESIZE, mmap.PROT_READ) == 0
    restored = libc.mprotect(address, mmap.PAGESIZE, mmap.PROT_READ | mmap.PROT_WRITE) == 0
    read_back = page[:4]
    page.close()
    # The fault is confined to a subprocess in the dedicated guest; no host access.
    code = "import ctypes,mmap,resource;resource.setrlimit(resource.RLIMIT_CORE,(0,0));m=mmap.mmap(-1,mmap.PAGESIZE);a=ctypes.addressof(ctypes.c_char.from_buffer(m));l=ctypes.CDLL(None);l.mprotect.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_int];assert l.mprotect(a,mmap.PAGESIZE,1)==0;ctypes.memset(a,1,1)"
    fault = run([sys.executable, "-I", "-c", code], timeout=5)
    return {
        "assertions": [
            _check(
                "mprotect accepts reversible page permissions",
                protected and restored and read_back == b"GNNU",
            ),
            _check("write to guest read-only page faults in isolated child", fault.get("returncode") == -11),
        ],
        "scope": "anonymous page access/protection checks; no page-table reconstruction, TLB or DMA guarantee",
    }


def probe_filesystem(path: Path, run: Callable) -> dict[str, Any]:
    source, destination = path / "before", path / "after"
    data = b"native filesystem state\x00\xff" * 128
    with source.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    source.rename(destination)
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return {
        "assertions": [
            _check(
                "write/fsync/rename/directory-fsync retains exact reopened bytes",
                destination.read_bytes() == data and not source.exists(),
            )
        ],
        "measurements": {
            "filesystem_device": destination.stat().st_dev,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        "scope": "scratch-directory namespace and acknowledged fsync test; no power-loss/crash-recovery proof",
    }


def probe_fio(path: Path, run: Callable) -> dict[str, Any]:
    result = run(
        [
            _tool("fio"),
            "--name=gnn-verification",
            "--filename=" + str(path / "fio.data"),
            "--rw=write",
            "--size=1m",
            "--bs=4k",
            "--ioengine=sync",
            "--verify=sha256",
            "--do_verify=1",
            "--direct=0",
            "--numjobs=1",
            "--output-format=json",
        ],
        timeout=30,
    )
    try:
        measured = json.loads(result["stdout"])
        jobs = measured["jobs"]
        passed = bool(jobs) and all(job.get("error") == 0 for job in jobs)
    except (json.JSONDecodeError, KeyError, TypeError):
        measured, passed = {}, False
    return {
        "assertions": [
            _check(
                "fio verifies 1 MiB scratch-file data with SHA-256", result["outcome"] == "passed" and passed
            )
        ],
        "measurements": measured,
        "scope": "buffered file workload on virtual guest storage; not NVMe command or power-loss conformance",
    }


def probe_permissions(path: Path, run: Callable) -> dict[str, Any]:
    file = path / "private"
    file.write_bytes(b"secret-fixture-not-a-real-secret")
    file.chmod(0)
    code = (
        "import os,sys;"
        + ("os.setgid(65534);os.setuid(65534);" if os.getuid() == 0 else "")
        + "\ntry:\n open(sys.argv[1],'rb').read()\nexcept PermissionError:\n print('DENIED')\nelse:\n print('UNEXPECTED_ACCESS');raise SystemExit(1)"
    )
    result = run([sys.executable, "-I", "-c", code, str(file)], timeout=5)
    file.chmod(0o600)
    status = Path("/proc/self/status").read_text()
    return {
        "assertions": [
            _check(
                "unauthorized guest process cannot read scratch file",
                result["outcome"] == "passed" and "DENIED" in result["stdout"],
            )
        ],
        "measurements": {
            "effective_uid": os.geteuid(),
            "capability_fields": [
                line for line in status.splitlines() if line.startswith(("Cap", "NoNewPrivs", "Seccomp"))
            ],
        },
        "scope": "bounded Linux discretionary-access test, not formal kernel assurance or side-channel proof",
    }


def probe_compiler(path: Path, run: Callable) -> dict[str, Any]:
    compiler = _tool("clang")
    source, executable = path / "defined.c", path / "defined"
    source.write_text(
        '#include <stdint.h>\n#include <stdio.h>\nint main(void){uint32_t a=UINT32_MAX,b=a+1; uint32_t c=(a>>31); printf("%u %u\\n",(unsigned)b,(unsigned)c);return b!=0 || c!=1;}\n'
    )
    compiled = run(
        [compiler, "-std=c17", "-O2", "-Wall", "-Werror", str(source), "-o", str(executable)], timeout=15
    )
    result = run([str(executable)], timeout=5) if compiled["outcome"] == "passed" else compiled
    return {
        "assertions": [
            _check(
                "compiled defined-width unsigned arithmetic agrees with independent expected output",
                result["outcome"] == "passed" and result["stdout"].strip() == "0 1",
            )
        ],
        "scope": "one defined-behavior C17 fixture on guest ABI; Csmith/Alive2 coverage pending",
    }


def probe_jvm(path: Path, run: Callable) -> dict[str, Any]:
    source = path / "Probe.java"
    source.write_text(
        'public class Probe {public static void main(String[]args){long x=0;for(int i=0;i<100000;i++)x+=i;byte[] a=new byte[1048576];a[0]=42;System.out.println(x+":"+a[0]);}}'
    )
    compiled = run([_tool("javac"), str(source)], timeout=20)
    result = (
        run([_tool("java"), "-Xms16m", "-Xmx32m", "-cp", str(path), "Probe"], timeout=15)
        if compiled["outcome"] == "passed"
        else compiled
    )
    return {
        "assertions": [
            _check(
                "JVM bytecode loop/allocation yields exact observable result",
                result["outcome"] == "passed" and result["stdout"].strip() == "4999950000:42",
            )
        ],
        "scope": "fresh guest JVM bytecode/allocation smoke workload; DaCapo, collector tails and SE25-specific coverage pending",
    }


def probe_wasm(path: Path, run: Callable) -> dict[str, Any]:
    module = path / "add.wat"
    module.write_text('(module (func (export "main") (result i32) i32.const 2147483647 i32.const 1 i32.add))')
    result = run([_tool("wasmtime"), "run", "--invoke", "main", str(module)], timeout=15)
    return {
        "assertions": [
            _check(
                "Wasm i32 addition preserves bitvector overflow",
                result["outcome"] == "passed" and result["stdout"].strip() == "-2147483648",
            )
        ],
        "scope": "one core integer module, no WASI/browser/Core3.0 feature claim",
    }


def probe_link(path: Path, run: Callable) -> dict[str, Any]:
    result = run([_tool("ip"), "-j", "link", "show"], timeout=5)
    try:
        links = json.loads(result["stdout"])
    except json.JSONDecodeError:
        links = []
    return {
        "assertions": [
            _check(
                "guest kernel exposes typed network link inventory",
                result["outcome"] == "passed" and any(x.get("ifname") == "lo" for x in links),
            )
        ],
        "measurements": {"links": links},
        "scope": "guest virtual link state observation; Ethernet/Wi-Fi/PHY conformance and calibration unavailable",
    }


def probe_routing(path: Path, run: Callable) -> dict[str, Any]:
    result = run([_tool("ip"), "-j", "-6", "route", "show", "table", "all"], timeout=5)
    try:
        routes = json.loads(result["stdout"])
    except json.JSONDecodeError:
        routes = None
    return {
        "assertions": [
            _check(
                "guest IPv6 routing table can be observed without mutation",
                result["outcome"] == "passed" and isinstance(routes, list),
            )
        ],
        "measurements": {"routes": routes},
        "scope": "read-only guest IPv6 table; forwarding/BGP policy/native RFC coverage pending",
    }


def probe_transport(path: Path, run: Callable) -> dict[str, Any]:
    payload = bytes(range(256)) * 16
    errors: list[str] = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(4)

        def echo() -> None:
            try:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(3)
                    while data := connection.recv(113):
                        connection.sendall(data)
            except OSError as error:
                errors.append(type(error).__name__)

        thread = threading.Thread(target=echo, daemon=True)
        thread.start()
        begin = time.monotonic_ns()
        with socket.create_connection(listener.getsockname(), timeout=3) as client:
            client.sendall(payload[:17])
            client.sendall(payload[17:])
            client.shutdown(socket.SHUT_WR)
            received = bytearray()
            while data := client.recv(127):
                received.extend(data)
        elapsed = time.monotonic_ns() - begin
        thread.join(timeout=4)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(2)
        udp.sendto(b"one-datagram", udp.getsockname())
        datagram, _ = udp.recvfrom(128)
    return {
        "assertions": [
            _check(
                "TCP preserves exact byte stream under fragmented sends/receives",
                received == payload and not errors,
            ),
            _check("UDP preserves one local datagram boundary", datagram == b"one-datagram"),
        ],
        "measurements": {"tcp_roundtrip_ns": elapsed, "bytes": len(payload)},
        "scope": "one loopback TCP/UDP transaction, no packetdrill conformance or congestion/loss calibration",
    }


def probe_dns(path: Path, run: Callable) -> dict[str, Any]:
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 0))
    udp.settimeout(5)

    def respond() -> None:
        try:
            data, address = udp.recvfrom(512)
            # Fixed synthetic authoritative A answer; no upstream DNS traffic.
            question = data[12:]
            answer = (
                data[:2]
                + struct.pack("!HHHHH", 0x8180, 1, 1, 0, 0)
                + question
                + b"\xc0\x0c"
                + struct.pack("!HHIH", 1, 1, 60, 4)
                + socket.inet_aton("192.0.2.42")
            )
            udp.sendto(answer, address)
        finally:
            udp.close()

    thread = threading.Thread(target=respond, daemon=True)
    thread.start()
    port = udp.getsockname()[1]
    result = run(
        [
            _tool("dig"),
            "@127.0.0.1",
            "-p",
            str(port),
            "fixture.invalid",
            "A",
            "+short",
            "+tries=1",
            "+time=2",
            "+noedns",
        ],
        timeout=5,
    )
    thread.join(timeout=5)
    return {
        "assertions": [
            _check(
                "independent dig client decodes exact local DNS A response",
                result["outcome"] == "passed" and result["stdout"].strip() == "192.0.2.42",
            )
        ],
        "scope": "fixed local DNS exchange; recursive cache/TTL/security and NTP calibration pending",
    }


def _certificate(path: Path, run: Callable) -> tuple[Path, Path]:
    certificate, key = path / "certificate.pem", path / "private-key.pem"
    result = run(
        [
            _tool("openssl"),
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-days",
            "1",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
        ],
        timeout=15,
    )
    if result["outcome"] != "passed":
        raise ProbeUnavailable("scratch test certificate generation failed")
    key.chmod(0o600)
    return certificate, key


def probe_tls(path: Path, run: Callable) -> dict[str, Any]:
    certificate, key = _certificate(path, run)
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = server_context.maximum_version = ssl.TLSVersion.TLSv1_3
    server_context.load_cert_chain(certificate, key)
    errors: list[str] = []
    protocols: list[str] = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(2)
        listener.settimeout(5)

        def serve() -> None:
            for _ in range(2):
                try:
                    connection, _ = listener.accept()
                    with connection:
                        with server_context.wrap_socket(connection, server_side=True) as tls:
                            protocols.append(tls.version())
                            tls.sendall(tls.recv(128))
                except (ssl.SSLError, OSError) as error:
                    errors.append(type(error).__name__)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client_context = ssl.create_default_context(cafile=str(certificate))
        client_context.minimum_version = client_context.maximum_version = ssl.TLSVersion.TLSv1_3
        with socket.create_connection(listener.getsockname(), timeout=3) as connection:
            with client_context.wrap_socket(connection, server_hostname="localhost") as client:
                client.sendall(b"authenticated-echo")
                echoed = client.recv(128)
        rejected = False
        with socket.create_connection(listener.getsockname(), timeout=3) as connection:
            try:
                with client_context.wrap_socket(connection, server_hostname="wrong.invalid"):
                    pass
            except ssl.SSLCertVerificationError:
                rejected = True
        thread.join(timeout=5)
    return {
        "assertions": [
            _check(
                "TLS1.3 authenticated local channel preserves payload",
                echoed == b"authenticated-echo" and protocols == ["TLSv1.3"],
            ),
            _check("hostname-mismatched certificate rejected", rejected),
        ],
        "measurements": {"ssl_library": ssl.OPENSSL_VERSION, "expected_server_errors": errors},
        "scope": "ephemeral local test PKI and two TLS1.3 handshakes; no live secrets, OAuth/authorization or general security proof",
    }


def probe_http(path: Path, run: Callable) -> dict[str, Any]:
    state = {"counter": 0, "keys": set()}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            key = self.headers.get("Idempotency-Key")
            if key not in state["keys"]:
                state["counter"] += 1
                state["keys"].add(key)
            body = json.dumps({"counter": state["counter"]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    outputs = []
    try:
        for _ in range(2):
            result = run(
                [
                    _tool("curl"),
                    "--silent",
                    "--show-error",
                    "--fail",
                    "--max-time",
                    "3",
                    "--noproxy",
                    "*",
                    "-X",
                    "POST",
                    "-H",
                    "Idempotency-Key: fixed-fixture-key",
                    f"http://127.0.0.1:{server.server_port}/increment",
                ],
                timeout=5,
            )
            outputs.append(json.loads(result["stdout"]) if result["outcome"] == "passed" else {})
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    return {
        "assertions": [
            _check(
                "two HTTP retries share one application side effect",
                outputs == [{"counter": 1}, {"counter": 1}],
            )
        ],
        "scope": "declared local HTTP1 application idempotency fixture, not arbitrary HTTP2/3/service behavior",
    }


def probe_postgresql(path: Path, run: Callable) -> dict[str, Any]:
    _tool("psql")
    helper = _tool("pg_virtualenv")
    script = "BEGIN ISOLATION LEVEL SERIALIZABLE; CREATE TABLE gnn_probe(k integer primary key,v integer); INSERT INTO gnn_probe VALUES(1,42); COMMIT; SELECT v FROM gnn_probe WHERE k=1;"
    result = run([helper, "psql", "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", script], timeout=40)
    return {
        "assertions": [
            _check(
                "real isolated PostgreSQL serializable commit/query returns exact row",
                result["outcome"] == "passed" and "42" in result["stdout"].splitlines(),
            )
        ],
        "scope": "isolated PostgreSQL basic transaction fixture, no SQLite substitution or isolation/crash certification",
    }


def probe_rocksdb(path: Path, run: Callable) -> dict[str, Any]:
    tool = _tool("ldb")
    options = ["--db=" + str(path / "rocksdb"), "--create_if_missing"]
    put = run([tool, *options, "put", "gnn-key", "exact-value-42"], timeout=10)
    get = run([tool, "--db=" + str(path / "rocksdb"), "get", "gnn-key"], timeout=10)
    return {
        "assertions": [
            _check(
                "real RocksDB put/get preserves exact value across tool processes",
                put["outcome"] == get["outcome"] == "passed" and get["stdout"].strip() == "exact-value-42",
            )
        ],
        "scope": "bounded native RocksDB reopen/value fixture, not TTL, transactional, cache or compaction calibration",
    }


def probe_observability(path: Path, run: Callable) -> dict[str, Any]:
    try:
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    except ImportError as error:
        raise ProbeUnavailable("required native Python opentelemetry-sdk is unavailable") from error
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("active-computeference.native-fixture")
    with tracer.start_as_current_span("parent") as parent:
        with tracer.start_as_current_span("child"):
            pass
    provider.force_flush(timeout_millis=1000)
    spans = exporter.get_finished_spans()
    child = next((span for span in spans if span.name == "child"), None)
    expected = parent.get_span_context()
    checks = [
        _check("known parent and child spans exported exactly once", len(spans) == 2 and child is not None),
        _check(
            "explicit causal trace context propagates to child",
            child is not None
            and child.parent.span_id == expected.span_id
            and child.context.trace_id == expected.trace_id,
        ),
    ]
    provider.shutdown()
    return {
        "assertions": checks,
        "measurements": {
            "sdk_version": importlib.metadata.version("opentelemetry-sdk"),
            "exported_spans": len(spans),
        },
        "scope": "known in-memory OTel span accounting, no sampled distributed causality or collector saturation claim",
    }


def probe_virtualization(path: Path, run: Callable) -> dict[str, Any]:
    import fcntl

    try:
        fd = os.open("/dev/kvm", os.O_RDWR | os.O_CLOEXEC)
    except OSError as error:
        raise ProbeUnavailable(f"guest KVM API cannot be opened: {error.strerror}") from error
    try:
        api = fcntl.ioctl(fd, 0xAE00, 0)
    finally:
        os.close(fd)
    return {
        "assertions": [_check("nested guest KVM API identifies supported ABI version", api == 12)],
        "measurements": {"kvm_api_version": api, "guest_architecture": platform.machine()},
        "scope": "KVM_GET_API_VERSION capability query only, not vCPU/guest/migration/isolation qualification",
    }


def probe_orchestration(path: Path, run: Callable) -> dict[str, Any]:
    # No implicit access to an operator's kubeconfig or existing cluster.
    tool = _tool("kubectl")
    result = run(
        [tool, "version", "--client", "-o", "json", "--kubeconfig=" + str(path / "nonexistent-kubeconfig")],
        timeout=5,
    )
    return {
        "assertions": [
            _check(
                "selected Kubernetes client reports version without contacting a cluster",
                result["outcome"] == "passed",
            )
        ],
        "scope": "client identity only; lifecycle/watch/reconcile requires an independently admitted disposable cluster",
        "probe_outcome": "unsupported",
    }


def probe_virtio(path: Path, run: Callable) -> dict[str, Any]:
    root = Path("/sys/bus/virtio/devices")
    if not root.is_dir():
        raise ProbeUnavailable("guest exposes no Virtio sysfs device inventory")
    devices = []
    for device in sorted(root.iterdir())[:64]:
        fields = {}
        for name in ("device", "vendor", "status", "features", "modalias"):
            try:
                fields[name] = (device / name).read_text()[:4096].strip()
            except OSError:
                fields[name] = None
        devices.append({"device_id": device.name, **fields})
    return {
        "assertions": [
            _check(
                "Virtio devices expose stable typed device identifiers",
                bool(devices) and all(x.get("device") for x in devices),
            )
        ],
        "measurements": {"devices": devices},
        "scope": "read-only real virtual-device identity/features; descriptor/queue/reset conformance pending",
    }


def probe_dma_observation(path: Path, run: Callable) -> dict[str, Any]:
    try:
        interrupts = Path("/proc/interrupts").read_text()[:65536]
    except OSError as error:
        raise ProbeUnavailable("guest interrupt counters are unreadable") from error
    groups = Path("/sys/kernel/iommu_groups")
    entries = sorted(x.name for x in groups.iterdir())[:256] if groups.exists() else []
    return {
        "assertions": [_check("guest interrupt metadata can be observed", bool(interrupts.strip()))],
        "measurements": {"interrupt_counters": interrupts, "iommu_group_ids": entries},
        "scope": "guest counter/topology observation; no inferred DMA ownership/visibility or physical IOMMU guarantee",
    }


def _requires_asset(probe: str, tool: str) -> Callable:
    def execute(path: Path, run: Callable) -> dict[str, Any]:
        _tool(tool)
        raise ProbeUnavailable(
            f"{probe} needs an admitted pinned machine/image/workload configuration; no substitute asset selected"
        )

    return execute


PROBES: dict[str, Callable] = {
    "rv32i-spike": probe_spike,
    "rv32i": probe_rv32i,
    "alternative-isa": probe_alternative_isa,
    "gem5": probe_gem5,
    "herd": probe_herd,
    "firmware": probe_firmware,
    "virtio": probe_virtio_mmio,
    "dma-observation": probe_virtio_mmio,
    "replay": probe_replay,
    "syscalls": probe_syscalls,
    "scheduler": probe_scheduler,
    "virtual-memory": probe_virtual_memory,
    "filesystem": probe_filesystem,
    "fio": probe_fio,
    "permissions": probe_permissions,
    "compiler": probe_compiler,
    "jvm": probe_jvm,
    "wasm": probe_wasm,
    "link": probe_ns3_link,
    "routing": probe_frr_routing,
    "transport": probe_transport,
    "quic": probe_quic,
    "dns": probe_dns,
    "tls": probe_tls,
    "http": probe_http,
    "postgresql": probe_postgresql,
    "rocksdb": probe_rocksdb,
    "consensus": probe_etcd,
    "observability": probe_observability,
    "virtualization": probe_nested_kvm,
    "orchestration": probe_k3s,
    "virtio-mmio": probe_virtio_mmio,
    "nested-kvm": probe_nested_kvm,
}


def main() -> None:
    from active_computeference.lab import is_guest

    if not is_guest():
        print(
            json.dumps(
                {
                    "outcome": "unavailable",
                    "reason": "native probes require the explicitly marked dedicated Linux VM",
                }
            )
        )
        raise SystemExit(3)
    if len(sys.argv) != 3 or sys.argv[1] not in PROBES:
        raise SystemExit("expected a registered probe and scratch directory")
    path = Path(sys.argv[2]).resolve()
    if not path.is_dir() or not path.name.startswith("computeference-probe-"):
        raise SystemExit("refusing an unrecognized scratch directory")
    commands = []
    tool_identities = []

    def run(argv: list[str], *, timeout: int = 10) -> dict[str, Any]:
        from active_computeference.stack.harness import run_bounded

        result = run_bounded(argv, timeout=timeout, cwd=path)
        commands.append(result)
        return result

    try:
        from active_computeference.stack.profiles import list_profiles

        aliases = {"virtio-mmio": "virtio", "nested-kvm": "virtualization"}
        selected = next(
            (
                profile
                for profile in list_profiles()
                if profile["bridge"]["probe"] == aliases.get(sys.argv[1], sys.argv[1])
            ),
            None,
        )
        required = selected["bridge"]["required_tools"] if selected else []
        version_arguments = {
            "openssl": ["version"],
            "etcdctl": ["version"],
            "herd7": ["-version"],
            "ip": ["-Version"],
            "quiche-client": ["--help"],
            "spike": ["--help"],
            "vtysh": ["--help"],
        }
        for name in required:
            executable = shutil.which(name)
            if executable:
                identity = run([executable, *version_arguments.get(name, ["--version"])], timeout=3)
                tool_identities.append(
                    {
                        "tool": name,
                        "path": str(Path(executable).resolve()),
                        "executable_sha256": identity["executable_sha256"],
                        "version_observation": identity,
                        "source_admission": "not-inferred-from-version",
                    }
                )
            else:
                tool_identities.append(
                    {"tool": name, "outcome": "unavailable", "reason": "not in guest PATH"}
                )
        result = PROBES[sys.argv[1]](path, run)
        outcome = result.pop("probe_outcome", None) or (
            "passed"
            if result.get("assertions") and all(x["passed"] for x in result["assertions"])
            else "failed"
        )
        result.update({"outcome": outcome, "commands": commands})
    except ProbeUnavailable as error:
        result = {"outcome": "unavailable", "reason": str(error), "commands": commands}
    except Exception as error:
        result = {"outcome": "failed", "reason": f"{type(error).__name__}: {error}", "commands": commands}
    process_receipts = {}
    for receipt in sorted(path.glob("*-process-receipt.json"))[:8]:
        if receipt.stat().st_size <= 1024 * 1024:
            process_receipts[receipt.name] = json.loads(receipt.read_text())
        else:
            process_receipts[receipt.name] = {
                "outcome": "unavailable",
                "reason": "process receipt exceeds bounded result size",
            }
    if process_receipts:
        result["process_receipts"] = process_receipts
    result["tool_identities"] = tool_identities
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
