"""Bounded genuine Alive2 refinement with an independent finite bitvector oracle.

This predefined standalone-IR family admits defined i8 inputs only. It does not
claim LLVM18 translation validation, interprocedural support or C equivalence.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable

from .language_trials import _complete, _tool

# SSA names, widths and transformations are fixed project code. Requests select
# this family; equation text, user IR and arbitrary source are never evaluated.
REFINEMENTS = (
    ("add-zero", "%r = add i8 %x, 0\n =>\n%r = %x\n", "add-zero", True),
    ("and-full", "%r = and i8 %x, 255\n =>\n%r = %x\n", "and-full", True),
    ("xor-zero", "%r = xor i8 %x, 0\n =>\n%r = %x\n", "xor-zero", True),
    ("double-shift", "%r = add i8 %x, %x\n =>\n%r = shl i8 %x, 1\n", "double-shift", True),
    ("corrupted-add", "%r = add i8 %x, 1\n =>\n%r = %x\n", "corrupted-add", False),
    ("corrupted-mask", "%r = and i8 %x, 127\n =>\n%r = %x\n", "corrupted-mask", False),
)


def enumerate_refinement(name: str) -> dict:
    if name not in {item[0] for item in REFINEMENTS}:
        raise ValueError("unknown predefined refinement")
    mismatches = []
    for value in range(256):
        if name == "add-zero":
            source, target = (value + 0) % 256, value
        elif name == "and-full":
            source, target = value & 255, value
        elif name == "xor-zero":
            source, target = value ^ 0, value
        elif name == "double-shift":
            source, target = (value + value) % 256, (value * 2) % 256
        elif name == "corrupted-add":
            source, target = (value + 1) % 256, value
        else:
            source, target = value & 127, value
        if source != target:
            mismatches.append(
                {"input_uint8": str(value), "source_uint8": str(source), "target_uint8": str(target)}
            )
    return {
        "algorithm": "independent-exhaustive-defined-i8-v1",
        "enumerated_inputs": 256,
        "equivalent_for_defined_inputs": not mismatches,
        "mismatch_count": len(mismatches),
        "first_counterexample": mismatches[0] if mismatches else None,
        "poison_inputs": "excluded",
        "undef_inputs": "excluded",
    }


def classify_refinement(result: dict) -> str:
    """Alive2 can exit0 for a refuted transformation; inspect actual proof text."""
    if not _complete(result) or result.get("termination_reason") is not None:
        return "inconclusive"
    success = result.get("stdout", "").count("Transformation seems to be correct!")
    error = result.get("stderr", "")
    if success == 1 and not error.strip():
        return "proved"
    if success == 0 and "ERROR: Value mismatch" in error and "Example:" in error:
        return "refuted"
    return "inconclusive"


def alive2_trials(path: Path, run: Callable) -> dict:
    alive = _tool("alive2-standalone")
    version = run([alive, "--version"], timeout=5)
    trials = []
    for name, text, reference_name, expected in REFINEMENTS:
        program = "Name: " + name + "\n" + text
        source = path / (name + ".opt")
        source.write_text(program)
        reference = enumerate_refinement(reference_name)
        result = run(
            [
                alive,
                "-disable-poison-input",
                "-disable-undef-input",
                "-smt-to:2000",
                "-smt-random-seed:0",
                "-max-mem:256",
                str(source),
            ],
            timeout=15,
        )
        classification = classify_refinement(result)
        trials.append(
            {
                "event_kind": "alive2.refinement",
                "workload": name,
                "source_sha256": hashlib.sha256(program.encode()).hexdigest(),
                "observed_classification": classification,
                "native_execution": result,
                "independent_reference": reference,
                "prespecified_equivalence": expected,
                "oracle_equal": reference["equivalent_for_defined_inputs"] is expected
                and classification == ("proved" if expected else "refuted"),
                "fault_context": "deliberately-corrupted-optimization"
                if not expected
                else "valid-refinement",
                "regression_adoption": "not-requested",
            }
        )
    return {
        "family": "alive2-standalone-defined-i8-v1",
        "version": version,
        "trials": trials,
        "assertions": [
            {
                "assertion": "four bounded Alive2 refinements prove and two deliberate corruptions refute, agreeing with independent exhaustive256-input references",
                "passed": _complete(version) and all(t["oracle_equal"] for t in trials),
            }
        ],
        "limitations": [
            "Pinned2021 standalone Alive2 IR candidate with explicit non-poison/non-undef i8 input domain.",
            "Not LLVM18 translation validation, LLVM pass-plugin coverage, C-to-IR refinement, or whole-language proof.",
            "Exact finite reference covers only declared defined i8 inputs; solver timeouts/unknowns are inconclusive, never proofs.",
            "Deliberate negative witnesses remain distinct from unresolved observed discrepancies; no automatic regression adoption.",
        ],
    }
