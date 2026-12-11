"""Versioned native-event projections; probe verdicts never become trials."""

from __future__ import annotations

from ..stack.events import Event
from ..store import canonical, digest
from .contracts import EventBatch, ProjectionMapping


def _integer(value):
    return value is not None and value.kind in ("uint", "sint") and type(value.value) is int


def _typed_contract(value, mapping, *, returned=False):
    expected = (
        ("sint", mapping.return_width_bits, mapping.return_units, None, None)
        if returned
        else (
            mapping.value_kind,
            mapping.width_bits,
            mapping.units,
            mapping.address_space,
            mapping.endianness,
        )
    )
    actual = (value.kind, value.width_bits, value.units, value.address_space, value.endianness)
    if actual != expected:
        raise ValueError(
            "native typed kind, width, units, address space or byte order differs from the mapping"
        )


def _observe(event, mapping):
    if event.outcome in mapping.missing_outcomes:
        reason = event.payload.get("missing_reason")
        return (
            None,
            "censored" if event.outcome == "censored" else "missing",
            (
                reason.value
                if reason is not None and reason.kind == "text"
                else "declared missing native observation"
            ),
        )
    value = event.payload.get(mapping.field)
    if mapping.semantics == "syscall_errno_v1":
        returned = event.payload.get(mapping.return_field)
        if not _integer(returned) or returned.kind != "sint":
            return None, "not_modeled", "native signed return value is absent or has the wrong type"
        _typed_contract(returned, mapping, returned=True)
        if returned.value >= 0:
            return 0, "observed", "declared successful return; errno is ignored even when stale"
        if returned.value != -1:
            return None, "not_modeled", "return value is outside the selected source-level contract"
        if not _integer(value) or value.value <= 0:
            return None, "not_modeled", "failed return has no meaningful positive errno"
        _typed_contract(value, mapping)
        return (
            (1, "observed", "selected native errno on the documented failure return")
            if value.value in mapping.selected_errnos
            else (None, "not_modeled", "native errno is outside the explicitly selected query")
        )
    if value is None:
        return None, "not_modeled", "selected native payload field is absent"
    if mapping.semantics == "integer_reference_difference_v1":
        reference = event.payload.get(mapping.reference_field)
        if not _integer(value) or not _integer(reference):
            return (
                None,
                "not_modeled",
                "native/reference integer observations are missing or have the wrong type",
            )
        _typed_contract(value, mapping)
        _typed_contract(reference, mapping)
        return (
            int(value.value != reference.value),
            "observed",
            "explicit native integer/reference comparison; oracle independence remains a separate obligation",
        )
    expected_kind = "text" if mapping.semantics == "text_classes_v1" else "integer"
    if (expected_kind == "integer" and not _integer(value)) or (
        expected_kind == "text" and value.kind != "text"
    ):
        return (
            None,
            "not_modeled",
            "selected field does not have the declared native scalar type; booleans are not trials",
        )
    _typed_contract(value, mapping)
    if value.value in mapping.positive_values:
        return 1, "observed", "explicit positive native value"
    if value.value in mapping.negative_values:
        return 0, "observed", "explicit negative native value"
    return None, "not_modeled", "native value is outside both declared classes"


def project_batches(batches: list[dict], mapping: dict) -> dict:
    """Reproducibly map selected typed events, preserving every exclusion and source.

    A batch digest binds supplied bytes, not authenticity of a collector's claims.
    Public operations must retain and admit the actual native artifact independently.
    """
    rule = ProjectionMapping.model_validate(mapping)
    if (
        not isinstance(batches, list)
        or not 1 <= len(batches) <= 128
        or len(canonical(batches)) > 64 * 1024 * 1024
    ):
        raise ValueError("provide 1..128 bounded native event batches")
    normalized, summaries, trials = [], [], []
    batch_ids, run_ids, groups, event_ids, transactions = set(), set(), set(), set(), set()
    for raw in batches:
        batch = EventBatch.model_validate(raw)
        if batch.batch_id in batch_ids or batch.run_id in run_ids or batch.group in groups:
            raise ValueError("batch, collection-run and group identities must be distinct")
        batch_ids.add(batch.batch_id)
        run_ids.add(batch.run_id)
        groups.add(batch.group)
        if rule.event_kind not in batch.expected_counts:
            raise ValueError("batch must declare the expected selected event count")
        value = batch.model_dump()
        native_sha = digest(value)
        normalized.append(value)
        selected = 0
        status_counts = {"observed": 0, "missing": 0, "censored": 0, "not_modeled": 0}
        for index, record in enumerate(batch.events):
            event = Event.from_dict(record)
            if event.event_id in event_ids:
                raise ValueError("native event identity reused across independent groups")
            event_ids.add(event.event_id)
            if event.kind != rule.event_kind:
                continue
            selected += 1
            if event.source != rule.source or event.destination != rule.destination:
                raise ValueError("selected native event endpoint differs from the declared boundary")
            if event.clock.kind not in rule.allowed_clock_kinds:
                raise ValueError("selected event clock kind is not admitted by this projection")
            if event.transaction_id in transactions:
                raise ValueError(
                    "more than one selected observation for a trial transaction; declare a new aggregation mapping"
                )
            transactions.add(event.transaction_id)
            observation, status, reason = _observe(event, rule)
            context = None
            if rule.context_field is not None:
                label = event.payload.get(rule.context_field)
                if (
                    label is None
                    or label.kind != "text"
                    or label.width_bits is not None
                    or label.units is not None
                    or label.address_space is not None
                    or label.endianness is not None
                    or label.value not in rule.contexts
                ):
                    raise ValueError("selected observation lacks an admitted typed model context")
                context = rule.contexts.index(label.value)
            status_counts[status] += 1
            trials.append(
                {
                    "event_id": event.event_id,
                    "transaction_id": event.transaction_id,
                    "group": batch.group,
                    "batch_id": batch.batch_id,
                    "raw_batch_sha256": native_sha,
                    "event_index": index,
                    "observation": observation,
                    "status": status,
                    "reason": reason,
                    **(
                        {"context_index": context, "context": rule.contexts[context]}
                        if context is not None
                        else {}
                    ),
                }
            )
        summaries.append(
            {
                "group": batch.group,
                "batch_id": batch.batch_id,
                "raw_batch_sha256": native_sha,
                "selected_events": selected,
                "expected_events": batch.expected_counts[rule.event_kind],
                "ignored_event_count": len(batch.events) - selected,
                "trace_complete": batch.trace_complete and selected == batch.expected_counts[rule.event_kind],
                "status_counts": status_counts,
            }
        )
    if len(trials) > 100000:
        raise ValueError("projected trial count exceeds the resource budget")
    body = {
        "schema_version": "active-computeference.projected-trials.v1",
        "mapping": rule.model_dump(),
        "mapping_sha256": digest(rule.model_dump()),
        "batches": normalized,
        "groups": summaries,
        "trials": trials,
    }
    return {
        "kind": "ProjectedTrialDataset",
        "status": "completed" if all(group["trace_complete"] for group in summaries) else "inconclusive",
        "dataset_sha256": digest(body),
        "data": body,
        "limitations": [
            "Raw artifact/source identities bind retained observations but do not authenticate collector truth or establish measurement/oracle independence.",
            "Missing, censored, not-modeled and ignored events never become successful Bernoulli observations.",
            "Distinct run/group/event identities prevent direct reuse, not all workload correlation or deliberate relabeling.",
        ],
    }


def admit_projection(projected: dict) -> dict:
    if (
        not isinstance(projected, dict)
        or projected.get("kind") != "ProjectedTrialDataset"
        or not isinstance(projected.get("data"), dict)
    ):
        raise ValueError("a projected native-trial dataset is required")
    data = projected["data"]
    if digest(data) != projected.get("dataset_sha256"):
        raise ValueError("projected dataset integrity mismatch")
    reconstructed = project_batches(data["batches"], data["mapping"])
    if reconstructed["dataset_sha256"] != projected["dataset_sha256"] or reconstructed[
        "status"
    ] != projected.get("status"):
        raise ValueError("projection differs from its native observations and versioned mapping")
    return reconstructed
