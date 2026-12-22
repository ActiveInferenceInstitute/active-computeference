"""Repeatable host software checks with explicit source and execution boundaries."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

from .files import read_regular
from .paths import project_root
from .provenance import source_identity, verify_sources
from .schema_export import export_schemas
from .store import digest

HOST_MARKERS = "not guest and not backend"
HOST_IGNORED_MODULES = ("tests/test_execution.py", "tests/test_lab_worker.py")
HOST_DESELECTED_CASES = (
    "tests/test_interfaces.py::test_host_cannot_execute_experiments_locally",
    "tests/test_rust_toolchain.py::test_subprocess_receipts_preserve_real_output_and_failure",
)
MAX_VERIFICATION_FILES = 4096
MAX_VERIFICATION_BYTES = 64_000_000
MAX_FILE_BYTES = 16_000_000
MAX_LOG_BYTES = 8 * 1024 * 1024
MAX_TEST_WORKERS = 64
SOURCE_GUARD_PLUGIN = "active_computeference._pytest_source_guard"


def _admit_workers(workers) -> int:
    if type(workers) is not int or not 0 <= workers <= MAX_TEST_WORKERS:
        raise ValueError("workers must be an integer in 0..%d" % MAX_TEST_WORKERS)
    return workers


def host_test_arguments(report: Path | None = None, *, root: Path | None = None, workers: int = 0) -> list[str]:
    """Select pure mathematics/file checks, excluding native and process-fault work.

    ``workers`` > 0 distributes the same selection over pytest-xdist processes;
    each process must prove it imported the selected source (see
    ``_pytest_source_guard``). Zero keeps the single-process selection.
    """
    workers = _admit_workers(workers)
    arguments = ["-q", "-m", HOST_MARKERS]
    if root is not None:
        arguments.extend([
            "-c", str(root / "pyproject.toml"), "--rootdir=" + str(root),
            "--confcutdir=" + str(root), str(root / "tests"),
        ])
    arguments.extend("--ignore=" + str(root / name if root is not None else name) for name in HOST_IGNORED_MODULES)
    arguments.extend("--deselect=" + name for name in HOST_DESELECTED_CASES)
    if report is not None:
        arguments.append("--junitxml=" + str(report))
    if workers:
        arguments.extend(["-p", "xdist", "-n", str(workers), "--dist", "worksteal", "-p", SOURCE_GUARD_PLUGIN])
    return arguments


def verification_identity(root: Path | str) -> dict:
    """Bind tests, scripts and documentation in addition to execution inputs."""
    root = Path(root).resolve()
    files, total = {}, 0
    for name in ("tests", "scripts", "docs"):
        base = root / name
        if base.is_symlink():
            raise ValueError("verification identity refuses symlink roots")
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(root)
            if any(part.startswith(".") or part == "__pycache__" for part in relative.parts):
                continue
            if path.suffix in (".pyc", ".pyo"):
                continue
            if path.is_symlink():
                raise ValueError("verification identity refuses symlinks")
            if path.is_dir():
                continue
            if len(files) >= MAX_VERIFICATION_FILES:
                raise ValueError("verification inputs exceed the file-count budget")
            payload = read_regular(path, min(MAX_FILE_BYTES, MAX_VERIFICATION_BYTES - total))
            total += len(payload)
            files[str(relative)] = hashlib.sha256(payload).hexdigest()
    conftest = root / "conftest.py"
    if conftest.exists() or conftest.is_symlink():
        if len(files) >= MAX_VERIFICATION_FILES:
            raise ValueError("verification inputs exceed the file-count budget")
        payload = read_regular(conftest, min(MAX_FILE_BYTES, MAX_VERIFICATION_BYTES - total))
        total += len(payload)
        files["conftest.py"] = hashlib.sha256(payload).hexdigest()
    return {"sha256": digest(files), "files": files, "bytes": total}


def software_identity(root: Path | str | None = None) -> dict:
    root = Path(root) if root is not None else project_root()
    return {"execution": source_identity(root), "verification": verification_identity(root)}


def _git_directories(root: Path) -> list[Path]:
    control = root / ".git"
    if not control.exists():
        return []
    if control.is_symlink():
        raise ValueError("Git administration cannot be a symlink")
    if control.is_dir():
        return [control.resolve()]
    text = read_regular(control, 16_384).decode("utf-8").strip()
    if not text.startswith("gitdir: ") or "\n" in text or "\x00" in text:
        raise ValueError("unavailable Git administration identity")
    directory = (root / text[8:]).resolve()
    if not directory.is_dir():
        raise ValueError("unavailable Git administration identity")
    directories = [directory]
    common = directory / "commondir"
    if common.exists() or common.is_symlink():
        value = read_regular(common, 16_384).decode("utf-8").strip()
        if not value or "\n" in value or "\x00" in value:
            raise ValueError("unavailable common Git store identity")
        store = (directory / value).resolve()
        if not store.is_dir():
            raise ValueError("unavailable common Git store identity")
        directories.append(store)
    return directories


def _contained(destination: Path, protected: Path) -> bool:
    if destination.is_relative_to(protected):
        return True
    if not protected.exists():
        return False
    # Physical identities also catch case aliases on case-insensitive filesystems.
    for ancestor in (destination, *destination.parents):
        if ancestor.exists() and ancestor.samefile(protected):
            return True
    return False


def _destination(root: Path, destination: Path, *, create: bool = True) -> Path:
    """Admit a fresh output path; optionally inspect without creating parents."""
    if type(create) is not bool:
        raise ValueError("output creation must be an explicit boolean")
    if any(parent.is_symlink() for parent in (destination, *destination.parents)):
        raise ValueError("software output refuses symlink paths")
    destination = destination.resolve()
    if destination.exists():
        raise ValueError("preserving occupied software output; select a new directory")
    protected = [root / name for name in ("src", "tests", "scripts", "docs", "models", "profiles", "backends", "lab", "provenance", "schemas", "data", ".git")]
    protected.extend(_git_directories(root))
    for path in protected:
        if _contained(destination, path):
            raise ValueError("software output cannot be inside source or Git administration")
    if destination == root:
        raise ValueError("software output cannot replace the project root")
    if create:
        destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    return destination


def _pytest_environment(root, proof: Path | None = None):
    environment = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")}
    environment.update(PYTHONPATH=str(root / "src"), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    for name in ("ACTIVE_COMPUTEFERENCE_SELECTED_SOURCE", "ACTIVE_COMPUTEFERENCE_WORKER_PROOF"):
        environment.pop(name, None)
    if proof is not None:
        environment.update(ACTIVE_COMPUTEFERENCE_SELECTED_SOURCE=str(root / "src"),
                           ACTIVE_COMPUTEFERENCE_WORKER_PROOF=str(proof))
    return environment


def worker_import_proof(proof: Path, workers: int) -> dict:
    """Require one selected-source import record from the controller and every worker."""
    records = {}
    for path in sorted(proof.glob("*.json")):
        record = json.loads(read_regular(path, 64 * 1024))
        if str(record.get("worker")) + ".json" != path.name:
            raise ValueError("worker import record does not match its file name")
        records[record["worker"]] = record
    expected = {"controller", *("gw%d" % index for index in range(workers))}
    missing = sorted(expected - set(records))
    unselected = sorted(name for name, record in records.items() if record.get("selected") is not True)
    return {"workers": workers, "records": records, "missing": missing, "unselected": unselected,
            "outcome": "passed" if not missing and not unselected else "failed"}


def _run_pytest(root, destination, arguments, timeout, proof: Path | None = None):
    """Drain output with a fixed retention budget; reap the actual pytest child."""
    selector = selectors.DefaultSelector()
    try:
        # Editable installs may otherwise select another checkout. Freeze and
        # prove the package import before pytest/plugins can import project code.
        bootstrap = "\n".join((
            "import sys, runpy",
            "from pathlib import Path",
            "source = Path(sys.argv[1]).resolve()",
            "sys.path.insert(0, str(source))",
            "import active_computeference",
            "if Path(active_computeference.__file__).resolve().parent != source / 'active_computeference':",
            "    raise RuntimeError('pytest did not import the selected source checkout')",
            "sys.argv = ['pytest', *sys.argv[2:]]",
            "runpy.run_module('pytest', run_name='__main__')",
        ))
        child = subprocess.Popen(
            [sys.executable, "-B", "-c", bootstrap, str(root / "src"), *arguments],
            cwd=root, env=_pytest_environment(root, proof),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    except BaseException:
        selector.close()
        raise
    deadline = time.monotonic() + timeout
    observed, retained, timed_out = 0, 0, False
    try:
        selector.register(child.stdout, selectors.EVENT_READ)
        with (destination / "pytest.log").open("xb") as log:
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                for key, _ in selector.select(min(0.2, remaining)):
                    chunk = os.read(key.fd, 64 * 1024)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    observed += len(chunk)
                    saved = chunk[:max(0, MAX_LOG_BYTES - retained)]
                    log.write(saved)
                    retained += len(saved)
            if timed_out:
                child.kill()
            code = child.wait(timeout=max(0.1, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        timed_out = True
        child.kill()
        code = child.wait()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        selector.close()
        child.stdout.close()
    return {"status": "timed-out" if timed_out else "passed" if code == 0 else "failed",
            "exit_code": code, "timeout_seconds": timeout, "log_bytes": retained,
            "log_truncated": observed > retained,
            "direct_child_reaped": code is not None,
            "descendant_cleanup": "unverified"}


def validate_software(
    destination: Path | str, *, run_tests: bool = True, test_timeout: int = 900, workers: int = 0
) -> dict:
    """Run current-source host checks, preserving their result even when unsuccessful.

    Use a separate test supervisor when descendant cleanup requires verification.
    This function does not acquire admission or certify native/scientific coverage.
    """
    if type(run_tests) is not bool:
        raise ValueError("run_tests must be an explicit boolean")
    if type(test_timeout) is not int or not 1 <= test_timeout < 3600:
        raise ValueError("test_timeout must be an integer in 1..3599 seconds")
    workers = _admit_workers(workers)
    root = project_root().resolve()
    if Path(__file__).resolve().parent != root / "src/active_computeference" or not (root / "tests").is_dir():
        raise ValueError("software validation requires imports from the selected source checkout")
    from .lab import is_guest

    if is_guest():
        raise ValueError("this selector is for host software checks; use the separate guest suite")
    destination = _destination(root, Path(destination))
    result = {
        "schema_version": "active-computeference.software-validation.v1",
        "status": "inconclusive", "outcome": "failed", "source_stable": False,
        "scope": "host mathematics and file/schema checks" if run_tests else "file/schema checks only",
        "runtime_python": sys.version.split()[0], "source_root": str(root),
        "tests": {"status": "not-run", "workers": workers,
                  "arguments": host_test_arguments(destination / "pytest.xml", root=root, workers=workers)},
        "coverage": None, "required_branch_coverage_percent": 90,
        "native_qualification": False, "scientific_advancement": False,
        "limitations": [
            "Passing host software checks do not establish aggregate first-party branch coverage.",
            "Guest/backend cases and real process-fault exercises are excluded.",
            "Native qualification, H13 and scientific phase admission remain separate.",
        ],
    }
    try:
        result["source_before"] = software_identity(root)
        result["schemas"] = export_schemas(check=True)
        result["source_integrity"] = verify_sources()
        from .generative.catalog import build_model_catalog

        catalog = build_model_catalog(root)
        result["generative_catalog"] = {
            "status": "completed", "outcome": "passed",
            "catalog_sha256": catalog["catalog_sha256"], "counts": catalog["counts"],
            "scope": "Exact selected source, probability-law and typed relationship admission; no inference or native qualification",
        }
        checks_passed = result["schemas"]["status"] == "completed" and result["source_integrity"]["outcome"] == "passed"
        if run_tests and checks_passed:
            result["pytest_version"] = importlib.metadata.version("pytest")
            proof = None
            if workers:
                result["xdist_version"] = importlib.metadata.version("pytest-xdist")
                proof = destination / "worker-imports"
                proof.mkdir(mode=0o700)
            result["tests"].update(_run_pytest(root, destination, result["tests"]["arguments"], test_timeout, proof))
            if proof is not None:
                result["tests"]["worker_imports"] = worker_import_proof(proof, workers)
                if result["tests"]["worker_imports"]["outcome"] != "passed" and result["tests"]["status"] == "passed":
                    result["tests"]["status"] = "failed"
            if (destination / "pytest.xml").exists():
                read_regular(destination / "pytest.xml", 16 * 1024 * 1024)
        result["source_after"] = software_identity(root)
        result["source_stable"] = result["source_before"] == result["source_after"]
        passed = checks_passed and result["source_stable"] and (not run_tests or result["tests"]["status"] == "passed")
        unavailable = result["source_integrity"]["status"] == "unavailable"
        result.update(
            status=(
                "unavailable"
                if unavailable
                else ("completed" if result["source_stable"] else "inconclusive")
            ),
            outcome="unavailable" if unavailable else ("passed" if passed else "failed"),
        )
    except Exception as error:
        result["error"] = {"type": type(error).__name__, "message": str(error)}
        if isinstance(error, subprocess.TimeoutExpired):
            result["tests"].update(status="timed-out", timeout_seconds=test_timeout)
    (destination / "validation.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result
