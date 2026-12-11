"""Closed-loop experiments with a separate stochastic process and agent model.

This is an explicitly modeled plant, not a physical or operating-system controller.
Production experiment entrypoints execute it only inside the dedicated VM.
"""

from __future__ import annotations

import math

import numpy as np

from .inference import infer, plan_discrete
from .inference.contextual import context_seed


def simulate_control(
    agent: dict,
    process: dict,
    *,
    steps: int = 8,
    horizon: int = 2,
    backend: str = "analytic",
    seed: int = 0,
    allowed_actions: list[int] | None = None,
) -> dict:
    if type(steps) is not int or not 1 <= steps <= 32 or type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("steps must be1..32 and seed a uint32")
    for model in (agent, process):
        if model.get("family") != "discrete_pomdp":
            raise ValueError("agent and process must be separate admitted discrete_pomdp model records")
    a, p = agent["parameters"], process["parameters"]
    if (
        len(a["initial"]) != len(p["initial"])
        or len(a["emission"][0]) != len(p["emission"][0])
        or len(a["transition"]) != len(p["transition"])
    ):
        raise ValueError("agent/process state, observation, and action interfaces must match")
    rng = np.random.default_rng(seed)
    state = int(rng.choice(len(p["initial"]), p=p["initial"]))
    belief = list(a["initial"])
    receipts = []
    total_cost = 0.0
    for tick in range(steps):
        observation = int(rng.choice(len(p["emission"][state]), p=p["emission"][state]))
        estimation = infer(
            "hmm",
            {"initial": belief, "transition": np.eye(len(belief)).tolist(), "emission": a["emission"]},
            [observation],
            backend=backend,
            seed=context_seed(seed, tick),
        )
        if estimation["status"] != "completed":
            return {
                "status": "failed",
                "reason": "controller inference did not complete",
                "inference": estimation,
                "steps": receipts,
            }
        from .inference.hmm_probability import require_float64_belief
        from .inference.precision import NumericPrecisionError

        try:
            posterior = require_float64_belief(estimation["posterior"]["filtered"][0])
        except NumericPrecisionError as error:
            return {
                "status": "unsupported",
                "reason": str(error),
                "inference": estimation,
                "steps": receipts,
                "physical_or_os_actuation": False,
                "error": {"code": "numeric_precision_unsupported"},
            }
        proposal = plan_discrete(
            initial=posterior,
            transition=a["transition"],
            emission=a["emission"],
            preferences=a["preferences"],
            horizon=horizon,
            allowed_actions=allowed_actions,
        )
        if proposal["status"] != "completed":
            return {
                "status": proposal["status"],
                "reason": "controller planning did not complete",
                "policy": proposal,
                "steps": receipts,
                "physical_or_os_actuation": False,
            }
        action = proposal["selected_action"]
        if not 0 <= action < len(p["transition"]):
            raise ValueError("proposed action violates process capability contract")
        next_state = int(rng.choice(len(p["initial"]), p=p["transition"][action][state]))
        cost = -math.log(a["preferences"][observation])
        total_cost += cost
        receipts.append(
            {
                "tick": tick,
                "observation": observation,
                "true_process_state": state,
                "belief": posterior,
                "action": action,
                "next_process_state": next_state,
                "observed_preference_cost": cost,
                "policy": proposal,
                "inference": estimation,
                "action_scope": "stochastic model state only",
                "action_applied": True,
                "allowed_actions": allowed_actions,
            }
        )
        belief = (np.asarray(posterior) @ np.asarray(a["transition"][action])).tolist()
        state = next_state
    return {
        "status": "completed",
        "plane": "numerical-witness",
        "target_kind": "reference",
        "seed": seed,
        "backend": backend,
        "steps": receipts,
        "total_observed_preference_cost": total_cost,
        "constraints_violated": 0,
        "agent_semantic_sha256": agent.get("semantic_sha256"),
        "process_semantic_sha256": process.get("semantic_sha256"),
        "physical_or_os_actuation": False,
        "scope": "closed-loop bounded stochastic process simulation",
    }
