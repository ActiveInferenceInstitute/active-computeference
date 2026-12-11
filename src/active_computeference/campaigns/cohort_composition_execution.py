"""Prespecified native composition execution, with interrupted intents retained."""

from __future__ import annotations

from pathlib import Path

from ..lab import is_guest
from ..paths import state_root
from ..provenance import source_identity
from ..store import Store, digest, now
from .cohort_execution import _admission


def _boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def composition_protocol(campaign, group):
    """Resolve only fixed project-owned protocol factories before native work."""
    if campaign == "storage":
        from ..native.os_runtime.storage_campaign import protocol
    elif campaign == "retry":
        from ..native.retry_campaign.collector import protocol
    elif campaign in ("dma", "boot"):
        from ..native.hardware_calibration.compositions import composition_protocol as factory

        return factory(campaign, group)
    elif campaign == "request":
        from ..native.request_network.collector import composition_protocol as protocol
    else:
        raise ValueError("one of all five declared native compositions required")
    return protocol(group)


def _collect(campaign, group, plan, intent_id):
    if campaign == "storage":
        from ..native.os_runtime.storage_campaign import run_composition

        return run_composition(group=group, trial_plan=plan, cohort_intent_id=intent_id)
    if campaign == "retry":
        from ..native.retry_campaign import run_composition

        return run_composition(group=group, cohort_intent_id=intent_id)
    if campaign in ("dma", "boot"):
        from ..native.hardware_calibration.compositions import run_composition

        return run_composition(campaign, group=group, cohort_intent_id=intent_id)
    from ..native.request_network import run_composition

    return run_composition(group=group, cohort_intent_id=intent_id)


def run_composition(*, campaign, group=None, admission_record_id=None, calibration_plan=None, store=None):
    if campaign not in ("request", "storage", "dma", "boot", "retry"):
        raise ValueError("one of all five declared native compositions required")
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "native compositions require the dedicated VM",
        }
    if calibration_plan is not None and campaign != "storage":
        raise ValueError("a single-profile inference plan cannot admit this native composition")
    group = group or (
        ("qual-fit-01" if admission_record_id else "dev-fit-01") if campaign == "request" else "fit"
    )
    store = store or Store(state_root())
    if admission_record_id is None:
        if group.startswith("qual-") or group in ("heldout", "held-out"):
            raise ValueError("reserved final composition groups require original cohort admission")
        return _collect(campaign, group, calibration_plan, None)
    admission = _admission(store, admission_record_id)
    if calibration_plan is not None:
        raise ValueError(
            "a cohort composition uses its original retained plan; caller substitutions are forbidden"
        )
    for kind in ("NativeCohortComposition", "NativeCohortCompositionIntent"):
        if any(
            row["record"].get("admission_record_id") == admission_record_id
            and row["record"].get("campaign") == campaign
            for row in store.records(kind, limit=1000)
        ):
            raise ValueError(
                "composition intent/result already retained; preserve interruptions and forbid best-run selection"
            )
    protocol = composition_protocol(campaign, group)
    intent = {
        "admission_record_id": admission_record_id,
        "campaign": campaign,
        "group": group,
        "source_sha256": admission["source_sha256"],
        "boot_id": admission["boot_id"],
        "started_at": now(),
        "protocol": protocol,
        "protocol_sha256": digest(protocol),
        "outcome": "admitted-not-completed",
        "interruption_policy": "retained intent never becomes successful completion after restart",
    }
    intent_id = store.add_record("NativeCohortCompositionIntent", intent)
    started = now()
    try:
        result = _collect(
            campaign, group, admission["trial_plans"]["H12"] if campaign == "storage" else None, intent_id
        )
    except Exception as error:
        result = {
            "status": "failed",
            "executed": True,
            "outcome": "failed",
            "error": {"type": type(error).__name__, "message": str(error)},
        }
    stable = source_identity()["sha256"] == admission["source_sha256"] and _boot_id() == admission["boot_id"]
    identity = result.get("protocol") == protocol and result.get("protocol_sha256") == digest(protocol)
    result_sha = store.publish(result)
    body = {
        "admission_record_id": admission_record_id,
        "intent_record_id": intent_id,
        "campaign": campaign,
        "group": group,
        "source_sha256": admission["source_sha256"],
        "boot_id": admission["boot_id"],
        "started_at": started,
        "completed_at": now(),
        "result_artifact": result_sha,
        "outcome": "passed" if stable and identity and result.get("outcome") == "passed" else "failed",
        "source_boot_stable": stable,
        "original_protocol_preserved": identity,
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [{"sha256": result_sha, "role": "original-native-composition-result"}],
            "files": [],
        },
    }
    record_id = store.add_record("NativeCohortComposition", body)
    return {
        "status": "completed",
        "executed": True,
        "outcome": body["outcome"],
        "record_id": record_id,
        "intent_record_id": intent_id,
        "result_artifact": result_sha,
        "full_stack_qualified": False,
        "evidence_references": body["evidence_references"],
    }
