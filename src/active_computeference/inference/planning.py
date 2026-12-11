"""Finite discrete policy evaluation with explicit preferences and action limits."""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np
from scipy.special import logsumexp, xlogy

from .models import AdmissionError, bounded_integer, number, prepare, probability_vector


def plan_discrete(
    initial: list[float],
    transition: list[list[list[float]]],
    emission: list[list[float]],
    preferences: list[float],
    *,
    horizon: int = 3,
    precision: float = 1.0,
    max_policies: int = 65536,
    allowed_actions: list[int] | None = None,
) -> dict[str, Any]:
    """Enumerate open-loop policies using G = KL(Q(o)||P_pref(o)) + E[H(P(o|s))].

    transition[action,previous,next] and emission[state,observation] are row stochastic.
    Preferences are strictly positive observation probabilities. Feasibility is enforced
    by allowed_actions, independently of preferences. No action is sent to a real system.
    """
    bounded_integer(horizon, "horizon", 1, 8)
    bounded_integer(max_policies, "max_policies", 1, 100000)
    precision = number(precision, "precision", positive=True)
    if precision > 1e6:
        raise AdmissionError("precision must not exceed 1e6")
    if not isinstance(transition, (list, tuple)) or not 1 <= len(transition) <= 16:
        raise AdmissionError("provide 1 to 16 action transition matrices")
    for matrix in transition:
        prepare("categorical_hmm", {"initial": initial, "transition": matrix, "emission": emission}, [])
    preferences = probability_vector(preferences, "preferences")
    if len(preferences) != len(emission[0]) or any(x <= 0 for x in preferences):
        raise AdmissionError("preferences must contain a positive probability for every observation")
    if allowed_actions is None:
        allowed_actions = list(range(len(transition)))
    if not allowed_actions or len(set(allowed_actions)) != len(allowed_actions):
        raise AdmissionError("allowed_actions must be nonempty and unique")
    for action in allowed_actions:
        bounded_integer(action, "action", 0, len(transition) - 1)
    if len(allowed_actions) ** horizon > max_policies:
        raise AdmissionError("policy space exceeds max_policies")
    a, b, d, c = map(lambda x: np.asarray(x, dtype=np.float64), (emission, transition, initial, preferences))
    ambiguity_by_state = -np.sum(xlogy(a, a), axis=1)
    policies, scores = [], []
    for policy in itertools.product(allowed_actions, repeat=horizon):
        belief, risk, ambiguity, information_gain, expected_cost = d.copy(), 0.0, 0.0, 0.0, 0.0
        for action in policy:
            belief = belief @ b[action]
            predicted = belief @ a
            entropy = float(-np.sum(xlogy(predicted, predicted)))
            local_ambiguity = float(belief @ ambiguity_by_state)
            risk += float(np.sum(xlogy(predicted, predicted) - xlogy(predicted, c)))
            expected_cost += float(-np.sum(xlogy(predicted, c)))
            ambiguity += local_ambiguity
            information_gain += entropy - local_ambiguity
        score = risk + ambiguity
        scores.append(-precision * score)
        policies.append(
            {
                "actions": list(policy),
                "expected_free_energy": score,
                "risk": risk,
                "ambiguity": ambiguity,
                "expected_information_gain": information_gain,
                "expected_negative_log_preference": expected_cost,
            }
        )
    centered = np.asarray(scores, dtype=np.float64) - max(scores)
    normalizer = float(logsumexp(centered))
    probabilities = np.exp(centered - normalizer)
    if np.any(probabilities == 0) or not np.isfinite(probabilities).all():
        return {
            "status": "unsupported",
            "error": {
                "code": "numeric_precision_unsupported",
                "message": "positive feasible-policy probability is below float64 output range",
            },
            "algorithm": "finite_discrete_expected_free_energy_v1",
            "horizon": horizon,
            "precision": precision,
            "policies": policies,
            "action_probabilities": None,
            "selected_action": None,
            "executed_action": False,
            "objective": "KL(predicted_observation || preference) + expected_observation_entropy_given_state",
        }
    action_probability = [0.0] * len(transition)
    for policy, weight in zip(policies, probabilities, strict=True):
        probability = float(weight)
        policy["probability"] = probability
        action_probability[policy["actions"][0]] += probability
    return {
        "status": "completed",
        "algorithm": "finite_discrete_expected_free_energy_v1",
        "horizon": horizon,
        "precision": precision,
        "policies": policies,
        "action_probabilities": action_probability,
        "selected_action": int(np.argmax(action_probability)),
        "executed_action": False,
        "objective": "KL(predicted_observation || preference) + expected_observation_entropy_given_state",
    }


plan_policies = plan_discrete
