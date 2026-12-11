"""Evidence-bound conjugate fitting, held-out scoring and explicit drift actions."""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path

from scipy.stats import beta as beta_distribution

from ..evidence_references import MAX_REFERENCES, ReferenceSet
from ..inference import infer
from ..inference.models import prepare
from ..inference.precision import NumericPrecisionError, beta_moments, comparison_contract, numeric_floor
from ..notation.transport import revalidate_compiled
from ..store import canonical, digest
from .contracts import TrialPlan, instant
from .predictive import beta_binomial, beta_log_probabilities, predictive_drift_tests
from .projection import admit_projection, project_batches

LIMITATIONS = [
    "A raw artifact digest and distinct role names do not authenticate native measurements or establish oracle independence.",
    "Disjoint groups and exact identities prevent direct observation reuse; conditional exchangeability and residual independence remain declared assumptions.",
    "This is a declared target/workload rate model, not whole-layer conformance, physical calibration, causal diagnosis or whole-stack qualification.",
    "Posterior/count-predictive parameters use the exact conjugate model identity; native inference results and their moment gates are retained separately without fallback.",
]


def analysis_sources() -> dict:
    directory = Path(__file__).resolve().parent
    sources = {"trial_evidence/" + file.name: file for file in directory.glob("*.py")}
    sources.update({"inference/" + file.name: file for file in (directory.parent / "inference").glob("*.py")})
    sources.update({"notation/" + file.name: file for file in (directory.parent / "notation").glob("*.py")})
    sources.update(
        {
            name: directory.parent / name
            for name in ("stack/events.py", "store.py", "json_codec.py", "files.py", "evidence_references.py")
        }
    )
    project = Path(os.environ.get("AC_RXINFER_PROJECT", directory.parents[2] / "backends/rxinfer"))
    if not project.is_dir():
        project = directory.parent / "resources/backends/rxinfer"
    sources.update(
        {"rxinfer/" + file.name: file for file in project.glob("*") if file.suffix in (".jl", ".toml")}
    )
    return {
        name: hashlib.sha256(file.read_bytes()).hexdigest()
        for name, file in sorted(sources.items())
        if file.is_file()
    }


def _selection(projected, plan, names, *, fit=None):
    admitted = admit_projection(projected)
    data = admitted["data"]
    if data["mapping_sha256"] != plan.mapping_sha256:
        raise ValueError("projection mapping differs from the prespecified protocol")
    groups = {group["group"]: group for group in data["groups"]}
    if set(names) - set(groups):
        raise ValueError("required independent groups are absent")
    selected_batches = [batch for batch in data["batches"] if batch["group"] in names]
    identities = (
        "target_id",
        "target_kind",
        "boot_id",
        "workload_id",
        "workload_configuration_sha256",
        "collector_id",
        "collector_source_sha256",
    )
    for batch in selected_batches:
        if batch["protocol_sha256"] != digest(plan.model_dump()):
            raise ValueError("native collection was not bound to this exact prespecified protocol")
        if any(batch[key] != getattr(plan, key) for key in identities):
            raise ValueError("native target/workload/collector identity differs from the protocol")
        if instant(batch["started_at"]) < instant(plan.admitted_at):
            raise ValueError("observations predate protocol admission; historical probes cannot be relabeled")
    selected = [trial for trial in data["trials"] if trial["group"] in names]
    if fit is not None:
        if set(trial["event_id"] for trial in selected) & set(fit["training_event_ids"]):
            raise ValueError("held-out observations reuse training events")
        if {batch["run_id"] for batch in selected_batches} & set(fit["training_run_ids"]):
            raise ValueError("held-out observations reuse training collection runs")
    return admitted, selected_batches, selected, groups


def _quality(trials, names, groups, minimum, maximum_excluded):
    reasons, summaries = [], []
    for name in names:
        selected = [trial for trial in trials if trial["group"] == name]
        observed = [trial["observation"] for trial in selected if trial["status"] == "observed"]
        excluded = len(selected) - len(observed)
        fraction = excluded / len(selected) if selected else 1.0
        if not groups[name]["trace_complete"]:
            reasons.append(name + ": native trace incomplete or expected selected count differs")
        if len(observed) < minimum:
            reasons.append(name + ": insufficient observed trials")
        if fraction > maximum_excluded:
            reasons.append(name + ": excluded fraction exceeds its prespecified bound")
        summaries.append(
            {
                "group": name,
                "observed": len(observed),
                "ones": sum(observed),
                "zeros": len(observed) - sum(observed),
                "excluded": excluded,
                "selected": len(selected),
                "excluded_fraction": fraction,
            }
        )
    return reasons, summaries


def _beta_summary(alpha, beta, mass):
    """Representable conjugate moments/intervals, or explicit missing support."""
    summary = {"family": "beta", "mean": None, "variance": None, "credible_interval": None}
    try:
        mean, variance = beta_moments(alpha, beta)
        summary.update(mean=mean, variance=variance)
        tail = (1 - mass) / 2
        interval = [
            float(beta_distribution.ppf(tail, alpha, beta)),
            float(beta_distribution.ppf(1 - tail, alpha, beta)),
        ]
        if (
            not all(math.isfinite(value) and 0 < value < 1 for value in interval)
            or interval[0] >= interval[1]
        ):
            raise NumericPrecisionError(
                "Beta credible interval cannot retain finite distinct interior endpoints in float64"
            )
        summary["credible_interval"] = interval
        return summary, None
    except (NumericPrecisionError, OverflowError) as error:
        reason = "numeric_precision_unsupported: " + str(error)
        summary["precision_error"] = reason
        return summary, reason


def _native_gate(result, alpha, beta):
    if result.get("status") != "completed" or result.get("executed") is not True:
        return {"passed": False, "reason": "requested inference did not execute successfully"}
    try:
        mean, variance = beta_moments(alpha, beta)
    except NumericPrecisionError as error:
        return {"passed": False, "reason": "numeric_precision_unsupported: " + str(error)}
    expected = {"mean": mean, "variance": variance}
    sampling = result.get("algorithm") == "numpyro_nuts_v1"
    diagnostics = result["diagnostics"]
    gate = diagnostics.get("diagnostic_gate_passed") is True if sampling else diagnostics.get("exact") is True
    metrics = {}
    for moment, value in expected.items():
        actual = result["posterior"].get(moment)
        mcse = (
            diagnostics.get("sampling_diagnostics", {}).get("theta", {}).get("mcse_" + moment)
            if sampling
            else None
        )
        valid_mcse = type(mcse) in (int, float) and math.isfinite(mcse) and mcse >= 0
        allowance = numeric_floor(value)
        tolerance = 5 * mcse + allowance if sampling and valid_mcse else (None if sampling else allowance)
        allowance_error = None
        if tolerance is not None and not math.isfinite(tolerance):
            tolerance = None
            allowance_error = "combined Monte Carlo allowance exceeds float64 range"
        valid = type(actual) in (int, float) and math.isfinite(actual) and tolerance is not None
        valid = valid and (actual > 0 if moment == "variance" else 0 < actual < 1)
        metrics[moment] = {
            "reference": value,
            "native": actual,
            "mcse": mcse,
            "tolerance": tolerance,
            "passed": bool(valid and abs(actual - value) <= tolerance),
        }
        if allowance_error:
            metrics[moment]["allowance_error"] = allowance_error
    return {
        "passed": gate and all(metric["passed"] for metric in metrics.values()),
        "diagnostic_gate_passed": gate,
        "comparison_contract": comparison_contract(),
        "metrics": metrics,
        "scope": "native moments agree with the exact conjugate identity for these retained training trials only",
    }


def _inference_references(result):
    """Propagate only explicit, bounded native custody links, including failures."""
    declared = ReferenceSet.model_validate((result or {}).get("evidence_references", {})).model_dump()
    if len(declared["artifacts"]) + len(declared["files"]) > MAX_REFERENCES:
        raise ValueError("artifact reference limit exceeded")
    return declared


def _inference_identity(result, prior, observations, backend, seed):
    expected = {
        "family": "beta_bernoulli",
        "model_sha256": digest({"family": "beta_bernoulli", "parameters": prior}),
        "input_sha256": digest(observations),
        "requested_backend": backend,
        "seed": seed,
    }
    if not isinstance(result, dict) or any(result.get(key) != value for key, value in expected.items()):
        raise ValueError(
            "native inference request identity differs from the admitted GNN prior and retained observations"
        )
    if result.get("status") == "completed":
        algorithms = {
            "analytic": "beta_bernoulli_conjugate_exact_v1",
            "rxinfer": "rxinfer_tree_message_passing_v1",
            "numpyro": "numpyro_nuts_v1",
        }
        if result.get("used_backend") != backend or result.get("algorithm") != algorithms.get(backend):
            raise ValueError("native algorithm/backend identity differs from the admitted fit request")


def _refuse_s06_v2_plan(protocol: TrialPlan) -> None:
    """Never apply v1 metric thresholds to an ``s06_hierarchical_v2`` cohort.

    v2 groups are assessed only by ``campaigns.s06_v2_assessment`` through the preregistered
    ``s06_protocol`` decision rule, thresholds and persistent ledger.
    """
    from ..native.network_trials.contracts import S06_V2_TOPOLOGY_SEEDS

    names = (*protocol.fit_groups, *protocol.validation_groups, *protocol.test_groups)
    if any(name in S06_V2_TOPOLOGY_SEEDS for name in names):
        raise ValueError(
            "s06_hierarchical_v2 groups are scored only by the preregistered v2 decision rule "
            "(campaigns.s06_v2_assessment); v1 metric thresholds never apply"
        )


def fit_query(
    model: dict, projected: dict, plan: dict, *, backend="analytic", seed=0, configuration=None
) -> dict:
    """Fit only declared training groups; preserve the original GNN and native data."""
    protocol = TrialPlan.model_validate(plan)
    _refuse_s06_v2_plan(protocol)
    model = revalidate_compiled(model)
    if model.get("family") == "contextual_beta_bernoulli":
        from .contextual import fit_contextual

        return fit_contextual(model, projected, plan, backend=backend, seed=seed, configuration=configuration)
    if (
        model.get("family") != "beta_bernoulli"
        or model.get("semantic_sha256") != protocol.model_semantic_sha256
    ):
        raise ValueError("fit requires the exact admitted Beta–Bernoulli GNN query")
    if model.get("metadata", {}).get("role") != "empirical":
        raise ValueError(
            "rate fitting requires an explicitly empirical GNN query; normative models stay separate"
        )
    prior = prepare("beta_bernoulli", model["parameters"], [])["parameters"]
    configuration = {} if configuration is None else configuration
    if not isinstance(configuration, dict) or len(canonical(configuration)) > 16384:
        raise ValueError("inference configuration must be a bounded finite JSON object")
    admitted, batches, trials, groups = _selection(projected, protocol, protocol.fit_groups)
    if model.get("metadata", {}).get("layer_id") != admitted["data"]["mapping"]["profile_id"]:
        raise ValueError("GNN layer query and native projection refer to different profiles")
    reasons, group_summary = _quality(
        trials,
        protocol.fit_groups,
        groups,
        protocol.minimum_observed_per_group,
        protocol.maximum_excluded_fraction,
    )
    observations = [trial["observation"] for trial in trials if trial["status"] == "observed"]
    if len(observations) > 4096:
        reasons.append("training data exceeds the admitted inference horizon; no truncation performed")
    before = analysis_sources()
    inference = None
    gate = {"passed": False, "reason": "training admission did not pass"}
    alpha, beta = prior["alpha"] + sum(observations), prior["beta"] + len(observations) - sum(observations)
    posterior_summary, precision_reason = _beta_summary(alpha, beta, protocol.predictive_interval_mass)
    if precision_reason:
        reasons.append(precision_reason)
    if not reasons:
        inference = infer("beta_bernoulli", prior, observations, backend=backend, seed=seed, **configuration)
        _inference_identity(inference, prior, observations, backend, seed)
        gate = _native_gate(inference, alpha, beta)
        if not gate["passed"]:
            reasons.append("requested backend or its native moment/diagnostic gate did not pass")
    stable = before == analysis_sources()
    if not stable:
        reasons.append("analysis source changed during fitting")
    training_projection = project_batches(batches, admitted["data"]["mapping"])
    body = {
        "schema_version": "active-computeference.fitted-rate.v1",
        "plan": protocol.model_dump(),
        "protocol_sha256": digest(protocol.model_dump()),
        "mapping_sha256": protocol.mapping_sha256,
        "model_semantic_sha256": model["semantic_sha256"],
        "model_provenance": model.get("provenance", {}),
        "model": model,
        "prior": prior,
        "training_dataset_sha256": training_projection["dataset_sha256"],
        "training_projection": training_projection,
        "training_groups": group_summary,
        "training_event_ids": [trial["event_id"] for trial in trials],
        "training_run_ids": [batch["run_id"] for batch in batches],
        "training_batch_sha256": [digest(batch) for batch in batches],
        "training_trials": trials,
        "fitted_at": max(batches, key=lambda batch: instant(batch["completed_at"]))["completed_at"],
        "posterior": {
            **posterior_summary,
            "alpha": alpha,
            "beta": beta,
            "parameterization_source": "exact conjugate identity from the admitted GNN prior and retained native sufficient statistics",
        },
        "requested_backend": backend,
        "seed": seed,
        "backend_configuration": configuration,
        "inference_result": inference,
        "native_moment_gate": gate,
        "analysis_source_sha256": before,
        "source_stable": stable,
        "usable": not reasons,
        "reasons": reasons,
    }
    return {
        "kind": "FittedTrialQuery",
        "status": "completed" if not reasons else "inconclusive",
        "fit_sha256": digest(body),
        "data": body,
        "evidence_references": _inference_references(inference),
        "calibration_status": "not_assessed",
        "limitations": LIMITATIONS,
    }


def _fit(value, plan):
    if (
        isinstance(value, dict)
        and value.get("data", {}).get("schema_version") == "active-computeference.contextual-fitted-rate.v1"
    ):
        from .contextual import admit_contextual

        return admit_contextual(value, plan)
    if (
        not isinstance(value, dict)
        or value.get("kind") != "FittedTrialQuery"
        or digest(value.get("data")) != value.get("fit_sha256")
    ):
        raise ValueError("fitted query integrity mismatch")
    data = value["data"]
    if value.get("evidence_references", ReferenceSet().model_dump()) != _inference_references(
        data.get("inference_result")
    ):
        raise ValueError("fitted native custody links differ from the retained inference result")
    if data["protocol_sha256"] != digest(plan.model_dump()) or data["plan"] != plan.model_dump():
        raise ValueError("plan, thresholds or grouping changed after fitting")
    if (
        data["schema_version"] != "active-computeference.fitted-rate.v1"
        or data["mapping_sha256"] != plan.mapping_sha256
    ):
        raise ValueError("fitted query schema or mapping differs from its frozen protocol")
    model = revalidate_compiled(data["model"])
    if (
        model["family"] != "beta_bernoulli"
        or model["semantic_sha256"] != plan.model_semantic_sha256
        or model.get("metadata", {}).get("role") != "empirical"
    ):
        raise ValueError("retained raw GNN model differs from the frozen empirical fit protocol")
    _, batches, trials, groups = _selection(data["training_projection"], plan, plan.fit_groups)
    reasons, summaries = _quality(
        trials,
        plan.fit_groups,
        groups,
        plan.minimum_observed_per_group,
        plan.maximum_excluded_fraction,
    )
    retained = {
        "training_trials": trials,
        "training_groups": summaries,
        "training_event_ids": [trial["event_id"] for trial in trials],
        "training_run_ids": [batch["run_id"] for batch in batches],
        "training_batch_sha256": [digest(batch) for batch in batches],
        "training_dataset_sha256": data["training_projection"]["dataset_sha256"],
        "fitted_at": max(batches, key=lambda batch: instant(batch["completed_at"]))["completed_at"],
    }
    if any(data.get(key) != item for key, item in retained.items()):
        raise ValueError("fitted training summary differs from its retained native observations")
    prior = prepare("beta_bernoulli", data["prior"], [])["parameters"]
    if prior != model["parameters"] or data["model_semantic_sha256"] != model["semantic_sha256"]:
        raise ValueError("retained prior differs from the reparsed source-bound GNN query")
    if (
        model.get("metadata", {}).get("layer_id")
        != data["training_projection"]["data"]["mapping"]["profile_id"]
    ):
        raise ValueError("retained GNN query and native projection refer to different profiles")
    if data["model_provenance"] != model["provenance"]:
        raise ValueError("fitted model provenance differs from raw GNN revalidation")
    observations = [
        trial["observation"] for trial in data["training_trials"] if trial["status"] == "observed"
    ]
    if any(type(item) is not int or item not in (0, 1) for item in observations):
        raise ValueError("fit contains inadmissible training observations")
    expected = (
        prior["alpha"] + sum(observations),
        prior["beta"] + len(observations) - sum(observations),
    )
    if (data["posterior"]["alpha"], data["posterior"]["beta"]) != expected:
        raise ValueError("posterior parameters differ from retained sufficient statistics")
    a, b = expected
    posterior_summary, precision_reason = _beta_summary(a, b, plan.predictive_interval_mass)
    if any(data["posterior"].get(key) != item for key, item in posterior_summary.items()):
        raise ValueError("posterior summary differs from the exact retained conjugate identity")
    if len(observations) > 4096:
        reasons.append("training data exceeds the admitted inference horizon; no truncation performed")
    if precision_reason:
        reasons.append(precision_reason)
    if not reasons:
        _inference_identity(
            data["inference_result"], prior, observations, data["requested_backend"], data["seed"]
        )
        gate = _native_gate(data["inference_result"], a, b)
        if gate != data["native_moment_gate"]:
            raise ValueError("native moment/diagnostic gate differs from its retained inference result")
        if not gate["passed"]:
            reasons.append("requested backend or its native moment/diagnostic gate did not pass")
    if not data["source_stable"]:
        reasons.append("analysis source changed during fitting")
    if reasons != data["reasons"] or data["usable"] is not (not reasons):
        raise ValueError("fitted usability differs from its retained admission and inference gates")
    if value.get("status") != ("completed" if not reasons else "inconclusive"):
        raise ValueError("fit status differs from its retained admission and inference gates")
    return data


def _score(fitted, trials, group_summary, interval_mass):
    a, b = fitted["posterior"]["alpha"], fitted["posterior"]["beta"]
    probability = beta_moments(a, b)[0]
    log_one, log_zero = beta_log_probabilities(a, b)
    observed = [trial["observation"] for trial in trials if trial["status"] == "observed"]
    rows = []
    for group in group_summary:
        n, ones = group["observed"], group["ones"]
        prediction = beta_binomial(n, a, b)
        lower, upper = prediction.interval(interval_mass)
        rows.append(
            {
                **group,
                "predicted_rate": probability,
                "observed_rate": ones / n,
                "absolute_rate_error": abs(ones / n - probability),
                "predictive_count_interval": [lower, upper],
                "count_within_predictive_interval": lower <= ones <= upper,
                "predictive_count_log_probability": prediction.log_probability(ones),
            }
        )
    errors = [row["absolute_rate_error"] for row in rows]
    metrics = {
        "group_rate_mae": math.fsum(errors) / len(errors),
        "group_rate_max_error": max(errors),
        "brier_score": math.fsum((probability - y) ** 2 for y in observed) / len(observed),
        "log_loss": -math.fsum(log_one if y else log_zero for y in observed)
        / len(observed),
        "predictive_interval_miscoverage": sum(not row["count_within_predictive_interval"] for row in rows)
        / len(rows),
        "excluded_fraction": (len(trials) - len(observed)) / len(trials),
    }
    return metrics, rows


def evaluate_fit(
    fit: dict, projected: dict, plan: dict, *, partition="validation", validation_receipt=None
) -> dict:
    """Score frozen fits; a held-out pass requires its matching validation receipt."""
    protocol = TrialPlan.model_validate(plan)
    _refuse_s06_v2_plan(protocol)
    if (
        isinstance(fit, dict)
        and fit.get("data", {}).get("schema_version") == "active-computeference.contextual-fitted-rate.v1"
    ):
        from .contextual import evaluate_contextual

        return evaluate_contextual(
            fit, projected, plan, partition=partition, validation_receipt=validation_receipt
        )
    fitted = _fit(fit, protocol)
    if partition not in ("validation", "test"):
        raise ValueError("evaluate only declared validation or held-out test groups")
    names = getattr(protocol, partition + "_groups")
    admitted, batches, trials, groups = _selection(projected, protocol, names, fit=fitted)
    reasons, summaries = _quality(
        trials, names, groups, protocol.minimum_observed_per_group, protocol.maximum_excluded_fraction
    )
    if not fitted["usable"]:
        reasons.append("fit was not admitted as usable")
    if fitted["analysis_source_sha256"] != analysis_sources():
        reasons.append("analysis/inference implementation changed after fitting")
    validation_sha = None
    if partition == "test":
        if validation_receipt is None:
            reasons.append("held-out acceptance requires a retained matching validation receipt")
        elif validation_receipt.get("kind") != "TrialEvaluation" or digest(
            validation_receipt.get("data")
        ) != validation_receipt.get("evaluation_sha256"):
            raise ValueError("validation receipt integrity mismatch")
        else:
            validation_data = validation_receipt["data"]
            if validation_data.get("partition") != "validation":
                raise ValueError("a test receipt cannot substitute for validation")
            recomputed = evaluate_fit(fit, validation_data["projected"], plan, partition="validation")
            if (
                recomputed["evaluation_sha256"] != validation_receipt["evaluation_sha256"]
                or recomputed["status"] != "passed"
            ):
                reasons.append("validation did not pass under the frozen fit and protocol")
            else:
                validation_sha = validation_receipt["evaluation_sha256"]
                if {trial["event_id"] for trial in trials} & set(validation_data["used_event_ids"]):
                    raise ValueError("held-out test observations reuse validation events")
                if {batch["run_id"] for batch in batches} & set(validation_data["used_run_ids"]):
                    raise ValueError("held-out test observations reuse validation collection runs")
    metrics, rows = {}, []
    if fitted["usable"] and all(group["observed"] > 0 for group in summaries):
        try:
            metrics, rows = _score(fitted, trials, summaries, protocol.predictive_interval_mass)
        except NumericPrecisionError as error:
            reasons.append("numeric_precision_unsupported: " + str(error))
    metric_pass = bool(metrics) and all(
        metrics[name] <= threshold for name, threshold in protocol.thresholds.items()
    )
    status = "inconclusive" if reasons else ("passed" if metric_pass else "failed")
    body = {
        "schema_version": "active-computeference.trial-evaluation.v1",
        "fit_sha256": fit["fit_sha256"],
        "protocol_sha256": digest(protocol.model_dump()),
        "partition": partition,
        "projected": admitted,
        "dataset_sha256": admitted["dataset_sha256"],
        "used_event_ids": [trial["event_id"] for trial in trials],
        "used_run_ids": [batch["run_id"] for batch in batches],
        "groups": rows or summaries,
        "metrics": metrics,
        "thresholds": protocol.thresholds,
        "acceptance_metrics_passed": metric_pass,
        "validation_receipt_sha256": validation_sha,
        "reasons": reasons,
    }
    return {
        "kind": "TrialEvaluation",
        "status": status,
        "evaluation_sha256": digest(body),
        "data": body,
        "calibration_status": "heldout_metrics_passed_for_declared_target_workload"
        if status == "passed" and partition == "test"
        else ("validation_passed_only" if status == "passed" else "not_qualified"),
        "uncertainty": {
            "predictive_distribution": "exact Beta-binomial count prediction conditional on the declared conjugate rate model",
            "predictive_interval_mass": protocol.predictive_interval_mass,
            "group_independence": "assumption requiring independent scientific review; group names do not prove it",
        },
        "limitations": LIMITATIONS,
    }


def adjudicate_drift(fit: dict, projected: dict, plan: dict) -> dict:
    """Prespecified stale/drift/abstention actions; never mutate a fit or actuate."""
    protocol = TrialPlan.model_validate(plan)
    if (
        isinstance(fit, dict)
        and fit.get("data", {}).get("schema_version") == "active-computeference.contextual-fitted-rate.v1"
    ):
        from .contextual import drift_contextual

        return drift_contextual(fit, projected, plan)
    fitted = _fit(fit, protocol)
    admitted = admit_projection(projected)
    data = admitted["data"]
    reasons = []
    if data["mapping_sha256"] != protocol.mapping_sha256:
        reasons.append("projection_mapping_changed")
    if fitted["analysis_source_sha256"] != analysis_sources():
        reasons.append("analysis_source_changed")
    if not fitted["usable"]:
        reasons.append("baseline_fit_unusable")
    baseline_groups = set(protocol.fit_groups + protocol.validation_groups + protocol.test_groups)
    if {group["group"] for group in data["groups"]} & baseline_groups:
        raise ValueError("drift assessment requires fresh groups outside all baseline partitions")
    if {trial["event_id"] for trial in data["trials"]} & set(fitted["training_event_ids"]):
        raise ValueError("drift observations reuse training events")
    if {batch["run_id"] for batch in data["batches"]} & set(fitted["training_run_ids"]):
        raise ValueError("drift observations reuse training collection runs")
    identity_fields = (
        "target_id",
        "target_kind",
        "boot_id",
        "workload_id",
        "workload_configuration_sha256",
        "collector_id",
        "collector_source_sha256",
    )
    ages = []
    for batch in data["batches"]:
        reasons.extend(key + "_changed" for key in identity_fields if batch[key] != getattr(protocol, key))
        if batch["protocol_sha256"] != digest(protocol.model_dump()):
            reasons.append("collection_protocol_changed")
        age = (instant(batch["completed_at"]) - instant(fitted["fitted_at"])).total_seconds()
        ages.append(age)
        if instant(batch["started_at"]) <= instant(fitted["fitted_at"]):
            reasons.append("observations_not_forward_of_training")
        if age > protocol.drift.maximum_age_seconds:
            reasons.append("fit_age_exceeded")
    names = [group["group"] for group in data["groups"]]
    group_map = {group["group"]: group for group in data["groups"]}
    quality, summaries = _quality(
        data["trials"],
        names,
        group_map,
        protocol.drift.minimum_observed_per_group,
        protocol.drift.maximum_excluded_fraction,
    )
    tests = []
    if reasons:
        decision, action, usable = "stale", "mark_stale_refit_required", False
    elif quality:
        decision, action, usable = "inconclusive", "review_measurement_before_refit", False
    else:
        a, b = fitted["posterior"]["alpha"], fitted["posterior"]["beta"]
        tests, precision_errors = predictive_drift_tests(
            summaries, [{"alpha": a, "beta": b}] * len(summaries), protocol.drift.family_wise_alpha
        )
        if precision_errors:
            reasons.extend(precision_errors)
            decision, action, usable = "inconclusive", "review_measurement_before_refit", False
        else:
            detected = any(test["flagged"] for test in tests)
            decision, action, usable = (
                ("drift_detected", "mark_stale_refit_required", False)
                if detected
                else ("no_drift_detected", "retain_for_declared_scope_only", True)
            )
    body = {
        "schema_version": "active-computeference.trial-drift.v1",
        "fit_sha256": fit["fit_sha256"],
        "protocol_sha256": digest(protocol.model_dump()),
        "dataset_sha256": admitted["dataset_sha256"],
        "decision": decision,
        "action": action,
        "fit_usable_for_new_data": usable,
        "reasons": sorted(set(reasons)),
        "measurement_quality_reasons": quality,
        "groups": tests or summaries,
        "fit_age_seconds": ages,
        "drift_rule": protocol.drift.model_dump(),
        "existing_fit_mutated": False,
        "automatic_regression_adoption": False,
        "physical_or_os_actuation": False,
        "measurement_review": "required" if not usable else "not_triggered",
        "adapter_review": "required" if not usable else "not_triggered",
    }
    return {
        "kind": "TrialDriftAdjudication",
        "status": "completed" if decision != "inconclusive" else "inconclusive",
        "adjudication_sha256": digest(body),
        "data": body,
        "limitations": LIMITATIONS
        + [
            "The predictive tail rule controls only the prespecified family in this adjudication; repeated monitoring needs an admitted sequential rule.",
            "A drift signal does not identify a cause, exclude unknown faults or authorize automatic refitting/regression adoption.",
        ],
    }
