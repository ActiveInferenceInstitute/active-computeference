"""Canonical model, inference, planning and calibration operation adapters.

Execution admission remains in operations.execute_local; direct mathematical
helpers retain their original behavior and public compatibility aliases.
"""

from pathlib import Path


def _model(parameters, compiled=None):
    if compiled is not None:
        return compiled
    from .notation import load_model

    return load_model(Path(parameters["model"]))

def _within_model_horizon(model, requested):
    temporal = model.get("time") or {}
    maximum = temporal.get("horizon")
    if maximum is not None and (type(maximum) is not int or maximum < 1 or requested > maximum):
        raise ValueError("execution exceeds the positive horizon declared by the GNN document")

def _infer(parameters, compiled=None):
    from .inference import infer

    model = _model(parameters, compiled)
    _within_model_horizon(model, len(parameters["data"]))
    result = infer(
        model["family"],
        model["parameters"],
        parameters["data"],
        backend=parameters["backend"],
        seed=parameters["seed"],
        **parameters["configuration"],
    )
    result["gnn_provenance"] = model.get("provenance", {})
    result["semantic_sha256"] = model.get("semantic_sha256")
    return result

def _diagnose(parameters, compiled=None):
    from .inference import diagnose

    models = compiled or {name: _model({"model": path}) for name, path in parameters["models"].items()}
    for model in models.values():
        _within_model_horizon(model, len(parameters["data"]))
    unknown = parameters.get("unknown_hypotheses", [])
    if len(set(unknown)) != len(unknown) or set(unknown) - set(models):
        raise ValueError("unknown hypotheses must name unique supplied candidate models")
    models = {
        name: {**model, "hypothesis_kind": "unknown_fault" if name in unknown else "specified"}
        for name, model in models.items()
    }
    return diagnose(models, parameters["data"], priors=parameters.get("priors"))

def _plan(parameters, compiled=None):
    from .inference import plan_discrete

    model = _model(parameters, compiled)
    _within_model_horizon(model, parameters["horizon"])
    p = model["parameters"]
    if model["family"] != "discrete_pomdp":
        raise ValueError("planning requires a discrete_pomdp GNN model with action-indexed transitions")
    if parameters.get("preferences") is not None and parameters["preferences"] != p["preferences"]:
        raise ValueError("preferences are defined by the GNN document; change the model explicitly")
    result = plan_discrete(
        initial=parameters["initial_belief"]
        if parameters.get("initial_belief") is not None
        else p["initial"],
        transition=p["transition"],
        emission=p["emission"],
        preferences=parameters.get("preferences") or p["preferences"],
        horizon=parameters["horizon"],
        allowed_actions=parameters.get("allowed_actions"),
        precision=parameters.get("precision", 1.0),
        max_policies=parameters.get("max_policies", 65536),
    )
    result["gnn_provenance"] = model.get("provenance", {})
    result["semantic_sha256"] = model.get("semantic_sha256")
    return result

def _validate_model(parameters, compiled=None):
    model = _model(parameters, compiled)
    return {"status": "completed", "model": model}

def _calibrate(parameters, compiled=None):
    from .calibration import score

    return score(parameters["protocol"], parameters["observations"])

def _admit(parameters, compiled=None):
    model = _model(parameters, compiled)
    if model["family"] == "semantic_projection":
        return {
            "status": "unsupported",
            "reason": "projection-only source has no numerical execution contract",
        }
    return {
        "status": "completed",
        "family": model["family"],
        "semantic_sha256": model["semantic_sha256"],
        "scope": "implemented model family; no qualification implied",
        "backends": ["planner"]
        if model["family"] == "discrete_pomdp"
        else ["analytic", "rxinfer", "numpyro"],
    }

def _control(parameters, compiled=None):
    from .control import simulate_control

    models = compiled or {
        "agent": _model(parameters),
        "process": _model({"model": parameters["process_model"]}),
    }
    for model in models.values():
        _within_model_horizon(model, parameters["steps"])
        _within_model_horizon(model, parameters["horizon"])
    return simulate_control(
        models["agent"],
        models["process"],
        steps=parameters["steps"],
        horizon=parameters["horizon"],
        backend=parameters["backend"],
        seed=parameters["seed"],
        allowed_actions=parameters.get("allowed_actions"),
    )

def _compare(parameters, compiled=None):
    from .inference.comparison import compare_backends

    model = _model(parameters, compiled)
    _within_model_horizon(model, len(parameters["data"]))
    result = compare_backends(
        model["family"],
        model["parameters"],
        parameters["data"],
        backends=parameters["backends"],
        seed=parameters["seed"],
        config=parameters["configuration"],
    )
    result["gnn_provenance"] = model.get("provenance", {})
    result["semantic_sha256"] = model.get("semantic_sha256")
    return result

def _trial_project(parameters, compiled=None):
    from .trial_evidence import project_batches

    return project_batches(parameters["batches"], parameters["mapping"])

def _trial_fit(parameters, compiled=None):
    from .trial_evidence import fit_query

    return fit_query(
        _model(parameters, compiled),
        parameters["projected"],
        parameters["plan"],
        backend=parameters["backend"],
        seed=parameters["seed"],
        configuration=parameters["configuration"],
    )

def _trial_evaluate(parameters, compiled=None):
    from .trial_evidence import evaluate_fit

    return evaluate_fit(
        parameters["fit"],
        parameters["projected"],
        parameters["plan"],
        partition=parameters["partition"],
        validation_receipt=parameters["validation_receipt"],
    )

def _trial_drift(parameters, compiled=None):
    from .trial_evidence import adjudicate_drift

    return adjudicate_drift(parameters["fit"], parameters["projected"], parameters["plan"])
