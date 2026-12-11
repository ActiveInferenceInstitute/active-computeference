"""Pure admission checks over retained native pairs, with exact residual arithmetic."""

from __future__ import annotations

from fractions import Fraction

from ..stack.capabilities import required_capabilities
from ..stack.events import TypedValue, rational
from ..store import digest
from .contracts import CampaignProtocol, CaseResult, instant


def _metadata(value):
    return value.model_dump(exclude={"value"})


def _number(value):
    native = TypedValue.from_dict(value.model_dump())
    return rational(native.value) if native.kind == "rational" else Fraction(native.value)


def assess_cases(protocol: dict, cases: list[dict]) -> dict:
    """Check only declared queries; report missing capabilities and all phases.

    This is not an empirical model fit, native reference execution, authentication
    service, or the whole-stack qualification gate. Independent raw witnesses
    remain necessary even when every supplied pair satisfies its predicate.
    """
    plan = CampaignProtocol.model_validate(protocol)
    if not isinstance(cases, list) or len(cases) > 4096:
        raise ValueError("campaign cases must be a bounded list")
    admitted = [CaseResult.model_validate(case) for case in cases]
    if len({case.case_id for case in admitted}) != len(admitted):
        raise ValueError("duplicate native case identity")
    groups = {group.group_id: group for group in plan.groups}
    queries = {query.query_id: query for query in plan.queries}
    occupied, inspections = set(), []
    expected = {
        (query.query_id, group.group_id, repetition)
        for query in plan.queries
        for group in plan.groups
        for repetition in range(group.repetitions)
    }
    for case in admitted:
        if case.group_id not in groups or case.query_id not in queries:
            raise ValueError("case query/group is outside the prespecified campaign")
        group, query = groups[case.group_id], queries[case.query_id]
        slot = (case.query_id, case.group_id, case.repetition)
        if slot not in expected or slot in occupied:
            raise ValueError("duplicate or out-of-range native query repetition")
        occupied.add(slot)
        reasons = []
        identities = {
            "protocol_sha256": digest(plan.model_dump(mode="json")),
            "workload_configuration_sha256": group.workload_configuration_sha256,
            "source_sha256": plan.source_sha256,
            "native_lock_sha256": plan.native_lock_sha256,
            "target": plan.target,
            "boot_id": plan.boot_id,
            "measurement_role": query.measurement.role_id,
            "reference_role": query.reference.role_id,
        }
        for key, value in identities.items():
            if getattr(case, key) != value:
                reasons.append(key + " differs from prespecification")
        if instant(case.started_at) < instant(plan.admitted_at):
            reasons.append("native collection predates campaign admission")
        error = None
        if case.outcome != "completed":
            reasons.append("native outcome is " + case.outcome)
        elif any(
            _metadata(value) != _metadata(query.value_contract) for value in (case.observed, case.reference)
        ):
            reasons.append("native/reference types, units, width or address domain differ")
        elif query.comparison == "exact":
            equal = case.observed.model_dump() == case.reference.model_dump()
            if query.value_contract.kind == "rational":
                equal = _number(case.observed) == _number(case.reference)
            if not equal:
                reasons.append("native observable disagrees with the independent reference")
        else:
            error = abs(_number(case.observed) - _number(case.reference))
            if error > rational(query.maximum_absolute_error):
                reasons.append("native residual exceeds the prespecified query bound")
        inspections.append(
            {
                "case_id": case.case_id,
                "query_id": case.query_id,
                "group_id": case.group_id,
                "phase": group.phase,
                "repetition": case.repetition,
                "native_outcome": case.outcome,
                "pair_predicate_passed": not reasons,
                "absolute_error": str(error) if error is not None else None,
                "reasons": reasons,
            }
        )
    missing = sorted(expected - occupied)
    covered = set().union(*(set(query.capabilities) for query in plan.queries))
    uncovered = sorted(set(required_capabilities(plan.profile_id)) - covered)
    passed = not missing and bool(inspections) and all(row["pair_predicate_passed"] for row in inspections)
    return {
        "schema_version": "active-computeference.layer-pair-assessment.v1",
        "status": "completed",
        "outcome": "passed" if passed else "inconclusive" if missing else "failed",
        "profile_id": plan.profile_id,
        "protocol_sha256": digest(plan.model_dump(mode="json")),
        "expected_pairs": len(expected),
        "received_pairs": len(inspections),
        "missing_pairs": [list(slot) for slot in missing],
        "uncovered_selected_capabilities": uncovered,
        "phases": {
            phase: [row for row in inspections if row["phase"] == phase]
            for phase in ("fit", "validation", "heldout")
        },
        "empirical_model_fitted": False,
        "profile_qualified": False,
        "limitations": [
            "Pairs are retained native/reference observations, not statistically independent pass-rate trials.",
            "This checks declarations and exact pair predicates, not the authenticity or independence of raw measurements.",
            "Independent GNN empirical fitting/calibration, negative controls and native compositions remain separate obligations.",
        ],
    }
