"""Pinned, checksum-verified Rust installation in the dedicated Linux lab only.

The stable manifest is resolved by a maintainer and committed as provenance. This
installer never consults a moving channel or executes a network-fetched script.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import tarfile
import urllib.request
import uuid
from pathlib import Path, PurePosixPath

from active_computeference.lab import is_guest
from active_computeference.paths import project_root

TARGETS = {"aarch64": "aarch64-unknown-linux-gnu", "x86_64": "x86_64-unknown-linux-gnu"}
MAX_DOWNLOAD = 1_500_000_000
MAX_EXTRACTED = 8_000_000_000
MAX_MEMBERS = 200_000


def sha256(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Rust artifact must be a regular file, never a symlink")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_pin(path: Path | None = None) -> dict:
    path = path or project_root() / "provenance/rust-toolchain.json"
    if path.is_symlink() or path.stat().st_size > 64_000:
        raise ValueError("Rust pin must be a bounded regular JSON file")
    pin = json.loads(path.read_text())
    if not isinstance(pin, dict):
        raise ValueError("Rust pin must be a JSON object")
    version = pin.get("version", "")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Rust pin requires an exact stable version")
    if tuple(map(int, version.split("."))) < (1, 88, 0):
        raise ValueError("The admitted quiche build requires Rust >=1.88.0")
    date = pin.get("manifest_date", "")
    if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError("Rust pin requires a dated official distribution")
    if pin.get("schema_version") != "1.0" or pin.get("manifest_url") != (
        "https://static.rust-lang.org/dist/channel-rust-stable.toml"
    ):
        raise ValueError("Rust pin must identify the official stable manifest")
    digest = pin.get("manifest_sha256", "")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Rust pin requires the resolved manifest SHA-256")
    cargo_version = pin.get("cargo_cli_version", "")
    if (
        not isinstance(cargo_version, str)
        or not re.fullmatch(r"\d+\.\d+\.\d+", cargo_version)
        or tuple(map(int, cargo_version.split("."))) < (1, 88, 0)
    ):
        raise ValueError("Rust pin requires an exact admitted Cargo CLI version >=1.88.0")
    if not isinstance(pin.get("targets"), dict) or set(pin["targets"]) != set(TARGETS.values()):
        raise ValueError("Rust pin must retain both admitted Linux architecture hashes")
    for target, spec in pin["targets"].items():
        root = f"rust-{version}-{target}"
        if not isinstance(spec, dict) or (
            spec.get("archive_root") != root
            or spec.get("url") != (f"https://static.rust-lang.org/dist/{date}/{root}.tar.xz")
            or not isinstance(spec.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", spec["sha256"])
        ):
            raise ValueError("Rust archive identity must match its exact official version and target")
    return pin


def _write_json(path: Path, value: dict) -> None:
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def cached_archive(spec: dict, cache: Path) -> Path:
    """Reuse a verified complete transfer; retain failed bytes and diagnostics."""
    archive = cache / (spec["archive_root"] + ".tar.xz")
    if archive.exists() or archive.is_symlink():
        if sha256(archive) != spec["sha256"]:
            raise ValueError("Cached Rust archive SHA-256 mismatch; original bytes retained")
        return archive
    partial = cache / (archive.name + "." + uuid.uuid4().hex + ".part")
    try:
        request = urllib.request.Request(spec["url"], headers={"User-Agent": "Active-Computeference/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("xb") as output:
            # urllib validates TLS by default. Refuse any redirect outside the pinned identity.
            if response.geturl() != spec["url"]:
                raise ValueError("Rust download redirected away from its pinned official URL")
            size = 0
            while block := response.read(1024 * 1024):
                size += len(block)
                if size > MAX_DOWNLOAD:
                    raise ValueError("Rust archive exceeds the bounded download size")
                output.write(block)
            output.flush()
            os.fsync(output.fileno())
        if sha256(partial) != spec["sha256"]:
            raise ValueError("Downloaded Rust archive SHA-256 mismatch; failed transfer retained")
        # Publish without ever replacing a prior cache entry.
        os.link(partial, archive)
        partial.unlink()
    except Exception as error:
        _write_json(
            partial.with_suffix(".error.json"),
            {
                "status": "failed",
                "url": spec["url"],
                "expected_sha256": spec["sha256"],
                "retained_download": str(partial),
                "error_type": type(error).__name__,
                "reason": str(error),
            },
        )
        raise
    return archive


def extract_archive(archive: Path, destination: Path, archive_root: str) -> Path:
    """Validate the complete member list before extraction; omit unused docs."""
    with tarfile.open(archive, "r:xz") as tar:
        members = tar.getmembers()
        if len(members) > MAX_MEMBERS or sum(member.size for member in members) > MAX_EXTRACTED:
            raise ValueError("Rust archive exceeds bounded member/expanded-size limits")
        names = set()
        for member in members:
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts or not name.parts or name.parts[0] != archive_root:
                raise ValueError("Rust archive contains a path outside its pinned root")
            if member.name in names or not (
                member.isfile() or member.isdir() or member.issym() or member.islnk()
            ):
                raise ValueError("Rust archive contains duplicate members or special devices")
            names.add(member.name)
            # Python's data filter also checks internal links and their resolved destinations.
            tarfile.data_filter(member, str(destination))

        def admitted(member: tarfile.TarInfo, directory: str):
            parts = PurePosixPath(member.name).parts
            if len(parts) > 1 and parts[1] == "rust-docs":
                return None
            return tarfile.data_filter(member, directory)

        tar.extractall(destination, members=members, filter=admitted)
    installer = destination / archive_root / "install.sh"
    if installer.is_symlink() or not installer.is_file():
        raise ValueError("Rust archive has no regular installation script")
    return installer


def _run(argv: list[str], directory: Path, log: Path, timeout: int = 1200) -> dict:
    try:
        result = subprocess.run(
            argv, cwd=directory, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout
        )
        receipt = {
            "argv": argv,
            "returncode": result.returncode,
            "stdout": result.stdout[-256_000:],
            "stderr": result.stderr[-256_000:],
        }
    except subprocess.TimeoutExpired as error:
        receipt = {
            "argv": argv,
            "status": "timed-out",
            "timeout_seconds": timeout,
            "stdout": str(error.stdout or b"")[-256_000:],
            "stderr": str(error.stderr or b"")[-256_000:],
        }
        _write_json(log, receipt)
        raise RuntimeError(f"Rust bootstrap timed out; diagnostics retained at {log}") from error
    _write_json(log, receipt)
    if result.returncode:
        raise RuntimeError(f"Rust bootstrap command failed; diagnostics retained at {log}")
    return receipt


def _versions(prefix: Path, pin: dict, target: str, logs: Path) -> dict:
    versions = {}
    for name in ("rustc", "cargo"):
        executable = prefix / "bin" / name
        digest = sha256(executable)
        command = _run(
            [str(executable), "--version"],
            prefix,
            logs / f"{name}-version-{uuid.uuid4().hex}.json",
            timeout=20,
        )
        expected = pin["version"] if name == "rustc" else pin["cargo_cli_version"]
        if not command["stdout"].startswith(f"{name} {expected} "):
            raise ValueError("Installed Rust executable version differs from its committed pin")
        versions[name] = {"sha256": digest, "version_output": command["stdout"].strip()}
    details = _run(
        [str(prefix / "bin/rustc"), "-vV"], prefix, logs / f"rustc-target-{uuid.uuid4().hex}.json", timeout=20
    )
    if f"host: {target}\n" not in details["stdout"]:
        raise ValueError("Installed Rust host target differs from the admitted Linux architecture")
    return versions


def _directory(path: Path, home: Path) -> None:
    if not path.is_relative_to(home):
        raise ValueError("Rust bootstrap paths must stay inside the guest user's home")
    for parent in [path, *path.parents]:
        if parent == home.parent:
            break
        if parent.is_symlink():
            raise ValueError("Rust bootstrap refuses symlinked runtime directories")
    path.mkdir(parents=True, exist_ok=True)


def publish_links(prefix: Path, bindir: Path) -> dict:
    """Never replace an occupied executable or a link owned by another setup."""
    links = {}
    for name in ("cargo", "rustc"):
        link = bindir / name
        expected = prefix / "bin" / name
        if link.is_symlink() and link.resolve() == expected.resolve():
            links[name] = str(link)
        elif link.exists() or link.is_symlink():
            raise FileExistsError(f"Preserving occupied Rust executable slot: {link}")
        else:
            links[name] = str(link)
    for name, slot in links.items():
        link = Path(slot)
        if not link.is_symlink():
            link.symlink_to(prefix / "bin" / name)
    return links


def install_toolchain(manifest: Path | None = None) -> dict:
    if not is_guest():
        raise PermissionError("Rust installation requires the explicitly admitted dedicated Linux lab guest")
    import fcntl

    pin = load_pin(manifest)
    target = TARGETS.get(platform.machine())
    if target is None:
        raise ValueError("No pinned Rust binary exists for this guest architecture")
    home = Path.home().absolute()
    runtime = home / ".local/share/computeference"
    bindir = home / ".local/bin"
    for path in (runtime, bindir, runtime / "downloads", runtime / "rust-logs"):
        _directory(path, home)
    prefix = runtime / "rust"
    # Check all executable slots before downloading or installing anything.
    for name in ("cargo", "rustc"):
        slot = bindir / name
        if (slot.exists() or slot.is_symlink()) and not (
            slot.is_symlink() and slot.resolve() == (prefix / "bin" / name).resolve()
        ):
            raise FileExistsError(f"Preserving occupied Rust executable slot: {slot}")
    lockpath = runtime / "rust-bootstrap.lock"
    if lockpath.is_symlink():
        raise ValueError("Rust bootstrap lock cannot be a symlink")
    with lockpath.open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        logs = runtime / "rust-logs"
        receipt_path = prefix / ".computeference-rust.json"
        spec = pin["targets"][target]
        if prefix.exists() or prefix.is_symlink():
            if prefix.is_symlink() or receipt_path.is_symlink() or not receipt_path.is_file():
                raise FileExistsError(
                    "Preserving occupied Rust prefix without a matching installation receipt"
                )
            receipt = json.loads(receipt_path.read_text())
            if not isinstance(receipt, dict) or any(
                receipt.get(key) != value
                for key, value in {
                    "version": pin["version"],
                    "target": target,
                    "archive_sha256": spec["sha256"],
                    "manifest_sha256": pin["manifest_sha256"],
                }.items()
            ):
                raise ValueError(
                    "Existing Rust prefix belongs to another pin; original installation retained"
                )
            if _versions(prefix, pin, target, logs) != receipt.get("executables"):
                raise ValueError(
                    "Existing Rust executable hashes changed; installation retained for inspection"
                )
        else:
            archive = cached_archive(spec, runtime / "downloads")
            token = uuid.uuid4().hex
            extracted = runtime / ("rust-extract-" + token)
            extracted.mkdir()
            installer = extract_archive(archive, extracted, spec["archive_root"])
            help_result = _run(
                ["sh", str(installer), "--help"],
                installer.parent,
                logs / f"installer-help-{token}.json",
                timeout=20,
            )
            if any(
                option not in help_result["stdout"]
                for option in ("--prefix", "--without", "--disable-ldconfig")
            ):
                raise ValueError(
                    "Pinned Rust archive does not support the admitted user-only install options"
                )
            stage = runtime / ("rust-stage-" + token)
            _run(
                ["sh", str(installer), "--prefix=" + str(stage), "--disable-ldconfig", "--without=rust-docs"],
                installer.parent,
                logs / f"install-{token}.json",
            )
            receipt = {
                "schema_version": "1.0",
                "version": pin["version"],
                "target": target,
                "archive_sha256": spec["sha256"],
                "manifest_sha256": pin["manifest_sha256"],
                "archive": str(archive),
                "installer_sha256": sha256(installer),
                "executables": _versions(stage, pin, target, logs),
                "scope": "compiler setup in the dedicated VM; no layer qualification",
            }
            _write_json(stage / ".computeference-rust.json", receipt)
            stage.rename(prefix)
        return {
            "status": "completed",
            "prefix": str(prefix),
            "receipt": receipt,
            "links": publish_links(prefix, bindir),
            "host_installation": False,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, help="committed exact-version provenance JSON")
    args = parser.parse_args()
    try:
        result = install_toolchain(args.manifest)
    except (OSError, ValueError, RuntimeError, tarfile.TarError) as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "reason": str(error),
                    "error_type": type(error).__name__,
                    "host_installation": False,
                }
            )
        )
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
