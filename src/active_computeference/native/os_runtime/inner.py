"""Disposable root Linux fixtures; no outer guest privilege or host mount."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.native.kernel_fixture import prepare_fixture
from active_computeference.paths import project_root
from active_computeference.stack.harness import run_bounded


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_matrix(binary: Path) -> dict:
    if not is_guest():
        raise RuntimeError("native matrix build requires dedicated VM")
    assets = project_root() / "lab/native-assets/os-runtime"
    compiler = shutil.which("gcc") or "/unavailable/gcc"
    header_receipt = run_bounded(
        [compiler, "-std=c17", "-pthread", "-M", str(assets / "os_matrix.c")], timeout=10
    )
    if header_receipt.get("returncode") != 0 or ":" not in header_receipt.get("stdout", ""):
        raise RuntimeError("native compiler header closure unavailable")
    dependencies = header_receipt["stdout"].replace("\\\n", " ").split(":", 1)[1].split()
    dependencies += ["/usr/lib/aarch64-linux-gnu/libc.a", "/usr/lib/aarch64-linux-gnu/libpthread.a"]
    if len(dependencies) > 2048:
        raise RuntimeError("native compiler closure exceeds fixed budget")
    compiler_inputs = {str(Path(path).resolve()): sha(Path(path)) for path in sorted(set(dependencies))}
    compiled = run_bounded(
        [
            compiler,
            "-std=c17",
            "-O2",
            "-Wall",
            "-Wextra",
            "-pthread",
            "-static",
            str(assets / "os_matrix.c"),
            "-o",
            str(binary),
        ],
        timeout=40,
    )
    if compiled["returncode"] != 0:
        raise RuntimeError("native OS workload build failed: " + compiled.get("stderr", ""))
    if compiler_inputs != {path: sha(Path(path)) for path in compiler_inputs}:
        raise RuntimeError("native compiler header/libc closure changed during build")
    return {
        "build": compiled,
        "compiler_header_closure": header_receipt,
        "compiler_input_files": compiler_inputs,
        "native_matrix_binary_sha256": sha(binary),
        "binary": str(binary),
        "workload_source_sha256": sha(assets / "os_matrix.c"),
    }


def build(directory: Path, *, nvme: bool = False) -> dict:
    if not is_guest():
        raise RuntimeError("inner OS fixture execution requires dedicated VM")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    cache = directory / "base"
    cache.mkdir(mode=0o700)
    base = prepare_fixture(cache)
    tree = directory / "tree"
    tree.mkdir(mode=0o700)
    with gzip.open(base["initramfs"], "rb") as stream:
        unpack = subprocess.run(
            ["cpio", "-id", "--no-absolute-filenames"],
            input=stream.read(),
            cwd=tree,
            capture_output=True,
            timeout=30,
        )
    if unpack.returncode:
        raise RuntimeError("inner source initramfs extraction failed")
    assets = project_root() / "lab/native-assets/os-runtime"
    binary = tree / "os-matrix"
    matrix = compile_matrix(binary)
    sources = {}

    def copy(source, destination=None):
        source = Path(source)
        target = tree / str(destination or source).lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        target.chmod(source.stat().st_mode & 0o777)
        sources[str(source)] = {
            "sha256": sha(source),
            "destination": str(target.relative_to(tree)),
            "bytes": source.stat().st_size,
        }

    binaries = ["/usr/bin/fio"] if nvme else []
    for binary_path in binaries:
        copy(binary_path)
        deps = subprocess.run(["ldd", binary_path], capture_output=True, text=True, timeout=5)
        if deps.returncode or "not found" in deps.stdout:
            raise RuntimeError("required inner runtime library missing")
        for dep in set(re.findall(r"(/[A-Za-z0-9_./+-]+)", deps.stdout)):
            copy(dep)
    inner_release = json.loads(
        (project_root() / "lab/native-assets/linux-storage/manifest.json").read_text()
    )["kernel"]["release"]
    modules = (
        subprocess.run(
            ["modprobe", "--show-depends", "--set-version", inner_release, "nvme"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if nvme
        else None
    )
    module_names = []
    if modules is not None and modules.returncode == 0:
        for line in modules.stdout.splitlines():
            if line.startswith("insmod "):
                source = Path(line.split()[1])
                target = tree / "modules" / source.name.removesuffix(".zst")
                target.parent.mkdir(exist_ok=True)
                if source.suffix == ".zst":
                    expanded = subprocess.run(
                        ["zstd", "-dc", str(source)], capture_output=True, timeout=5, check=True
                    ).stdout
                else:
                    expanded = source.read_bytes()
                target.write_bytes(expanded)
                module_names.append("/modules/" + target.name)
                sources[str(source)] = {
                    "sha256": sha(source),
                    "destination": str(target.relative_to(tree)),
                    "expanded_sha256": sha(target),
                    "bytes": source.stat().st_size,
                }
    init = (assets / "init").read_text().replace("@MODULES@", " ".join(module_names))
    (tree / "init").write_text(init)
    (tree / "init").chmod(0o755)
    archive = directory / "os-initramfs.cpio.gz"
    names = ["."] + sorted(str(p.relative_to(tree)) for p in tree.rglob("*"))
    for name in names:
        os.utime(tree / name, (0, 0))
    result = subprocess.run(
        ["cpio", "--null", "-o", "-H", "newc", "--owner=0:0", "--reproducible"],
        input=("\0".join(names) + "\0").encode(),
        cwd=tree,
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError("OS initramfs creation failed")
    with (
        archive.open("xb") as output,
        gzip.GzipFile(filename="", mode="wb", mtime=0, fileobj=output) as stream,
    ):
        stream.write(result.stdout)
    manifest = {
        "schema_version": "1.0.0",
        "base": base,
        "kernel": base["kernel"],
        "kernel_sha256": base["kernel_sha256"],
        "initramfs": str(archive),
        "initramfs_sha256": sha(archive),
        "runtime_files": sources,
        "modules": module_names,
        "build": matrix["build"],
        "compiler_header_closure": matrix["compiler_header_closure"],
        "compiler_input_files": matrix["compiler_input_files"],
        "nvme_profile": nvme,
        "native_matrix_binary_sha256": sha(tree / "os-matrix"),
        "workload_source_sha256": sha(assets / "os_matrix.c"),
        "init_source_sha256": sha(assets / "init"),
        "builder_source_sha256": sha(Path(__file__)),
        "scope": "disposable inner QEMU TCG Linux, root only inside inner guest; outer VM untouched",
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def execute(
    fixture: dict,
    profile_id: str,
    directory: Path,
    *,
    disk: Path | None = None,
    jobs: int = 1,
    group: str = "fit",
    tracing: bool = True,
) -> dict:
    if not is_guest() or profile_id not in {"H09", "H10", "H11", "H13", "H14"}:
        raise ValueError("fixed admitted inner guest operation required")
    if jobs not in {1, 2, 3, 4, 5}:
        raise ValueError("fixed queue configurations required")
    if group not in {"fit", "validation", "heldout"}:
        raise ValueError("fixed group required")
    if type(tracing) is not bool:
        raise ValueError("explicit tracing flag required")
    for name in ("kernel", "initramfs"):
        if sha(Path(fixture[name])) != fixture[name + "_sha256"]:
            raise ValueError("inner fixture identity changed")
    command = [
        shutil.which("qemu-system-aarch64") or "/unavailable/qemu",
        "-machine",
        "virt-8.2,gic-version=3",
        "-accel",
        "tcg,thread=single",
        "-cpu",
        "cortex-a53",
        "-m",
        "512M",
        "-smp",
        "2",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "stdio",
        "-net",
        "none",
        "-kernel",
        fixture["kernel"],
        "-initrd",
        fixture["initramfs"],
        "-append",
        f"console=ttyAMA0 rdinit=/init panic=-1 ac.profile={profile_id} ac.jobs={jobs} ac.group={group} ac.trace={int(tracing)}",
    ]
    if disk is not None:
        command += [
            "-drive",
            f"if=none,id=nvme0,format=raw,cache=writeback,file={disk}",
            "-device",
            "nvme,drive=nvme0,serial=AC-CALIBRATION-V4",
        ]
    result = run_bounded(command, timeout=90)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    (directory / "uart.log").write_text(result.get("stdout", ""))
    (directory / "execution.json").write_text(json.dumps(result, indent=2) + "\n")
    return result
