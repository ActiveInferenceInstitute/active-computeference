"""Explicitly install pinned optional native tools inside the dedicated VM only.

Downloads and builds run as the guest user. Existing binary slots are preserved
on collisions. Package-manager work remains the separate root-owned fixed action.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import tarfile
import time
import tomllib
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import project_root

TOOLS = ("wasmtime", "herdtools7", "gem5", "quiche", "k3s", "spike", "csmith", "alive2")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, target: Path, expected: str | None = None) -> dict:
    parsed = urllib.parse.urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname
        not in {"api.github.com", "github.com", "codeload.github.com", "static.crates.io", "ports.ubuntu.com"}
        or parsed.username
        or parsed.password
        or parsed.query
    ):
        raise ValueError("native source must be a credential-free allow-listed HTTPS archive")
    if parsed.hostname == "static.crates.io" and expected is None:
        raise ValueError("registry crypto source requires a predeclared crate checksum")
    if parsed.hostname == "ports.ubuntu.com" and (
        expected is None or not parsed.path.startswith("/ubuntu-ports/pool/main/r/re2c/")
    ):
        raise ValueError(
            "Ubuntu native dependency requires an exact re2c package path and predeclared checksum"
        )
    if not target.exists():
        temporary = target.with_suffix(target.suffix + "." + uuid.uuid4().hex + ".tmp")
        try:
            with (
                urllib.request.urlopen(
                    urllib.request.Request(
                        url, headers={"User-Agent": "Active-Computeference-native-bootstrap"}
                    ),
                    timeout=60,
                ) as response,
                temporary.open("xb") as stream,
            ):
                total = 0
                while chunk := response.read(1024 * 1024):
                    total += len(chunk)
                    if total > 1024 * 1024 * 1024:
                        raise ValueError("native archive exceeds 1 GiB")
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    digest = _sha256(target)
    if expected is not None and digest != expected.removeprefix("sha256:"):
        raise ValueError("native archive SHA-256 differs from selected release digest")
    return {
        "url": url,
        "path": str(target),
        "sha256": digest,
        "predeclared_digest": expected,
        "bytes": target.stat().st_size,
    }


def _extract(archive: Path, destination: Path) -> Path:
    if destination.is_symlink():
        raise ValueError("preserving occupied extraction destination symlink")
    destination.mkdir(exist_ok=True)
    with tarfile.open(archive) as document:
        members = document.getmembers()
        if len(members) > 200000 or sum(member.size for member in members) > 4 * 1024**3:
            raise ValueError("native source archive exceeds extraction budget")
        if any(
            Path(member.name).is_absolute() or ".." in Path(member.name).parts or not Path(member.name).parts
            for member in members
        ):
            raise ValueError("native archive member must have a contained relative path")
        roots = {Path(member.name).parts[0] for member in members if Path(member.name).parts}
        if len(roots) != 1:
            raise ValueError("native source archive must have one root directory")
        document.extractall(destination, filter="data")
    return destination / next(iter(roots))


def _alive2_compatibility(source: Path, pin: dict) -> dict:
    """Apply one attributed diagnostic-only change to the exact admitted source."""
    policy = pin["compatibility_configuration"]
    patch = project_root() / "provenance/patches/alive2-b87f2b4-diagnostic-initializer.patch"
    if _sha256(patch) != policy["patch_sha256"]:
        raise ValueError("Alive2 compatibility patch differs from its admitted digest")
    target = source / "ir/fast_math.cpp"
    if target.is_symlink() or not target.is_file() or _sha256(target) != policy["original_sha256"]:
        raise ValueError("preserving unexpected Alive2 diagnostic source")
    original = target.read_bytes()
    needle = b"    const char *op;\n"
    if original.count(needle) != 1:
        raise ValueError("Alive2 diagnostic patch requires exactly one original declaration")
    modified = original.replace(needle, b'    const char *op = "<invalid-operation> ";\n')
    if hashlib.sha256(modified).hexdigest() != policy["modified_sha256"]:
        raise ValueError("Alive2 diagnostic patch differs from its admitted result")
    backup = target.with_suffix(".cpp.upstream")
    if backup.exists() or backup.is_symlink():
        if backup.is_symlink() or not backup.is_file() or backup.read_bytes() != original:
            raise ValueError("preserving occupied Alive2 original-source companion")
    else:
        with backup.open("xb") as stream:
            stream.write(original)
    target.write_bytes(modified)
    result = {**policy, "original_companion": str(backup), "modified_path": str(target)}
    if "archive_version" in policy:
        version = policy["archive_version"]
        version_patch = project_root() / "provenance/patches/alive2-b87f2b4-archive-version.patch"
        cmake = source / "CMakeLists.txt"
        if _sha256(version_patch) != version["patch_sha256"]:
            raise ValueError("Alive2 archive-version patch differs from its admitted digest")
        if cmake.is_symlink() or not cmake.is_file() or _sha256(cmake) != version["original_sha256"]:
            raise ValueError("preserving unexpected Alive2 CMake source")
        original_cmake = cmake.read_bytes()
        original_command = b'  COMMAND "${GIT_EXECUTABLE}" describe --tags --dirty --always >> "${PROJECT_BINARY_DIR}/version_gen.h.tmp"'
        version_command = b'  COMMAND "${CMAKE_COMMAND}" -E echo "b87f2b4f96be550b5e4790517da9aa91ac1a0546+computeference-compat-v1" >> "${PROJECT_BINARY_DIR}/version_gen.h.tmp"'
        if original_cmake.count(original_command) != 1:
            raise ValueError("Alive2 archive-version patch requires exactly one original command")
        modified_cmake = original_cmake.replace(original_command, version_command)
        if hashlib.sha256(modified_cmake).hexdigest() != version["modified_sha256"]:
            raise ValueError("Alive2 archive-version patch differs from its admitted result")
        cmake_backup = source / "CMakeLists.txt.upstream"
        if cmake_backup.exists() or cmake_backup.is_symlink():
            if (
                cmake_backup.is_symlink()
                or not cmake_backup.is_file()
                or cmake_backup.read_bytes() != original_cmake
            ):
                raise ValueError("preserving occupied Alive2 original-CMake companion")
        else:
            with cmake_backup.open("xb") as stream:
                stream.write(original_cmake)
        cmake.write_bytes(modified_cmake)
        result["archive_version"] = {
            **version,
            "original_companion": str(cmake_backup),
            "modified_path": str(cmake),
        }
    return result


def _command(
    argv: list[str], directory: Path, log: Path, timeout: int = 1800, *, env: dict | None = None
) -> dict:
    start = time.monotonic()
    with log.open("xb") as stream:
        process = subprocess.Popen(
            argv,
            cwd=directory,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=stream,
            start_new_session=True,
            env={**os.environ, **(env or {})},
        )
        deadline = time.monotonic() + timeout
        reason = None
        while process.poll() is None:
            if time.monotonic() > deadline or stream.tell() > 64 * 1024**2:
                reason = "timeout" if time.monotonic() > deadline else "output-limit"
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=2)
                break
            time.sleep(0.2)
        return {
            "argv": argv,
            "returncode": process.returncode,
            "outcome": "passed"
            if process.returncode == 0 and reason is None
            else "timed-out"
            if reason == "timeout"
            else "failed",
            "reason": reason,
            "elapsed_seconds": time.monotonic() - start,
            "log": str(log),
            "log_sha256": _sha256(log),
        }


def _publish(binary: Path, name: str, binary_directory: Path) -> dict:
    if not binary.is_file():
        raise RuntimeError(f"expected native binary was not produced: {name}")
    binary_directory.mkdir(parents=True, exist_ok=True)
    destination = binary_directory / name
    if destination.exists() or destination.is_symlink():
        if destination.resolve() != binary.resolve():
            raise RuntimeError(f"preserving existing native binary slot: {destination}")
    else:
        destination.symlink_to(binary.resolve())
    return {"binary": str(binary.resolve()), "slot": str(destination), "sha256": _sha256(binary)}


def install(name: str, *, jobs: int = 2) -> dict:
    if not is_guest():
        return {
            "tool": name,
            "outcome": "unavailable",
            "reason": "native setup requires the marked dedicated Linux VM",
        }
    if name not in TOOLS or type(jobs) is not int or not 1 <= jobs <= 4:
        raise ValueError("unknown tool or build concurrency outside 1..4")
    pins = json.loads((project_root() / "provenance" / "native-releases.json").read_text())
    if name not in pins:
        return {
            "tool": name,
            "outcome": "unavailable",
            "reason": "an exact native release pin has not been admitted",
        }
    pin = pins[name]
    storage = Path.home() / ".local" / "share" / "computeference" / "native"
    storage.mkdir(parents=True, exist_ok=True)
    tag = pin["tag"]
    if not tag or any(character in tag for character in "/\\\x00"):
        raise ValueError("invalid native release tag")
    work = storage / f"{name}-{tag}"
    work.mkdir(exist_ok=True)
    receipt = {
        "schema_version": "1.0",
        "tool": name,
        "pin": pin,
        "started": datetime.now(timezone.utc).isoformat(),
        "target_kind": "virtual",
        "downloads": [],
        "commands": [],
        "binary": None,
    }
    bin_dir = Path.home() / ".local" / "bin"
    token = uuid.uuid4().hex[:10]
    try:
        if name in ("wasmtime", "k3s"):
            machine = "aarch64" if platform.machine() in ("aarch64", "arm64") else "x86_64"
            candidates = [
                asset
                for asset in pin.get("assets", [])
                if (name == "wasmtime" and asset["name"] == f"wasmtime-{tag}-{machine}-linux.tar.xz")
                or (name == "k3s" and asset["name"] == ("k3s-arm64" if machine == "aarch64" else "k3s"))
            ]
            if len(candidates) != 1 or not candidates[0].get("digest"):
                raise RuntimeError("selected native binary release has no exact architecture asset digest")
            asset = candidates[0]
            archive = work / asset["name"]
            receipt["downloads"].append(_download(asset["url"], archive, asset["digest"]))
            if name == "wasmtime":
                source = _extract(archive, work / "extract")
                binary = source / "wasmtime"
            else:
                archive.chmod(0o755)
                binary = archive
            receipt["binary"] = _publish(binary, name, bin_dir)
        elif name == "herdtools7":
            opam = shutil.which("opam")
            if opam is None:
                raise RuntimeError("opam and a native OCaml compiler are required")
            opam_root = storage / "opam-root"
            switch = storage / "ocaml-switch"
            switch_prefix = switch / "_opam"
            receipt["opam_switch_prefix"] = str(switch_prefix)
            if not pin.get("source_sha256"):
                raise RuntimeError("herdtools7 requires an independently admitted archive digest")
            archive = work / "source.tar.gz"
            receipt["downloads"].append(_download(pin["source_archive"], archive, pin["source_sha256"]))
            source = _extract(archive, work / "source")
            receipt["source_directory"] = str(source)
            environment = {
                "OPAMROOT": str(opam_root),
                "OPAMJOBS": str(jobs),
                "OPAMYES": "1",
                "OPAMCLI": "2.1",
                "OPAMNODEPEXTS": "1",
                "OPAMPINKINDAUTO": "0",
                "OPAMKEEPBUILDDIR": "1",
                "MAKEFLAGS": f"-j{jobs} J={jobs}",
            }
            commands = []
            if not (opam_root / "config").is_file():
                commands.append([opam, "init", "--bare", "--no-setup", "--disable-sandboxing", "--yes"])
            if not (switch_prefix / ".opam-switch").is_dir():
                commands.append([opam, "switch", "create", str(switch), "ocaml-system", "--yes"])
            commands.append(
                [
                    opam,
                    "pin",
                    "add",
                    "--switch",
                    str(switch),
                    "herdtools7." + tag,
                    str(source),
                    "--kind=path",
                    "--no-action",
                    "--yes",
                ]
            )
            commands.append(
                [opam, "install", "--switch", str(switch), "herdtools7." + tag, "--yes", "--jobs", str(jobs)]
            )
            for index, command in enumerate(commands):
                result = _command(command, work, work / f"build-{token}-{index}.log", env=environment)
                receipt["commands"].append(result)
                if result["outcome"] != "passed":
                    raise RuntimeError("pinned herdtools7 build failed; prior completed tools are preserved")
            receipt["binary"] = _publish(switch_prefix / "bin" / "herd7", "herd7", bin_dir)
            exported = work / f"switch-{token}.export"
            result = _command(
                [opam, "switch", "export", "--switch", str(switch), "--full", str(exported)],
                work,
                work / f"export-{token}.log",
                timeout=60,
                env=environment,
            )
            receipt["commands"].append(result)
            if result["outcome"] != "passed":
                raise RuntimeError("installed herdtools7 dependency lock could not be retained")
            receipt["opam_switch_export"] = {"path": str(exported), "sha256": _sha256(exported)}
            receipt["license"] = {
                "path": str(source / "LICENSE.txt"),
                "sha256": _sha256(source / "LICENSE.txt"),
                "identifier": pin.get("license"),
            }
        else:
            if not pin.get("source_sha256"):
                raise RuntimeError("native source build requires an independently admitted archive digest")
            archive = work / "source.tar.gz"
            receipt["downloads"].append(_download(pin["source_archive"], archive, pin.get("source_sha256")))
            source = _extract(archive, work / "source")
            receipt["source_directory"] = str(source)
            if name == "gem5":
                scons = shutil.which("scons")
                if scons is None:
                    raise RuntimeError("native SCons, C++ compiler and gem5 build prerequisites are required")
                command = [scons, "build/ARM/gem5.opt", f"-j{jobs}", "--ignore-style"]
                result = _command(command, source, work / f"build-{token}.log", timeout=3600)
                receipt["commands"].append(result)
                if result["outcome"] != "passed":
                    raise RuntimeError("pinned gem5 source build failed; inspect retained build log")
                receipt["binary"] = _publish(source / "build" / "ARM" / "gem5.opt", "gem5.opt", bin_dir)
            elif name == "alive2":
                receipt["compatibility_patch"] = _alive2_compatibility(source, pin)
                cmake, dpkg = shutil.which("cmake"), shutil.which("dpkg-deb")
                if cmake is None or dpkg is None or platform.machine() not in ("aarch64", "arm64"):
                    raise RuntimeError(
                        "selected standalone Alive2 candidate requires ARM64 Ubuntu, CMake and dpkg-deb"
                    )
                re2c = pin["re2c"]
                package = work / "re2c.deb"
                receipt["downloads"].append(_download(re2c["url"], package, re2c["sha256"]))
                dependency = work / "re2c-package"
                dependency.mkdir(exist_ok=True)
                result = _command(
                    [dpkg, "--extract", str(package), str(dependency)],
                    work,
                    work / f"dependency-{token}.log",
                    timeout=30,
                )
                receipt["commands"].append(result)
                if result["outcome"] != "passed":
                    raise RuntimeError("checksum-admitted re2c package extraction failed")
                re2c_binary = dependency / "usr/bin/re2c"
                receipt["re2c_binary"] = {"path": str(re2c_binary), "sha256": _sha256(re2c_binary)}
                # Keep the package-owned license alongside the extracted binary;
                # the build searches this private path without changing host tools.
                license_file = dependency / "usr/share/doc/re2c/copyright"
                receipt["re2c_license"] = {"path": str(license_file), "sha256": _sha256(license_file)}
                build = work / "build"
                commands = [
                    [
                        cmake,
                        "-S",
                        str(source),
                        "-B",
                        str(build),
                        "-DCMAKE_BUILD_TYPE=Debug",
                        "-DBUILD_LLVM_UTILS=OFF",
                        "-DBUILD_TV=OFF",
                        "-DRE2C=" + str(re2c_binary),
                        "-DCMAKE_CXX_FLAGS=-include cstdint -include cstring",
                    ],
                    [cmake, "--build", str(build), "--target", "alive", "--parallel", str(jobs)],
                ]
                for index, command in enumerate(commands):
                    result = _command(command, work, work / f"build-{token}-{index}.log", timeout=1200)
                    receipt["commands"].append(result)
                    if result["outcome"] != "passed":
                        raise RuntimeError(
                            "pinned standalone Alive2 build failed; source/objects/logs retained"
                        )
                receipt["binary"] = _publish(build / "alive", "alive2-standalone", bin_dir)
                receipt["license"] = {
                    "path": str(source / "LICENSE"),
                    "sha256": _sha256(source / "LICENSE"),
                    "identifier": pin["license"],
                }
            elif name == "csmith":
                cmake = shutil.which("cmake")
                if cmake is None or shutil.which("m4") is None:
                    raise RuntimeError("Csmith requires native CMake, m4 and C/C++ compilers")
                build, prefix = work / "build", work / "install"
                commands = [
                    [
                        cmake,
                        "-S",
                        str(source),
                        "-B",
                        str(build),
                        "-DCMAKE_BUILD_TYPE=Release",
                        "-DCMAKE_INSTALL_PREFIX=" + str(prefix),
                    ],
                    [cmake, "--build", str(build), "--parallel", str(jobs)],
                    [cmake, "--install", str(build)],
                ]
                for index, command in enumerate(commands):
                    result = _command(command, work, work / f"build-{token}-{index}.log", timeout=600)
                    receipt["commands"].append(result)
                    if result["outcome"] != "passed":
                        raise RuntimeError(
                            "pinned Csmith build failed; retained source/objects/logs remain available"
                        )
                include = prefix / "include" / ("csmith-" + tag)
                if not (include / "csmith.h").is_file():
                    raise RuntimeError("Csmith runtime headers are unavailable after installation")
                receipt["runtime_headers"] = {
                    "path": str(include),
                    "files": {p.name: _sha256(p) for p in sorted(include.glob("*.h"))},
                }
                receipt["binary"] = _publish(prefix / "bin" / "csmith", "csmith", bin_dir)
                receipt["license"] = {
                    "path": str(source / "COPYING"),
                    "sha256": _sha256(source / "COPYING"),
                    "identifier": pin["license"],
                }
            elif name == "spike":
                if shutil.which("dtc") is None or shutil.which("make") is None:
                    raise RuntimeError("Spike requires native make, a C++ compiler and device-tree-compiler")
                build = work / "build"
                build.mkdir(exist_ok=True)
                prefix = work / "install"
                commands = [
                    [
                        str(source / "configure"),
                        "--prefix=" + str(prefix),
                        "--without-boost-asio",
                        "--without-boost-regex",
                        "--enable-commitlog",
                        "CXXFLAGS=-O2 -include cstdint",
                    ],
                    ["make", f"-j{jobs}", "spike"],
                ]
                for index, command in enumerate(commands):
                    result = _command(command, build, work / f"build-{token}-{index}.log", timeout=1800)
                    receipt["commands"].append(result)
                    if result["outcome"] != "passed":
                        raise RuntimeError(
                            "pinned Spike build failed; retained source/objects/logs remain available"
                        )
                receipt["binary"] = _publish(build / "spike", "spike", bin_dir)
                receipt["license"] = {
                    "path": str(source / "LICENSE"),
                    "sha256": _sha256(source / "LICENSE"),
                    "identifier": "BSD-3-Clause",
                }
            else:
                cargo = shutil.which("cargo")
                if cargo is None:
                    raise RuntimeError("Rust cargo and native BoringSSL build prerequisites are required")
                crypto_crates = pin.get("crypto_crates")
                if crypto_crates:
                    for crate, specification in crypto_crates.items():
                        if crate not in ("boring", "boring-sys"):
                            raise ValueError("unknown crypto crate pin")
                        version = specification["version"]
                        if not version or any(character not in "0123456789." for character in version):
                            raise ValueError("crypto crate version must be an exact stable version")
                        receipt["downloads"].append(
                            _download(
                                f"https://static.crates.io/crates/{crate}/{crate}-{version}.crate",
                                work / f"{crate}-{version}.crate",
                                specification["sha256"],
                            )
                        )
                    lock = source / "Cargo.lock"
                    commands = [] if lock.exists() else [[cargo, "generate-lockfile"]]
                    commands.extend(
                        [cargo, "update", "--package", crate, "--precise", specification["version"]]
                        for crate, specification in crypto_crates.items()
                    )
                    for index, command in enumerate(commands):
                        result = _command(command, source, work / f"lock-{token}-{index}.log", timeout=300)
                        receipt["commands"].append(result)
                        if result["outcome"] != "passed":
                            raise RuntimeError(
                                "native Cargo dependency resolution failed; retained source and lock logs remain available"
                            )
                    document = tomllib.loads(lock.read_text())
                    for crate, specification in crypto_crates.items():
                        package = next((item for item in document["package"] if item["name"] == crate), None)
                        if (
                            package is None
                            or package["version"] != specification["version"]
                            or package.get("checksum") != specification["sha256"]
                        ):
                            raise RuntimeError(
                                "Cargo lock crypto package differs from the independently selected crate pin"
                            )
                    retained_lock = work / f"Cargo-{_sha256(lock)}.lock"
                    if not retained_lock.exists():
                        retained_lock.write_bytes(lock.read_bytes())
                    receipt["cargo_lock"] = {
                        "path": str(retained_lock),
                        "sha256": _sha256(lock),
                        "crypto_crates": crypto_crates,
                        "resolved_packages": len(document["package"]),
                    }
                else:
                    # Older quiche revisions used a Git submodule; require its exact archive.
                    boring = pin.get("boringssl")
                    if not boring:
                        raise RuntimeError(
                            "quiche crypto crate or exact BoringSSL archive pin is required; no implicit Git operation"
                        )
                    boring_archive = work / "boringssl.tar.gz"
                    receipt["downloads"].append(
                        _download(boring["url"], boring_archive, boring.get("sha256"))
                    )
                    extracted = _extract(boring_archive, work / "boringssl-source")
                    destination = source / "quiche" / "deps" / "boringssl"
                    if destination.exists() and any(destination.iterdir()):
                        raise RuntimeError("preserving occupied quiche BoringSSL source directory")
                    destination.mkdir(parents=True, exist_ok=True)
                    for child in extracted.iterdir():
                        shutil.move(str(child), destination / child.name)
                result = _command(
                    [
                        cargo,
                        "build",
                        "--release",
                        "--locked",
                        "--package",
                        "quiche_apps",
                        "--bin",
                        "quiche-client",
                        f"-j{jobs}",
                    ],
                    source,
                    work / f"build-{token}.log",
                    timeout=3600,
                )
                receipt["commands"].append(result)
                if result["outcome"] != "passed":
                    raise RuntimeError("pinned quiche client build failed; inspect retained build log")
                receipt["binary"] = _publish(
                    source / "target" / "release" / "quiche-client", "quiche-client", bin_dir
                )
        receipt["outcome"] = "passed"
    except Exception as error:
        failed_commands = [
            entry for entry in receipt["commands"] if entry.get("outcome") in ("failed", "timed-out")
        ]
        outcome = (
            failed_commands[-1]["outcome"]
            if failed_commands
            else "unavailable"
            if isinstance(error, (FileNotFoundError, RuntimeError))
            else "failed"
        )
        receipt.update({"outcome": outcome, "reason": f"{type(error).__name__}: {error}"})
    receipt["finished"] = datetime.now(timezone.utc).isoformat()
    receipt_path = work / f"receipt-{token}.json"
    receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    receipt["receipt_path"] = str(receipt_path)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=(*TOOLS, "all"))
    parser.add_argument("--jobs", type=int, default=2)
    arguments = parser.parse_args()
    results = [install(name, jobs=arguments.jobs) for name in TOOLS if arguments.tool in (name, "all")]
    print(
        json.dumps(
            {
                "outcome": "passed"
                if all(result["outcome"] == "passed" for result in results)
                else "incomplete",
                "results": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
