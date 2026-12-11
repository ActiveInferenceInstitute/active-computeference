"""Shared adapters for source catalogs, declared compositions and report export."""

from .generative.catalog import build_model_catalog, validate_catalog


def _model_catalog(parameters, compiled=None):
    return {"status": "completed", "catalog": build_model_catalog()}


def _validate_model_catalog(parameters, compiled=None):
    return validate_catalog(parameters["catalog"])


def _compose_models(parameters, compiled=None):
    from .generative.composition import compose_models

    composition = compose_models(parameters["specification"])
    return {"status": composition["status"], "composition": composition}


def _model_explorer(parameters, compiled=None):
    from .visualization.generative import render_model_explorer

    return render_model_explorer(
        build_model_catalog(), parameters["destination"], parameters.get("composition")
    )
