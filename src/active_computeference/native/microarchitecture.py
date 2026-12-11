"""Independent pinned gem5 O3/cache and Ruby simulation probes."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Callable


def _statistics(path: Path) -> dict[str, Any]:
    values = {}
    if path.is_file() and path.stat().st_size < 4 * 1024 * 1024:
        for line in path.read_text().splitlines():
            fields = line.split()
            if len(fields) >= 2 and not line.startswith("-"):
                try:
                    token = fields[1]
                    if re.fullmatch(r"[+-]?[0-9]+", token):
                        integer = int(token)
                        values[fields[0]] = integer if abs(integer) <= (1 << 53) - 1 else str(integer)
                    else:
                        value = float(token)
                        # gem5 emits nan for undefined ratios; it is unavailable data.
                        values[fields[0]] = value if math.isfinite(value) else None
                except ValueError:
                    pass
    return values


def _guest_exit(receipt: dict[str, Any]) -> dict[str, Any]:
    """Admit the simulated exit, since se.py does not propagate its status."""
    trace = receipt.get("stdout", "") + "\n" + receipt.get("stderr", "")
    exits = re.findall(r"^Exiting @ tick ([0-9]+) because (.+)$", trace, re.MULTILINE)
    markers = [line for line in trace.splitlines() if line.startswith("Simulated exit code")]
    statuses = [
        int(match.group(1))
        for line in markers
        if (match := re.fullmatch(r"Simulated exit code not 0! Exit code is (-?[0-9]+)", line))
    ]
    normal = len(exits) == 1 and exits[0][1] == "exiting with last active thread context"
    complete = (
        receipt.get("outcome") == "passed"
        and receipt.get("returncode") == 0
        and not receipt.get("output_truncated", False)
        and receipt.get("termination_reason") is None
    )
    status = statuses[0] if len(statuses) == len(markers) == 1 else 0 if not markers and normal else None
    return {
        "accepted": complete and normal and not markers,
        "trace_complete": complete,
        "exit_tick": exits[0][0] if len(exits) == 1 else None,
        "exit_cause": exits[0][1] if len(exits) == 1 else None,
        "simulated_exit_status": status,
        "status_basis": "pinned Simulation.py emits an explicit marker for nonzero simulated status",
    }


def probe_gem5(path: Path, run: Callable) -> dict[str, Any]:
    from .probes import ProbeUnavailable, _check, _tool

    executable = Path(_tool("gem5.opt")).resolve()
    source = executable.parents[2]
    script = source / "configs" / "deprecated" / "example" / "se.py"
    if not script.is_file():
        raise ProbeUnavailable(
            "gem5 needs its pinned source-bound syscall-emulation configuration, not an unrelated installed config"
        )
    code = """.globl _start
_start:
 adrp x2,scratch
 add x2,x2,:lo12:scratch
 str xzr,[x2]
 mov x1,#128
1: ldr x0,[x2]
 add x0,x0,#1
 str x0,[x2]
 subs x1,x1,#1
 b.ne 1b
 ldr x0,[x2]
 cmp x0,#128
 cset x0,ne
 mov x8,#93
 svc #0
.section .data
.balign 64
scratch: .xword 0
"""
    assembly, binary = path / "o3-workload.S", path / "o3-workload.elf"
    assembly.write_text(code)
    compiled = run(
        [
            _tool("clang"),
            "--target=aarch64-linux-gnu",
            "-static",
            "-nostdlib",
            "-fuse-ld=lld",
            str(assembly),
            "-o",
            str(binary),
        ],
        timeout=15,
    )
    if compiled["outcome"] != "passed":
        return {
            "assertions": [_check("independent gem5 workload compiles", False)],
            "scope": "native toolchain fixture admission",
            "target_kind": "reference",
            "evidence_plane": "semantic-test",
        }
    results = []
    checks = []
    for configuration, options in (("o3-classic", ["--caches", "--l2cache"]), ("o3-ruby", ["--ruby"])):
        output = path / configuration
        receipt = run(
            [
                str(executable),
                "--outdir=" + str(output),
                str(script),
                "--cpu-type=ArmO3CPU",
                "--num-cpus=1",
                "--mem-size=64MiB",
                "--maxinsts=10000",
                "--cmd=" + str(binary),
                *options,
            ],
            timeout=40,
        )
        statistics = _statistics(output / "stats.txt")
        config_path = output / "config.json"
        config = (
            json.loads(config_path.read_text())
            if config_path.is_file() and config_path.stat().st_size <= 4 * 1024 * 1024
            else None
        )
        instructions = statistics.get("simInsts", statistics.get("sim_insts", 0))
        instructions = int(instructions) if isinstance(instructions, (int, str)) else 0
        guest_exit = _guest_exit(receipt)
        checks.append(
            _check(
                f"gem5 {configuration} executes bounded independent ARM integer workload",
                guest_exit["accepted"] and instructions >= 640,
            )
        )
        if configuration == "o3-ruby":
            checks.append(
                _check(
                    "Ruby hierarchy exists in emitted simulator configuration",
                    config is not None and "ruby" in config.get("system", {}),
                )
            )
        results.append(
            {
                "configuration": configuration,
                "simulated_statistics": statistics,
                "config": config,
                "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest()
                if config_path.is_file()
                else None,
                "outcome": receipt["outcome"],
                "guest_exit": guest_exit,
            }
        )
    return {
        "assertions": checks,
        "configurations": results,
        "target_kind": "emulated",
        "evidence_plane": "simulator-comparison",
        "source_configuration_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
        "workload_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "workload_contract": "128 dependent load/increment/store iterations on one cache-aligned RAM word; exact final value128 checked by target exit status",
        "scope": "pinned gem5 ArmO3CPU classic-cache and Ruby simulation; simulated cycles are not target physical timing calibration",
    }
