"""Canonical retained-record, qualification and export operation adapters."""

from .store import Store


def _qualify(parameters, compiled=None):
    from .stack import qualify

    return qualify(parameters["results"])

def _validate_record(parameters, compiled=None):
    from .contracts import RECORD_TYPES

    cls = RECORD_TYPES.get(parameters["record_type"])
    if cls is None and parameters["record_type"] in ("LayerCampaignProtocol", "NativeCampaignCase"):
        from .campaigns.contracts import CampaignProtocol, CaseResult

        cls = {"LayerCampaignProtocol": CampaignProtocol, "NativeCampaignCase": CaseResult}[
            parameters["record_type"]
        ]
    if cls is None and parameters["record_type"] in ("QualificationPlan", "ProfileAdmission"):
        from .assurance import ProfileAdmission, QualificationPlan

        cls = {"QualificationPlan": QualificationPlan, "ProfileAdmission": ProfileAdmission}[
            parameters["record_type"]
        ]
    if cls is None:
        raise ValueError("unknown record type")
    return {
        "status": "completed",
        "record": cls.model_validate_json(__import__("json").dumps(parameters["record"])).model_dump(
            mode="json"
        ),
    }

def _review_discrepancy(parameters, compiled=None):
    from .calibration import review

    if compiled is None:
        raise ValueError("review requires a retained discrepancy record")
    record = review(
        compiled["record"],
        adoption=parameters["adoption"],
        reviewer=parameters["reviewer"],
        rationale=parameters["rationale"],
    )
    return {"status": "completed", "record": record, "parent_record": parameters["record_id"]}

def _qualify_evidence(parameters, compiled=None):
    from .assurance import assess

    if not isinstance(compiled, Store):
        raise ValueError("qualification requires the retained evidence store")
    return assess(compiled, parameters["plan_record_id"], parameters["evidence_record_ids"])

def _export_bundle(parameters, compiled=None):
    from .reproducibility import export_bundle

    if not isinstance(compiled, Store):
        raise ValueError("export requires the retained evidence store")
    return export_bundle(
        compiled,
        parameters["destination"],
        parameters["run_ids"],
        include_source=parameters["include_source"],
        record_ids=parameters.get("record_ids"),
    )

def _verify_bundle(parameters, compiled=None):
    from .reproducibility import verify_bundle

    return verify_bundle(parameters["path"])

def _verify_provenance(parameters, compiled=None):
    from .provenance import verify_sources

    return verify_sources()

def _inspect_run(parameters, compiled=None):
    return {"status": "completed", "run": compiled.run(parameters["run_id"])}

def _inspect_record(parameters, compiled=None):
    return {"status": "completed", "record": compiled.record(parameters["record_id"])}

def _records(parameters, compiled=None):
    return {"status": "completed", "records": compiled.records(parameters["kind"], parameters["limit"])}

def _assess_native_pairs(parameters, compiled=None):
    from .campaigns.assessment import assess_cases

    return assess_cases(parameters["protocol"], parameters["cases"])

def _retain_source_coverage(parameters, compiled=None):
    from .campaigns.coverage_record import retain_coverage

    return retain_coverage(parameters["receipts"], store=compiled)
