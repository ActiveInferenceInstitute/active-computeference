"""Bounded official Core/WASI adapters, never a general equation evaluator."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tarfile
import urllib.request
from pathlib import Path
from typing import Callable
from uuid import uuid4

from active_computeference.files import read_project_regular
from active_computeference.lab import is_guest
from active_computeference.native.language_trials import classify_wasm
from active_computeference.paths import project_root

from .population import CONTEXTS, wasm_inputs

ARCHIVE_NAMES = ("core-tests", "wasi-tests", "wasi-binaries")
ARCHIVE_CACHE = Path(".local/share/computeference/native/official-wasm")
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024


def forms(text: str) -> list[str]:
    """Frame WAST s-expressions while respecting strings and nested comments."""
    result, depth, block, start, index = [], 0, 0, None, 0
    quoted = escaped = False
    while index < len(text):
        pair, char = text[index : index + 2], text[index]
        if block:
            if pair == "(;":
                block += 1
                index += 2
                continue
            if pair == ";)":
                block -= 1
                index += 2
                continue
        elif quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif pair == ";;":
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline + 1
            continue
        elif pair == "(;":
            block = 1
            index += 2
            continue
        elif char == '"':
            quoted = True
        elif char == "(":
            if depth == 0:
                start = index
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("unbalanced WAST framing")
            if depth == 0:
                result.append(text[start : index + 1])
                start = None
        index += 1
    if depth or quoted or block:
        raise ValueError("incomplete WAST source")
    return result


def integer(text: str, bits: int = 32) -> int:
    value = int(text.replace("_", ""), 0) if "x" in text.lower() else int(text.replace("_", ""))
    value %= 1 << bits
    return value - (1 << bits) if value >= 1 << (bits - 1) else value


def _archive_path(name: str, pin: dict) -> Path:
    if name not in ARCHIVE_NAMES:
        raise ValueError("one fixed official WebAssembly archive is required")
    if (
        type(pin["bytes"]) is not int
        or not 0 < pin["bytes"] <= MAX_ARCHIVE_BYTES
        or not re.fullmatch(r"[0-9a-f]{64}", pin["sha256"])
    ):
        raise ValueError("invalid official WebAssembly archive pin: " + name)
    return ARCHIVE_CACHE / (name + "-" + pin["sha256"] + ".tar.gz")


def _verify_archive(name: str, body: bytes, pin: dict) -> bytes:
    if len(body) != pin["bytes"] or hashlib.sha256(body).hexdigest() != pin["sha256"]:
        raise ValueError("official WebAssembly archive differs from admitted bytes: " + name)
    return body


def _read_cached_archive(home: Path, name: str, pin: dict) -> bytes:
    relative = _archive_path(name, pin)
    return _verify_archive(name, read_project_regular(home, relative, pin["bytes"]), pin)


def _publish_cached_archive(home: Path, name: str, body: bytes, pin: dict) -> bytes:
    relative = _archive_path(name, pin)
    _verify_archive(name, body, pin)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(home.resolve(strict=True), flags)
    try:
        for component in relative.parts[:-1]:
            try:
                os.mkdir(component, mode=0o700, dir_fd=directory)
            except FileExistsError:
                pass
            child = os.open(component, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        temporary = "." + uuid4().hex + ".tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, relative.name, src_dir_fd=directory, dst_dir_fd=directory)
            except FileExistsError:
                pass  # A concurrent producer may have installed exact bytes.
        finally:
            os.unlink(temporary, dir_fd=directory)
    finally:
        os.close(directory)
    return _read_cached_archive(home, name, pin)


def _archive_payload(home: Path, name: str, pin: dict) -> bytes:
    try:
        return _read_cached_archive(home, name, pin)
    except FileNotFoundError:
        pass
    from active_computeference.native.probes import ProbeUnavailable

    try:
        with urllib.request.urlopen(pin["url"], timeout=90) as response:
            body = response.read(pin["bytes"] + 1)
    except OSError as error:
        raise ProbeUnavailable(
            "official WebAssembly archive acquisition failed for " + name + " (" + type(error).__name__ + ")"
        ) from error
    return _publish_cached_archive(home, name, body, pin)


def _archive_pins() -> dict:
    return json.loads((project_root() / "profiles/os-runtime-native-pins.json").read_text())["sources"]


def prepare_source_archives() -> dict:
    """Acquire and verify the three fixed inputs inside the VM before cohort admission."""
    if not is_guest():
        raise RuntimeError("official WebAssembly archive preparation requires the dedicated VM")
    home = Path.home()
    pins = _archive_pins()
    prepared = {}
    for name in ARCHIVE_NAMES:
        pin = pins[name]
        payload = _archive_payload(home, name, pin)
        prepared[name] = {
            "path": str(home / _archive_path(name, pin)),
            "sha256": pin["sha256"],
            "bytes": len(payload),
        }
    return prepared


def source_archive(name: str, directory: Path) -> tuple[Path, dict]:
    if name not in ARCHIVE_NAMES:
        raise ValueError("one fixed official WebAssembly archive is required")
    pin = _archive_pins()[name]
    raw = _archive_payload(Path.home(), name, pin)
    destination = directory / name
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    archive = destination / "source.tar.gz"
    archive.write_bytes(raw)
    with tarfile.open(archive) as document:
        members = document.getmembers()
        if len(members) > 20000 or sum(m.size for m in members) > 512 * 1024 * 1024:
            raise ValueError("official archive exceeds bounded extraction")
        document.extractall(destination, filter="data")
    roots = [p for p in destination.iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise ValueError("official archive must have one source root")
    return roots[0], pin


def official_core_trap_matches(result: dict, message: str | None) -> bool:
    return message in ("integer divide by zero", "integer overflow") and classify_wasm(result) == {
        "kind": "trap",
        "value": message,
    }


def core_trials(directory: Path, run: Callable, executable: str, group: str) -> dict:
    root, pin = source_archive("core-tests", directory)
    file = root / "i32.wast"
    script = forms(file.read_text())
    modules = [x for x in script if re.match(r"\(module(?:\s|\))", x)]
    if not modules:
        raise ValueError("official i32 module missing")
    module = directory / "official-i32.wat"
    module.write_text(modules[0])
    schedule = {"fit": 0, "validation": 1, "heldout": 2}
    trials, unsupported = [], []
    candidates = [x for x in script if x.startswith("(assert_return") or x.startswith("(assert_trap")]
    for index, statement in enumerate(candidates):
        if index % 3 != schedule[group]:
            continue
        invoke = re.search(r'\(invoke "([^"\\]+)"((?:\s+\(i32.const\s+[-+a-zA-Z0-9_x]+\))*)\)', statement)
        if invoke is None:
            unsupported.append(
                {"case_index": index, "reason": "outside fixed i32 invoke adapter", "source": statement}
            )
            continue
        values = re.findall(r"\(i32.const\s+([-+a-zA-Z0-9_x]+)\)", invoke[2])
        args = [str(integer(v)) for v in values]
        expected = re.findall(r"\(i32.const\s+([-+a-zA-Z0-9_x]+)\)", statement[invoke.end() :])
        result = run([executable, "run", "--invoke", invoke[1], str(module), *args], timeout=10)
        raw_value = result.get("stdout", "").strip()
        observed = integer(raw_value) if re.fullmatch(r"-?[0-9]+", raw_value) else None
        if statement.startswith("(assert_return"):
            match = result.get("returncode") == 0 and len(expected) == 1 and observed == integer(expected[0])
            reference = (
                {"kind": "value", "int32": str(integer(expected[0]))}
                if len(expected) == 1
                else {"kind": "unsupported"}
            )
        else:
            trap = re.search(r'"([^"\\]+)"\s*\)$', statement)
            reference = {"kind": "trap", "message": trap[1] if trap else None}
            match = official_core_trap_matches(result, reference["message"])
        complete = (
            result.get("termination_reason") is None
            and result.get("output_truncated") is False
            and result.get("executable_unchanged") is True
        )
        trials.append(
            {
                "case_id": "official-i32-" + str(index),
                "source_assertion": statement,
                "observed": {
                    "int32": str(observed) if observed is not None else None,
                    "returncode": result.get("returncode"),
                    "stderr": result.get("stderr"),
                },
                "reference": reference,
                "execution": result,
                "outcome": "passed" if match and complete else "failed",
            }
        )
    return {
        "outcome": "passed"
        if trials and not unsupported and all(t["outcome"] == "passed" for t in trials)
        else "failed",
        "trials": trials,
        "unadmitted": unsupported,
        "source_pin": pin,
        "source_file_sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
        "admitted_features": [
            "Core i32 arithmetic, bitwise, shifts, comparisons, conversions in first official i32 module; all invoke assertions divided into disjoint prespecified groups"
        ],
        "reference_role": "unaltered official WebAssembly Core i32 expected-value/trap assertions; project adapter only transports arguments/results",
    }


def wasi_trials(directory: Path, run: Callable, executable: str, group: str) -> dict:
    root, pin = source_archive("wasi-binaries", directory)
    source_root, source_pin = source_archive("wasi-tests", directory)
    tests = sorted(p for p in root.rglob("*.wasm") if "/wasm32-wasip1/" in str(p) and "/testsuite/" in str(p))
    # Host-directory access tests require explicit sandbox preopens and are a
    # distinct contract. This admitted official subset has no preopens/network.
    selected = [
        p
        for p in tests
        if p.stem
        in {
            "fd_write-to-stdout",
            "clock_getres-monotonic",
            "clock_getres-realtime",
            "clock_gettime-monotonic",
            "clock_gettime-realtime",
            "sock_shutdown-invalid_fd",
            "sock_shutdown-not_sock",
            "big_random_buf",
            "proc_exit-success",
        }
    ]
    records = []
    for path in selected:
        configurations = list(source_root.rglob(path.stem + ".json"))
        if len(configurations) > 1:
            raise ValueError("official WASI test configuration is ambiguous")
        configuration = json.loads(configurations[0].read_text()) if configurations else {}
        if (
            not isinstance(configuration, dict)
            or set(configuration) - {"stdout", "stderr", "exit_code"}
            or any(
                not isinstance(configuration[name], str)
                for name in ("stdout", "stderr")
                if name in configuration
            )
            or type(configuration.get("exit_code", 0)) is not int
            or path.stem == "fd_write-to-stdout"
            and "stdout" not in configuration
        ):
            raise ValueError("official WASI test configuration is outside the fixed no-preopen adapter")
        result = run([executable, "run", str(path)], timeout=15)
        matches = result.get("returncode") == configuration.get("exit_code", 0) and all(
            result.get(name) == configuration[name] for name in ("stdout", "stderr") if name in configuration
        )
        records.append(
            {
                "case_id": str(path.relative_to(root)),
                "binary_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "execution": result,
                "observed_returncode": result.get("returncode"),
                "reference": {
                    "returncode": configuration.get("exit_code", 0),
                    "stdout": configuration.get("stdout"),
                    "stderr": configuration.get("stderr"),
                    "configuration_source_sha256": hashlib.sha256(configurations[0].read_bytes()).hexdigest()
                    if configurations
                    else None,
                    "role": "official WASI binary self-checks and unaltered independent source configuration outputs; exact source and compiled binary archives retained",
                },
                "outcome": "passed"
                if matches
                and not result.get("termination_reason")
                and result.get("output_truncated") is False
                else "failed",
            }
        )
    return {
        "outcome": "passed"
        if len(records) >= 6 and all(x["outcome"] == "passed" for x in records)
        else "unavailable"
        if not records
        else "failed",
        "trials": records,
        "source_pin": pin,
        "reference_source_pin": source_pin,
        "available_binary_count": len(tests),
        "admission": "Preview1 clocks, random and stdout plus invalid socket descriptors; no preopens or network granted",
        "group": group,
    }


def integer_projection_trials(directory: Path, run: Callable, executable: str, group: str) -> dict:
    """Fresh, separately reserved inputs to fixed official i32 exports."""

    trials = []
    module = directory / "official-i32.wat"
    for context in CONTEXTS["S03"]:
        for left, right in wasm_inputs(group, context):
            trial = len(trials)
            operation = context.removeprefix("i32_").removesuffix("_nonzero").removesuffix("_zero")
            result = run(
                [
                    executable,
                    "run",
                    "--invoke",
                    operation,
                    str(module),
                    str(integer(str(left))),
                    str(integer(str(right))),
                ],
                timeout=10,
            )
            observed = classify_wasm(result)
            if operation == "div_u" and right == 0:
                expected = {"kind": "trap", "value": "integer divide by zero"}
            else:
                value = (
                    left + right
                    if operation == "add"
                    else left * right
                    if operation == "mul"
                    else left ^ right
                    if operation == "xor"
                    else left // right
                )
                expected = {"kind": "value", "value": str(integer(str(value)))}
            trials.append(
                {
                    "trial_id": trial,
                    "model_context": context,
                    "operation": operation,
                    "inputs_uint32": [str(left), str(right)],
                    "observed": observed,
                    "reference": expected,
                    "execution": result,
                }
            )
    result = {
        "trials": trials,
        "reference_role": "independent unbounded-integer modulo32 evaluator and defined divide-by-zero trap contract; inputs disjoint from official assertion corpus and across groups",
        "input_derivation": "SHA256 active-computeference-core-v5:group:context:index; exact independently regenerated uint32 pairs",
        "module_sha256": hashlib.sha256(module.read_bytes()).hexdigest(),
        "query": "attributed native Core trap occurrence per separately declared integer operation/divisor context, not runtime unreliability",
    }
    reference = assess_integer_projection(result, group)
    result.update(outcome=reference["outcome"], independent_reference=reference)
    return result


def assess_integer_projection(value: dict, group: str) -> dict:
    """Reparse every raw subprocess and recompute all640 expected values/traps."""

    checks, reasons = [], []
    trials = value.get("trials", [])
    expected_calls = [
        (context, left, right) for context in CONTEXTS["S03"] for left, right in wasm_inputs(group, context)
    ]
    if len(trials) != len(expected_calls):
        reasons.append("all640 distinct context-bound native calls required")
    for index, (trial, (context, left, right)) in enumerate(zip(trials, expected_calls)):
        operation = context.removeprefix("i32_").removesuffix("_nonzero").removesuffix("_zero")
        if right == 0 and operation == "div_u":
            expected = {"kind": "trap", "value": "integer divide by zero"}
        else:
            number = (
                left + right
                if operation == "add"
                else left * right
                if operation == "mul"
                else left ^ right
                if operation == "xor"
                else left // right
            )
            expected = {"kind": "value", "value": str(integer(str(number)))}
        actual = classify_wasm(trial.get("execution", {}))
        argv = trial.get("execution", {}).get("argv", [])
        passed = (
            trial.get("trial_id") == index
            and trial.get("model_context") == context
            and trial.get("operation") == operation
            and trial.get("inputs_uint32") == [str(left), str(right)]
            and trial.get("reference") == expected
            and trial.get("observed") == actual == expected
            and len(argv) == 7
            and argv[1:4] == ["run", "--invoke", operation]
            and argv[-2:] == [str(integer(str(left))), str(integer(str(right)))]
            and isinstance(trial.get("execution", {}).get("executable_sha256"), str)
            and bool(re.fullmatch(r"[0-9a-f]{64}", trial["execution"]["executable_sha256"]))
        )
        checks.append(
            {
                "trial_id": index,
                "model_context": context,
                "observed": actual,
                "reference": expected,
                "matches": passed,
            }
        )
    return {
        "outcome": "passed" if not reasons and all(x["matches"] for x in checks) else "failed",
        "checks": checks,
        "reasons": reasons,
        "reference_role": "independent exact modulo32 arithmetic/defined-trap oracle and raw native argv/output classifier, separately regenerated per-context inputs",
    }
