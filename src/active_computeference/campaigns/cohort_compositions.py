"""Independent retained native-composition predicates and corruption controls."""

from __future__ import annotations

from ..assurance import CAMPAIGNS, NEGATIVE_CONTROLS
from ..custody_refs import raw_cas_ref
from ..stack.capabilities import required_capabilities
from ..store import digest
from ..trial_evidence.contracts import instant
from .cohort_native import artifact, predicate_passed


def _raw_by_role(store, result, role, retained):
    matches = [r for r in result.get("evidence_references", {}).get("artifacts", []) if r["role"] == role]
    if len(matches) != 1:
        raise ValueError("exact raw composition closure role absent or ambiguous: " + role)
    return artifact(store, matches[0]["sha256"], retained)


def recompute(campaign, result, store, retained):
    """Dispatch fixed project-owned pure assessors, never executable input text."""
    if campaign == "storage":
        from ..native.os_runtime.conformance import assess_native
        from ..native.os_runtime.storage_campaign import assess_retained, negative_controls

        raw = artifact(store, result["layer_collection_artifact"], retained)
        assessment = assess_retained(raw, result["events"], result["protocol"])
        layer = assess_native("H12", raw)
        okay = assessment["outcome"] == layer["outcome"] == "passed"
        capabilities = {name: okay for name in required_capabilities(campaign)}
        controls = negative_controls(raw, result["events"], result["protocol"])
        if result.get("assessment") != assessment or result.get("negative_controls") != controls:
            raise ValueError("storage native composition/control assessment differs from recomputation")
        return capabilities, {"controls": controls}, result
    if campaign == "retry":
        from ..native.retry_campaign.oracles import assess
        from ..native.retry_campaign.trace import trace_controls

        # LOW-3: the run-level "artifact" field names a reply envelope, never the raw collection.
        raw = artifact(store, raw_cas_ref(result, distinct_from=(result.get("artifact"),)).sha256, retained)
        assessment = assess(raw)
        controls = trace_controls(raw, raw["dependency_identities"])
        if result.get("assessment") != assessment or raw.get("trace_controls") != controls:
            raise ValueError("retry native composition/control assessment differs from recomputation")
        if assessment["outcome"] != "passed":
            raise ValueError("retry independent history/clock/checksum predicates failed")
        return assessment["capabilities"], controls, raw
    if campaign in {"boot", "dma"}:
        from ..native.hardware_calibration import compositions
        from ..native.hardware_calibration.composition_artifacts import verify_composition_files

        custody = verify_composition_files(store, result.get("portable_file_custody"))
        retained.update(custody["artifacts"])
        if custody["outcome"] != "passed":
            raise ValueError("hardware portable file custody failed: " + "; ".join(custody["errors"]))

        raw = (
            artifact(store, result["raw_collection_artifact"], retained)
            if result.get("raw_collection_artifact")
            else result["raw_collection"]
        )
        assessment = compositions.assess_composition(campaign, raw)
        if result.get("assessment") != assessment:
            raise ValueError("hardware composition assessment differs from independent recomputation")
        function = getattr(compositions, "composition_controls", None)
        if function is None:
            raise ValueError("hardware composition lacks implemented deterministic native trace controls")
        controls = function(campaign, raw, result["dependency_identities"])
        if result.get("trace_controls") != controls:
            raise ValueError("hardware retained mutation controls differ from recomputation")
        return assessment["selected_obligations"], controls, result
    if campaign == "request":
        from ..native.request_network import collector

        if result.get("raw_collection_artifact"):
            raw = artifact(store, result["raw_collection_artifact"], retained)
        else:
            raw = _raw_by_role(store, result, "native-request-veth-raw-closure", retained)["raw_collection"]
        assessment = collector.assess_request_network(raw)
        if result.get("assessment") != assessment:
            raise ValueError("request native history/wire/syscall predicates differ from recomputation")
        function = getattr(collector, "composition_controls", None)
        if function is None:
            raise ValueError("request composition lacks implemented deterministic native trace controls")
        controls = function(raw, assessment, result["dependency_identities"])
        if result.get("trace_controls") != controls:
            raise ValueError("request retained mutation controls differ from recomputation")
        return assessment["selected_obligations"], controls, result
    raise ValueError("one of all five selected native compositions required")


def audit_composition(campaign, rows, intents, admission, store):
    reasons, retained, passed = [], set(), []
    expected = required_capabilities(campaign)
    selected = [row for row in rows if row["record"].get("campaign") == campaign]
    pending = [row for row in intents if row["record"].get("campaign") == campaign]
    if len(selected) != 1 or len(pending) != 1:
        return {
            "campaign": campaign,
            "outcome": "unavailable",
            "reasons": [
                "exactly one original native composition and pre-execution intent are required; missing/duplicate attempts cannot be selected away"
            ],
            "passed_capabilities": [],
            "artifacts": [],
        }
    record, intent = selected[0], pending[0]
    retained.update((record["digest"], intent["digest"]))
    body, declared = record["record"], intent["record"]
    try:
        if body.get("intent_record_id") != intent["id"]:
            reasons.append("composition does not reference its exact original intent")
        if (
            campaign not in CAMPAIGNS
            or body["source_sha256"] != admission["source_sha256"]
            or body["boot_id"] != admission["boot_id"]
        ):
            reasons.append("composition source/boot differs from original admission")
        for key in ("campaign", "group", "source_sha256", "boot_id"):
            if declared.get(key) != body.get(key):
                reasons.append("composition differs from original intent: " + key)
        if (
            not instant(admission["admitted_at"])
            <= instant(declared["started_at"])
            <= instant(intent["created"])
            <= instant(body["started_at"])
            <= instant(body["completed_at"])
            <= instant(record["created"])
        ):
            reasons.append("composition intent/collection/retention chronology differs")
        result = artifact(store, body["result_artifact"], retained)
        if (
            result.get("executed") is not True
            or result.get("execution_kind") != "native-composition"
            or result.get("outcome") != "passed"
            or body.get("outcome") != "passed"
        ):
            reasons.append("composition did not retain successful actual native execution")
        if result.get("group") != body.get("group"):
            reasons.append("native composition group differs from original intent")
        protocol = result.get("protocol", {})
        if (
            declared.get("protocol_sha256") != digest(protocol)
            or declared.get("protocol") != protocol
            or result.get("protocol_sha256") != digest(protocol)
        ):
            reasons.append(
                "native composition protocol/hash differs from exact original cohort prespecification"
            )
        capabilities, controls, source_body = recompute(campaign, result, store, retained)
        if set(capabilities) != set(expected):
            reasons.append("one or more selected native composition predicates are absent")
        for name in expected:
            row = capabilities.get(name)
            okay = (
                row is True
                if isinstance(row, bool)
                else predicate_passed(row)
                if isinstance(row, dict)
                else False
            )
            if okay:
                passed.append(name)
            else:
                reasons.append(name + ": actual native predicate failed or is absent")
        for field in ("source_before", "source_after"):
            if source_body.get(field, {}).get("sha256") != admission["source_sha256"]:
                reasons.append("composition native source is absent or stale")
        if source_body.get("boot_id", admission["boot_id"]) != admission["boot_id"]:
            reasons.append("native composition boot differs from admission")
        rows = controls.get("controls", [])
        if (
            {row.get("kind") for row in rows} != NEGATIVE_CONTROLS
            or len(rows) != 6
            or not all(row.get("detected") is True for row in rows)
        ):
            reasons.append("all six original retained trace corruption controls must be detected")
        for row in rows:
            trace = row.get("mutated_trace", row.get("mutated_events"))
            sha = row.get("mutated_trace_sha256", row.get("mutated_events_sha256"))
            if trace is None or sha != digest(trace):
                reasons.append("native mutation witness body/hash is absent or inconsistent")
        if controls.get("outcome", "passed") != "passed":
            reasons.append("native composition control baseline/assessment failed")
    except (ValueError, KeyError, TypeError, OSError, IndexError, AttributeError) as error:
        reasons.append(type(error).__name__ + ": " + str(error))
    return {
        "campaign": campaign,
        "outcome": "passed" if not reasons else "failed",
        "reasons": sorted(set(reasons)),
        "passed_capabilities": passed,
        "artifacts": sorted(retained),
    }
