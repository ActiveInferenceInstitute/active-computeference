"""Predefined conditional Beta factors; no pooling and no backend substitution.

GNN owns the parameter axis and priors. The adapter dispatches each admitted
factor to the requested native scalar algorithm and retains every response.
Independence of context parameters is an explicit model assumption, not an
inference that independent workloads or independent layer posteriors exist.
"""

from __future__ import annotations


def context_seed(seed: int, index: int) -> int:
    return (seed + index) % 2**32


def execute(model, backend, seed, config):
    from . import infer

    p = model["parameters"]
    batch = None
    if backend == "rxinfer":
        from .rxinfer import execute_contextual

        factors, batch = execute_contextual(model, seed, config)
    else:
        factors = [
            infer(
                "beta_bernoulli",
                {"alpha": a, "beta": b},
                [row["value"] for row in model["observations"] if row["context"] == index],
                backend=backend,
                seed=context_seed(seed, index),
                **dict(config),
            )
            for index, (a, b) in enumerate(zip(p["alpha"], p["beta"], strict=True))
        ]
    complete = all(row["status"] == "completed" for row in factors) and (batch is None or batch["completed"])
    failures = [row["status"] for row in factors if row["status"] != "completed"]
    # Preserve the actual failed/unavailable native responses; never replace a
    # missing factor with its analytic answer or publish a pooled posterior.
    status = "completed" if complete else (failures[0] if failures else batch["status"])
    return {
        "status": status,
        "executed": all(row["executed"] is True for row in factors)
        if complete
        else (
            True
            if any(row["executed"] is True for row in factors)
            else None
            if any(row["executed"] is None for row in factors)
            else False
        ),
        "used_backend": backend if complete else None,
        "algorithm": "contextual_beta_bernoulli_factors_v1",
        "posterior": {"contexts": [row["posterior"] for row in factors]} if complete else None,
        "context_results": factors,
        "diagnostics": {
            "exact": complete and all(row["diagnostics"].get("exact") is True for row in factors),
            "diagnostic_gate_passed": complete
            and all(
                row["diagnostics"].get("exact") is True
                or row["diagnostics"].get("diagnostic_gate_passed") is True
                for row in factors
            ),
            "factorization": "separate GNN-declared conditional parameters; no shared pooled rate",
            "precision_by_context": [row.get("diagnostics", {}).get("precision") for row in factors],
            **({"native_batch": batch} if batch is not None else {}),
        },
        **(
            {"evidence_references": batch["evidence_references"]}
            if batch is not None and "evidence_references" in batch
            else {}
        ),
        **(
            {}
            if complete
            else {
                "error": {
                    "code": "context_inference_incomplete",
                    "message": "At least one requested context/backend failed; inspect retained context_results",
                }
            }
        ),
    }
