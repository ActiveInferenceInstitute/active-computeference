"""GNN-axis-bound conditional rate calibration with no population pooling.

Every context keeps its own sufficient statistics, actual native result,
predictive distribution and unchanged acceptance thresholds. This adapter does
not claim that correlated events become independent by assigning context IDs.
"""

from __future__ import annotations

from ..inference import infer
from ..inference.contextual import context_seed
from ..inference.precision import NumericPrecisionError
from ..notation.transport import revalidate_compiled
from ..store import canonical, digest
from .contracts import TrialPlan, instant
from .predictive import predictive_drift_tests
from .projection import admit_projection, project_batches

SCHEMA = "active-computeference.contextual-fitted-rate.v1"


def _authority(model, projected, plan):
    model = revalidate_compiled(model)
    admitted = admit_projection(projected)
    labels = admitted["data"]["mapping"].get("contexts", [])
    if (
        model["family"] != "contextual_beta_bernoulli"
        or model["semantic_sha256"] != plan.model_semantic_sha256
        or model["metadata"].get("role") != "empirical"
        or model["metadata"].get("layer_id") != admitted["data"]["mapping"]["profile_id"]
        or labels != model["metadata"].get("interface", {}).get("contexts")
        or len(labels) != len(model["parameters"]["alpha"])
    ):
        raise ValueError("conditional query requires the exact GNN parameter/context axis and native mapping")
    return model, admitted, labels


def quality(trials, names, groups, labels, minimum, maximum_excluded):
    from .calibration import _quality

    reasons, summaries = [], []
    for index, label in enumerate(labels):
        selected = [row for row in trials if row["context_index"] == index]
        errors, rows = _quality(selected, names, groups, minimum, maximum_excluded)
        reasons.extend(label + ": " + error for error in errors)
        summaries.extend({**row, "context_index": index, "context": label} for row in rows)
    return reasons, summaries


def _observations(trials):
    return [
        {"context": row["context_index"], "value": row["observation"]}
        for row in trials
        if row["status"] == "observed"
    ]


def _posterior(parameters, trials, labels, mass):
    from .calibration import _beta_summary

    rows = []
    for index, label in enumerate(labels):
        observed = [
            row["observation"]
            for row in trials
            if row["status"] == "observed" and row["context_index"] == index
        ]
        a = parameters["alpha"][index] + sum(observed)
        b = parameters["beta"][index] + len(observed) - sum(observed)
        summary, reason = _beta_summary(a, b, mass)
        rows.append({"context_index": index, "context": label, "alpha": a, "beta": b, **summary})
    return {
        "family": "independent_conditional_beta",
        "contexts": rows,
        "scope": "one GNN-declared conditional parameter per context; no pooled posterior",
    }


def _gate(result, model, observations, posterior, backend, seed):
    from .calibration import _inference_identity, _native_gate

    identity = {
        "family": "contextual_beta_bernoulli",
        "requested_backend": backend,
        "seed": seed,
        "model_sha256": digest({"family": "contextual_beta_bernoulli", "parameters": model["parameters"]}),
        "input_sha256": digest(observations),
    }
    if not isinstance(result, dict) or any(result.get(key) != value for key, value in identity.items()):
        raise ValueError("conditional native request differs from admitted GNN prior or native observations")
    factors = result.get("context_results", [])
    if len(factors) != len(posterior["contexts"]):
        raise ValueError("conditional native response has missing or extra context factors")
    rows = []
    for index, (factor, expected) in enumerate(zip(factors, posterior["contexts"], strict=True)):
        prior = {name: model["parameters"][name][index] for name in ("alpha", "beta")}
        data = [row["value"] for row in observations if row["context"] == index]
        _inference_identity(factor, prior, data, backend, context_seed(seed, index))
        rows.append(
            {
                "context_index": index,
                "context": expected["context"],
                **_native_gate(factor, expected["alpha"], expected["beta"]),
            }
        )
    complete = result.get("status") == "completed" and result.get("executed") is True
    if complete and (
        result.get("used_backend") != backend
        or result.get("algorithm") != "contextual_beta_bernoulli_factors_v1"
        or result.get("posterior") != {"contexts": [factor["posterior"] for factor in factors]}
    ):
        raise ValueError("conditional parent execution identity/posterior differs from actual native factors")
    return {
        "passed": complete and all(row["passed"] for row in rows),
        "contexts": rows,
        "scope": "every actual requested native factor compared to its own exact GNN conjugate reference",
    }


def _assemble(model, projected, protocol, backend, seed, configuration, result, sources, stable):
    from .calibration import _selection

    model, projected, labels = _authority(model, projected, protocol)
    _, batches, trials, groups = _selection(projected, protocol, protocol.fit_groups)
    reasons, summaries = quality(
        trials,
        protocol.fit_groups,
        groups,
        labels,
        protocol.minimum_observed_per_group,
        protocol.maximum_excluded_fraction,
    )
    observations = _observations(trials)
    if len(observations) > 4096:
        reasons.append("training data exceeds the admitted inference horizon; no truncation performed")
    posterior = _posterior(model["parameters"], trials, labels, protocol.predictive_interval_mass)
    reasons.extend(row["precision_error"] for row in posterior["contexts"] if row.get("precision_error"))
    gate = {"passed": False, "reason": "training admission did not pass"}
    if not reasons:
        gate = _gate(result, model, observations, posterior, backend, seed)
        if not gate["passed"]:
            reasons.append(
                "one or more requested conditional backend factors failed their native moment/diagnostic gate"
            )
    elif result is not None:
        raise ValueError("native conditional inference cannot precede unsuccessful training admission")
    if stable is not True:
        reasons.append("analysis source changed during fitting")
    training_projection = project_batches(batches, projected["data"]["mapping"])
    return {
        "schema_version": SCHEMA,
        "plan": protocol.model_dump(),
        "protocol_sha256": digest(protocol.model_dump()),
        "mapping_sha256": protocol.mapping_sha256,
        "model_semantic_sha256": model["semantic_sha256"],
        "model_provenance": model["provenance"],
        "model": model,
        "prior": model["parameters"],
        "contexts": labels,
        "training_projection": training_projection,
        "training_dataset_sha256": training_projection["dataset_sha256"],
        "training_groups": summaries,
        "training_event_ids": [row["event_id"] for row in trials],
        "training_run_ids": [row["run_id"] for row in batches],
        "training_batch_sha256": [digest(row) for row in batches],
        "training_trials": trials,
        "fitted_at": max(batches, key=lambda row: instant(row["completed_at"]))["completed_at"],
        "posterior": posterior,
        "requested_backend": backend,
        "seed": seed,
        "backend_configuration": configuration,
        "inference_result": result,
        "native_moment_gate": gate,
        "analysis_source_sha256": sources,
        "source_stable": stable,
        "usable": not reasons,
        "reasons": reasons,
    }


def fit_contextual(model, projected, plan, *, backend="analytic", seed=0, configuration=None):
    from .calibration import LIMITATIONS, _inference_references, _selection, analysis_sources

    protocol = TrialPlan.model_validate(plan)
    model, projected, labels = _authority(model, projected, protocol)
    _, _, trials, groups = _selection(projected, protocol, protocol.fit_groups)
    reasons, _ = quality(
        trials,
        protocol.fit_groups,
        groups,
        labels,
        protocol.minimum_observed_per_group,
        protocol.maximum_excluded_fraction,
    )
    observations = _observations(trials)
    support = _posterior(model["parameters"], trials, labels, protocol.predictive_interval_mass)
    reasons.extend(row["precision_error"] for row in support["contexts"] if row.get("precision_error"))
    configuration = {} if configuration is None else configuration
    if not isinstance(configuration, dict) or len(canonical(configuration)) > 16384:
        raise ValueError("inference configuration must be a bounded finite JSON object")
    before = analysis_sources()
    result = (
        None
        if reasons or len(observations) > 4096
        else infer(
            "contextual_beta_bernoulli",
            model["parameters"],
            observations,
            backend=backend,
            seed=seed,
            **configuration,
        )
    )
    body = _assemble(
        model, projected, protocol, backend, seed, configuration, result, before, before == analysis_sources()
    )
    return {
        "kind": "FittedTrialQuery",
        "status": "completed" if body["usable"] else "inconclusive",
        "fit_sha256": digest(body),
        "data": body,
        "calibration_status": "not_assessed",
        "limitations": LIMITATIONS,
        "evidence_references": _inference_references(result),
    }


def admit_contextual(value, plan):
    from .calibration import _inference_references

    if (
        not isinstance(value, dict)
        or value.get("kind") != "FittedTrialQuery"
        or digest(value.get("data")) != value.get("fit_sha256")
    ):
        raise ValueError("conditional fitted query integrity mismatch")
    data = value["data"]
    if value.get("evidence_references") != _inference_references(data.get("inference_result")):
        raise ValueError("conditional fit changed explicit native inference custody references")
    if data.get("schema_version") != SCHEMA or data.get("plan") != plan.model_dump():
        raise ValueError("conditional fit schema or original prespecified protocol changed")
    rebuilt = _assemble(
        data["model"],
        data["training_projection"],
        plan,
        data["requested_backend"],
        data["seed"],
        data["backend_configuration"],
        data["inference_result"],
        data["analysis_source_sha256"],
        data["source_stable"],
    )
    if rebuilt != data or value.get("status") != ("completed" if rebuilt["usable"] else "inconclusive"):
        raise ValueError("conditional fit differs from independently re-admitted GNN/native factors")
    return rebuilt


def evaluate_contextual(fit, projected, plan, *, partition="validation", validation_receipt=None):
    from .calibration import LIMITATIONS, _score, _selection, analysis_sources

    protocol = TrialPlan.model_validate(plan)
    fitted = admit_contextual(fit, protocol)
    if partition not in ("validation", "test"):
        raise ValueError("evaluate only declared validation or held-out test groups")
    _, admitted, labels = _authority(fitted["model"], projected, protocol)
    names = getattr(protocol, partition + "_groups")
    _, batches, trials, groups = _selection(admitted, protocol, names, fit=fitted)
    reasons, summaries = quality(
        trials, names, groups, labels, protocol.minimum_observed_per_group, protocol.maximum_excluded_fraction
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
            previous = validation_receipt["data"]
            if previous.get("partition") != "validation":
                raise ValueError("a test receipt cannot substitute for validation")
            expected = evaluate_contextual(fit, previous["projected"], plan, partition="validation")
            if expected != validation_receipt or expected["status"] != "passed":
                reasons.append("validation did not pass under every frozen conditional fit and protocol")
            else:
                validation_sha = validation_receipt["evaluation_sha256"]
                if {row["event_id"] for row in trials} & set(previous["used_event_ids"]):
                    raise ValueError("held-out test observations reuse validation events")
                if {row["run_id"] for row in batches} & set(previous["used_run_ids"]):
                    raise ValueError("held-out test observations reuse validation collection runs")
    rows, metrics_by_context = [], []
    for index, label in enumerate(labels):
        selected = [row for row in trials if row["context_index"] == index]
        group_summary = [row for row in summaries if row["context_index"] == index]
        if not fitted["usable"] or any(row["observed"] == 0 for row in group_summary):
            continue
        try:
            metrics, scored = _score(
                {"posterior": fitted["posterior"]["contexts"][index]},
                selected,
                group_summary,
                protocol.predictive_interval_mass,
            )
        except NumericPrecisionError as error:
            reasons.append(label + ": numeric_precision_unsupported: " + str(error))
            continue
        rows.extend(scored)
        metrics_by_context.append({"context_index": index, "context": label, "metrics": metrics})
    # Every context must pass the same prespecified thresholds. A favorable
    # context cannot compensate for a failing one through weighted averaging.
    metrics = (
        {
            name: max(row["metrics"][name] for row in metrics_by_context)
            for name in metrics_by_context[0]["metrics"]
        }
        if len(metrics_by_context) == len(labels)
        else {}
    )
    metric_pass = bool(metrics) and all(metrics[name] <= bound for name, bound in protocol.thresholds.items())
    status = "inconclusive" if reasons else "passed" if metric_pass else "failed"
    body = {
        "schema_version": "active-computeference.contextual-trial-evaluation.v1",
        "fit_sha256": fit["fit_sha256"],
        "protocol_sha256": digest(protocol.model_dump()),
        "partition": partition,
        "projected": admitted,
        "dataset_sha256": admitted["dataset_sha256"],
        "used_event_ids": [row["event_id"] for row in trials],
        "used_run_ids": [row["run_id"] for row in batches],
        "groups": rows or summaries,
        "metrics": metrics,
        "context_metrics": metrics_by_context,
        "metric_aggregation": "maximum error across all GNN-declared contexts",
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
        "calibration_status": "heldout_metrics_passed_for_declared_target_contexts"
        if status == "passed" and partition == "test"
        else "validation_passed_only"
        if status == "passed"
        else "not_qualified",
        "uncertainty": {
            "predictive_distribution": "separate exact conditional Beta-binomial count predictions",
            "predictive_interval_mass": protocol.predictive_interval_mass,
            "interval_scope": "per-context intervals; no simultaneous coverage claim",
            "context_independence": "explicit GNN parameter-factorization assumption; within-run workload dependence remains",
        },
        "limitations": LIMITATIONS,
    }


def drift_contextual(fit, projected, plan):
    from .calibration import LIMITATIONS, analysis_sources

    protocol = TrialPlan.model_validate(plan)
    fitted = admit_contextual(fit, protocol)
    _, admitted, labels = _authority(fitted["model"], projected, protocol)
    data = admitted["data"]
    names = [row["group"] for row in data["groups"]]
    if set(names) & set(protocol.fit_groups + protocol.validation_groups + protocol.test_groups):
        raise ValueError("drift assessment requires fresh groups outside all baseline partitions")
    if {row["event_id"] for row in data["trials"]} & set(fitted["training_event_ids"]):
        raise ValueError("drift observations reuse training events")
    if {row["run_id"] for row in data["batches"]} & set(fitted["training_run_ids"]):
        raise ValueError("drift observations reuse training collection runs")
    reasons, ages = [], []
    if data["mapping_sha256"] != protocol.mapping_sha256:
        reasons.append("projection_mapping_changed")
    if not fitted["usable"]:
        reasons.append("baseline_fit_unusable")
    if fitted["analysis_source_sha256"] != analysis_sources():
        reasons.append("analysis_source_changed")
    for batch in data["batches"]:
        for key in (
            "target_id",
            "target_kind",
            "boot_id",
            "workload_id",
            "workload_configuration_sha256",
            "collector_id",
            "collector_source_sha256",
        ):
            if batch[key] != getattr(protocol, key):
                reasons.append(key + "_changed")
        if batch["protocol_sha256"] != digest(protocol.model_dump()):
            reasons.append("collection_protocol_changed")
        age = (instant(batch["completed_at"]) - instant(fitted["fitted_at"])).total_seconds()
        ages.append(age)
        if instant(batch["started_at"]) <= instant(fitted["fitted_at"]):
            reasons.append("observations_not_forward_of_training")
        if age > protocol.drift.maximum_age_seconds:
            reasons.append("fit_age_exceeded")
    errors, summaries = quality(
        data["trials"],
        names,
        {row["group"]: row for row in data["groups"]},
        labels,
        protocol.drift.minimum_observed_per_group,
        protocol.drift.maximum_excluded_fraction,
    )
    tests = []
    if reasons:
        decision, action, usable = "stale", "mark_stale_refit_required", False
    elif errors:
        decision, action, usable = "inconclusive", "review_measurement_before_refit", False
    else:
        tests, precision_errors = predictive_drift_tests(
            summaries,
            [fitted["posterior"]["contexts"][row["context_index"]] for row in summaries],
            protocol.drift.family_wise_alpha,
        )
        if precision_errors:
            reasons.extend(precision_errors)
            decision, action, usable = "inconclusive", "review_measurement_before_refit", False
        else:
            detected = any(row["flagged"] for row in tests)
            decision, action, usable = (
                ("drift_detected", "mark_stale_refit_required", False)
                if detected
                else ("no_drift_detected", "retain_for_declared_scope_only", True)
            )
    body = {
        "schema_version": "active-computeference.contextual-trial-drift.v1",
        "fit_sha256": fit["fit_sha256"],
        "protocol_sha256": digest(protocol.model_dump()),
        "dataset_sha256": admitted["dataset_sha256"],
        "decision": decision,
        "action": action,
        "fit_usable_for_new_data": usable,
        "reasons": sorted(set(reasons)),
        "measurement_quality_reasons": errors,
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
        "data": body,
        "adjudication_sha256": digest(body),
        "limitations": LIMITATIONS
        + [
            "The family-wise rule covers the declared context/group tests in this adjudication; repeated monitoring needs an admitted sequential rule.",
            "A drift signal does not identify a cause or authorize automatic refitting or regression adoption.",
        ],
    }
