"""Assessment routing for the preregistered S06 hierarchical v2 protocol.

Every ``s06_hierarchical_v2`` assessment and score goes through
:mod:`active_computeference.native.network_trials.s06_protocol`: its frozen decision
rule, its preregistered acceptance thresholds and its persistent sequencing ledger.  The
v1 metric thresholds (``profiles/qualification_protocols.json`` ``metrics``:
``group_rate_mae``, ``group_rate_max_error`` and friends) are never stamped on, compared
with or reported for a v2 cohort; :func:`refuse_v1_metric_scoring` is the guard the v1
trial-plan and calibration paths call.

Runtime collection of v2 groups is refused (Option A) until the VM root helper is
reprovisioned; this module scores supplied native results offline and never opens the
held-out partition on its own: :func:`open_heldout` must be called explicitly after the
single validation check passed.
"""
from __future__ import annotations

import os
from typing import Iterable, Mapping, Sequence

from ..native.network_trials import contracts as network_contracts
from ..native.network_trials import s06_protocol as protocol

SCHEMA_VERSION = "active-computeference.s06-v2-assessment.v1"
PROFILE_KEY = protocol.PROFILE_KEY
RUNTIME_ADMISSION = network_contracts.S06_V2_RUNTIME_ADMISSION  # import-time snapshot; decision_rule reads live


def is_v2_group(name) -> bool:
    return isinstance(name, str) and name in protocol.GROUP_PHASE


def _names(groups) -> Iterable:
    if isinstance(groups, Mapping):
        for value in groups.values():
            yield from _names(value)
    elif isinstance(groups, (list, tuple, set, frozenset)):
        for value in groups:
            yield from _names(value)
    else:
        yield groups


def refuse_v1_metric_scoring(groups, *, context: str = "scoring") -> None:
    """Raise when v1 metric thresholds would be applied to any ``s06_hierarchical_v2`` group."""
    if any(is_v2_group(name) for name in _names(groups)):
        raise ValueError(
            f"{context}: s06_hierarchical_v2 groups are scored only by the preregistered v2 decision rule "
            "(campaigns.s06_v2_assessment); v1 metric thresholds never apply"
        )


def decision_rule() -> dict:
    """The preregistered v2 acceptance rule; there are no v1 metric thresholds in it."""
    document = protocol.protocol_document()
    return {
        "schema_version": SCHEMA_VERSION,
        "protocol_key": PROFILE_KEY,
        "protocol_id": document["protocol_id"],
        "protocol_digest": protocol.protocol_digest(),
        "acceptance": document["acceptance"],
        "backend_parity": document["backend_parity"],
        "sequencing": document["sequencing"],
        "runtime_admission": network_contracts.S06_V2_RUNTIME_ADMISSION,
        "v1_metric_thresholds": None,
    }


def open_ledger(boot_id: str, state_dir: str | os.PathLike) -> protocol.ProtocolLedger:
    """Assessments always use the persistent ledger; an ephemeral ledger is refused here."""
    if state_dir is None:
        raise ValueError("s06_hierarchical_v2 assessment requires a persistent ledger state directory")
    return protocol.ProtocolLedger(boot_id, state_dir=state_dir)


def _receipt(ledger: protocol.ProtocolLedger, **extra) -> dict:
    return {"schema_version": SCHEMA_VERSION, "protocol_key": PROFILE_KEY, "decision_rule": decision_rule(),
            "ledger": ledger.record(), **extra}


def freeze_fit(ledger: protocol.ProtocolLedger, natives: Sequence[Mapping]) -> dict:
    fit = ledger.freeze_fit(natives)
    return _receipt(ledger, fit={"digest": fit.digest, "fit_data_digest": fit.fit_data_digest,
                                 "posteriors": [p.record() for p in fit.posteriors]})


def validate(ledger: protocol.ProtocolLedger, natives: Sequence[Mapping], backend_outputs: Mapping) -> dict:
    """Score the single validation partition under the frozen fit (consumes the check)."""
    if ledger.fit is None:
        raise protocol.ProtocolError("fit must be frozen before validation")
    parity = protocol.backend_parity(ledger.fit, backend_outputs)
    decision = ledger.validate(natives, parity)
    return _receipt(ledger, parity={"status": parity.status, "reasons": list(parity.reasons),
                                    "max_abs_difference": parity.max_abs_difference},
                    validation=decision.record())


def open_heldout(ledger: protocol.ProtocolLedger, natives: Sequence[Mapping], backend_outputs: Mapping) -> dict:
    """Explicitly authorize and score the held-out partition once (only after validation passed)."""
    if ledger.fit is None or ledger.validation is None:
        raise protocol.HoldoutSealed("held-out partition is sealed")
    token = ledger.authorize_holdout(ledger.fit.digest, ledger.validation.digest)
    parity = protocol.backend_parity(ledger.fit, backend_outputs)
    decision = ledger.score_holdout(token, natives, parity)
    return _receipt(ledger, authorization=token, heldout=decision.record())


def assess(*, boot_id: str, state_dir: str | os.PathLike, fit_natives: Sequence[Mapping],
           validation_natives: Sequence[Mapping], backend_outputs: Mapping) -> dict:
    """Fit, freeze and validate once through the persistent ledger; held-out stays sealed."""
    ledger = open_ledger(boot_id, state_dir)
    freeze_fit(ledger, fit_natives)
    return validate(ledger, validation_natives, backend_outputs)
