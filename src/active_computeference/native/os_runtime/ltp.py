"""Fixed pinned LTP source build, retained independently of experiment sources."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.native.bootstrap import _command, _download, _extract, _sha256
from active_computeference.paths import project_root
from active_computeference.store import digest, now

GROUP_CASES = {
    "fit": ("read/read01", "read/read02", "close/close01", "kill/kill02", "waitpid/waitpid03"),
    "validation": ("read/read03", "close/close02", "kill/kill06", "waitpid/waitpid04"),
    "heldout": ("read/read04", "close/close01", "kill/kill05", "waitpid/waitpid06"),
}


def build_contract(jobs: int = 2) -> dict:
    """Pure recipe; native executions admit actual dependency identities separately."""
    if type(jobs) is not int or not 1 <= jobs <= 4:
        raise ValueError("LTP build concurrency must be1..4")
    pin = json.loads((project_root() / "profiles/os-runtime-native-pins.json").read_text())["sources"]["ltp"]
    return {
        "schema_version": "active-computeference.ltp-build.v1",
        "source": pin,
        "builder_sha256": _sha256(Path(__file__)),
        "jobs": jobs,
        "configure": ["--without-numa", "--without-libcap", "--without-crypto"],
        "make_targets": [
            "autotools",
            "lib",
            "testcases/kernel/syscalls/read",
            "testcases/kernel/syscalls/close",
            "testcases/kernel/syscalls/kill",
            "testcases/kernel/syscalls/waitpid",
        ],
        "selected_cases": {key: list(values) for key, values in GROUP_CASES.items()},
        "limits": {"seconds_per_command": 300, "log_bytes": 67108864},
        "limitations": [
            "Build all selected test binaries without executing reserved held-out workloads; source/binary/build identity alone never qualifies H09"
        ],
    }


def _validate_cached(manifest: dict, recipe: dict, directory: Path) -> None:
    if manifest.get("outcome") != "passed" or manifest.get("recipe") != recipe:
        raise ValueError("preserving mismatched or unsuccessful LTP build manifest")
    for key in ("native_binaries", "build_tools", "source_files"):
        files = manifest.get(key, {})
        if not files or any(_sha256(Path(path)) != expected for path, expected in files.items()):
            raise ValueError("LTP retained source/tool/binary identity is stale")
    source = Path(manifest["source_directory"]).resolve()
    if not source.is_relative_to(directory.resolve()):
        raise ValueError("LTP source directory escapes its owned build cache")
    archive = Path(manifest["archive"]["path"])
    if _sha256(archive) != recipe["source"]["sha256"]:
        raise ValueError("LTP source archive changed")


def provision_ltp(*, jobs: int = 2) -> dict:
    """Build only the fixed source-pinned reference suite inside the dedicated VM.

    Every attempt owns a new directory. Failed sources, objects, logs and receipts
    remain retained. A failed or stale cache is never overwritten or admitted.
    """
    if not is_guest():
        raise RuntimeError("LTP provisioning requires the dedicated VM")
    recipe = build_contract(jobs)
    storage = Path.home() / ".local/share/computeference/os-runtime-v4/ltp-builds"
    storage.mkdir(mode=0o700, parents=True, exist_ok=True)
    cache = storage / digest(recipe)
    cache.mkdir(mode=0o700, exist_ok=True)
    manifest_file = cache / "manifest.json"
    if manifest_file.is_file():
        manifest = json.loads(manifest_file.read_text())
        _validate_cached(manifest, recipe, cache)
        return manifest
    attempt = cache / ("attempt-" + uuid.uuid4().hex)
    attempt.mkdir(mode=0o700)
    receipt = {"recipe": recipe, "started_at": now(), "commands": [], "outcome": "failed"}
    try:
        required = ("make", "gcc", "g++", "autoconf", "automake", "aclocal", "libtoolize", "pkg-config")
        tools = {name: shutil.which(name) for name in required}
        if any(value is None for value in tools.values()):
            raise FileNotFoundError("fixed LTP build prerequisites absent")
        tools_before = {
            str(Path(value).resolve()): _sha256(Path(value).resolve()) for value in tools.values()
        }
        receipt["build_tools"] = tools_before
        archive = attempt / "ltp.tar.gz"
        pin = recipe["source"]
        receipt["archive"] = _download(pin["url"], archive, pin["sha256"])
        if archive.stat().st_size != pin["bytes"]:
            raise ValueError("LTP archive size differs from source pin")
        source = _extract(archive, attempt / "source")
        receipt["source_directory"] = str(source)
        commands = [
            ([tools["make"], "autotools"], source),
            (
                [str(source / "configure"), *recipe["configure"], "--prefix=" + str(attempt / "install")],
                source,
            ),
            ([tools["make"], "-j" + str(jobs), "lib"], source),
            *[
                ([tools["make"], "-j" + str(jobs), "-C", "testcases/kernel/syscalls/" + name], source)
                for name in ("read", "close", "kill", "waitpid")
            ],
        ]
        for index, (argv, cwd) in enumerate(commands):
            result = _command(argv, cwd, attempt / ("build-" + str(index) + ".log"), timeout=300)
            receipt["commands"].append(result)
            if result["outcome"] != "passed":
                raise RuntimeError("fixed LTP build command failed; attempt and raw log retained")
        binaries = {
            str(source / "testcases/kernel/syscalls" / case)
            for cases in GROUP_CASES.values()
            for case in cases
        }
        receipt["native_binaries"] = {path: _sha256(Path(path)) for path in sorted(binaries)}
        source_files = [source / "configure", source / "include/config.h"]
        source_files += sorted((source / "include").rglob("*.h"))
        source_files += [Path(path + ".c") for path in sorted(binaries)]
        receipt["source_files"] = {str(path): _sha256(path) for path in source_files if path.is_file()}
        if tools_before != {path: _sha256(Path(path)) for path in tools_before}:
            raise ValueError("LTP build tool identity changed during compilation")
        receipt["outcome"] = "passed"
        receipt["completed_at"] = now()
        _validate_cached(receipt, recipe, cache)
        # Publish a complete immutable manifest once; preserve racing attempts.
        with manifest_file.open("x") as stream:
            stream.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    except Exception as error:
        receipt.update(
            outcome="failed", error={"type": type(error).__name__, "message": str(error)}, completed_at=now()
        )
    (attempt / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return receipt
