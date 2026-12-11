"""Bounded Bayesian comparison of named mathematical hypotheses."""

from __future__ import annotations

import math
from typing import Any

from scipy.special import logsumexp

from .models import FAMILIES, UNIT_MASS_TOLERANCE, AdmissionError, number
from .precision import NumericPrecisionError


def _posterior_weights(evidence, priors):
    """Normalize likelihoods without inventing zero support or infinite odds."""
    offset = max(value for value in evidence if value is not None)
    scores = []
    for value, prior in zip(evidence, priors, strict=True):
        if value is None:
            scores.append(-math.inf)
            continue
        # Center before adding priors: adding log(prior) or log(n) directly
        # to a huge log evidence can erase either in float64 arithmetic.
        score = value - offset + math.log(prior)
        if not math.isfinite(score):
            raise NumericPrecisionError("finite model log-evidence difference exceeds float64 range")
        scores.append(score)
    normalizer = float(logsumexp(scores))
    probabilities = [math.exp(score - normalizer) for score in scores]
    if any(value is not None and weight == 0 for value, weight in zip(evidence, probabilities, strict=True)):
        raise NumericPrecisionError("positive model posterior probability is below float64 output range")
    return scores, probabilities


def compare_models(
    candidates: dict[str, dict[str, Any]], data: Any, priors: dict[str, float] | None = None
) -> dict[str, Any]:
    """Compare exact evidence weights for data in the same observation space.

    All candidates must refer to the same data/units/observation regime. Model priors
    are separate from parameter priors. HMM evidence retains admitted source factor
    weights. This is a hypothesis comparison, not a finding that a physical fault was
    proved or that the best candidate is adequate.
    """
    from . import infer

    if not isinstance(candidates, dict) or not 1 <= len(candidates) <= 64:
        raise AdmissionError("provide 1 to 64 named candidate models")
    if not all(
        isinstance(model, dict) and "family" in model and "parameters" in model
        for model in candidates.values()
    ):
        raise AdmissionError("each candidate must contain family and parameters")
    kinds = {name: model.get("hypothesis_kind", "specified") for name, model in candidates.items()}
    if any(kind not in ("specified", "unknown_fault") for kind in kinds.values()):
        raise AdmissionError("hypothesis_kind must be specified or unknown_fault")
    unknown_names = [name for name, kind in kinds.items() if kind == "unknown_fault"]
    limits = {
        "causal_diagnosis": False,
        "candidate_adequacy": "unassessed",
        "global_identifiability": "unassessed",
        "unknown_faults_excluded": False,
        "unrepresented_faults": "unassessed",
    }
    unknown = {
        "assessment": "unassessed",
        "explicit_candidates": unknown_names,
        "posterior_mass": None,
        "all_unknown_faults_represented": False,
        "excluded": False,
    }
    families = [
        FAMILIES.get(model["family"]) if isinstance(model["family"], str) else None
        for model in candidates.values()
    ]
    if None in families:
        raise AdmissionError("candidate uses an unsupported family")
    observation_kinds = {
        "continuous" if family in ("gaussian_mean", "linear_gaussian_ssm") else "discrete"
        for family in families
    }
    if len(observation_kinds) != 1:
        raise AdmissionError("cannot compare continuous densities with discrete probability masses")
    if priors is None:
        priors = {name: 1 / len(candidates) for name in candidates}
    if not isinstance(priors, dict) or set(priors) != set(candidates):
        raise AdmissionError("model prior names must exactly match candidate names")
    weights = {name: number(priors[name], f"prior[{name}]", positive=True) for name in candidates}
    if any(weight > 1 for weight in weights.values()) or not math.isclose(
        math.fsum(weights.values()), 1.0, **UNIT_MASS_TOLERANCE
    ):
        raise AdmissionError("model priors must sum to one")
    outcomes = {
        name: infer(model["family"], model["parameters"], data, backend="analytic")
        for name, model in candidates.items()
    }
    rows = []
    for name, outcome in outcomes.items():
        if outcome["status"] not in ("completed", "impossible_evidence"):
            return {
                "status": "failed",
                "reason": f"candidate {name} was not admitted",
                "results": outcomes,
                "unknown_faults": unknown,
                "scope_limits": limits,
                "ambiguity": None,
            }
        posterior = outcome["posterior"]
        if outcome["family"] == "contextual_beta_bernoulli":
            # Conditional factors retain their separate posteriors. Their joint
            # sequence evidence is a product under the declared independence.
            evidence = math.fsum(context["log_evidence"] for context in posterior["contexts"])
        else:
            evidence = posterior.get("log_evidence")
        rows.append(
            {
                "name": name,
                "prior": weights[name],
                "log_evidence": evidence,
                "model_sha256": outcome["model_sha256"],
                "hypothesis_kind": kinds[name],
            }
        )
    finite_evidence = [row["log_evidence"] for row in rows if row["log_evidence"] is not None]
    if not finite_evidence:
        return {
            "status": "impossible_evidence",
            "models": rows,
            "model_probabilities": None,
            "evidence_backend": "analytic",
            "unknown_faults": unknown,
            "scope_limits": limits,
            "ambiguity": None,
        }
    try:
        scores, weights = _posterior_weights(
            [row["log_evidence"] for row in rows], [row["prior"] for row in rows]
        )
    except NumericPrecisionError as error:
        return {
            "status": "unsupported",
            "error": {"code": "numeric_precision_unsupported", "message": str(error)},
            "models": rows,
            "model_probabilities": None,
            "evidence_backend": "analytic",
            "unknown_faults": unknown,
            "scope_limits": limits,
            "ambiguity": None,
        }
    probabilities = {
        row["name"]: weight for row, weight in zip(rows, weights, strict=True)
    }
    for row in rows:
        row["posterior_probability"] = probabilities[row["name"]]
    ranked = sorted(zip(rows, scores, strict=True), key=lambda row: row[1], reverse=True)
    most_supported = [row["name"] for row, score in ranked if score == ranked[0][1]]
    entropy = -math.fsum(p * math.log(p) for p in probabilities.values() if p > 0)
    maximum_entropy = math.log(len(rows))
    evidence_groups = {}
    for row in rows:
        evidence_groups.setdefault(row["log_evidence"], []).append(row["name"])
    if len(ranked) < 2:
        odds_kind, log_odds = "only_one_candidate", None
    elif not math.isfinite(ranked[1][1]):
        odds_kind, log_odds = "infinite", None
    else:
        odds_kind, log_odds = "log_representation", ranked[0][1] - ranked[1][1]
    ambiguity = {
        "posterior_entropy_nats": entropy,
        "maximum_entropy_nats": maximum_entropy,
        "normalized_entropy": entropy / maximum_entropy if maximum_entropy else 0.0,
        "most_supported_models": most_supported,
        "posterior_tie": len(most_supported) > 1,
        "top_two_models": [row["name"] for row, _ in ranked[:2]],
        "top_two_log_odds": log_odds,
        "top_two_odds_kind": odds_kind,
        "equal_likelihood_groups_for_data": [names for names in evidence_groups.values() if len(names) > 1],
        "likelihood_ties_scope": "only supplied observations, units and regime; no global identifiability claim",
    }
    if unknown_names:
        unknown.update(
            assessment="relative_support_for_explicit_candidates_only",
            posterior_mass=math.fsum(probabilities[name] for name in unknown_names),
        )
    return {
        "status": "completed",
        "evidence_backend": "analytic",
        "models": rows,
        "model_probabilities": probabilities,
        "best_model": max(probabilities, key=probabilities.get),
        "best_model_tie_break": "candidate_input_order" if len(most_supported) > 1 else None,
        "ambiguity": ambiguity,
        "unknown_faults": unknown,
        "scope_limits": limits,
        "interpretation": "relative support conditional on supplied candidates, priors and observation regime",
    }


diagnose = compare_models
