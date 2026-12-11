"""Ledger-gated runtime driver for the preregistered ``s06_hierarchical_v2`` cohort.

The driver connects native v2 collection, the persistent :class:`ProtocolLedger` and the
three-route backend parity check in the one preregistered order::

    collect fit -> freeze fit -> parity -> collect validation -> validate once
      -> (only if validation passed) authorize held-out -> collect held-out -> score held-out

Invariants enforced here (acceptance conditions A1-A7 of the S06 v2 execution plan):

* The general-purpose runtime defaults to refused. The dedicated guest entry point
  scopes v2 admission to its controller and requires an independent root phase grant
  before the one-use package dispatch. Direct adapter calls cannot collect.
* The protocol digest must equal the preregistered digest (A1); the frozen protocol module,
  its thresholds, alpha, design rho and allocation are never modified (A7).
* Groups are collected exactly in the preregistered partitions (A2); the collector callback
  never sees a held-out group unless the ledger holds a verified ``03-holdout-authorization``
  step, i.e. the single validation check passed (A5).
* An exclusive runner locks the ledger state. A durable phase-start record precedes every
  collection. If the process exits before the ledger commits that phase, a later attempt
  reports the interruption as inconclusive without recollecting observations.
* All three routes are required; no route is substituted (A4).
* The boot identity is captured before and after the run and on every native record; any
  change makes the run inconclusive (A6).  An inconclusive run consumes v2.0.0: a rerun needs
  a new preregistered version with fresh groups and seeds.

Unsuccessful outcomes are returned and retained as such; they are never retried here.
"""
from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from ..native.network_trials import contracts, s06_dispatch
from ..native.network_trials import s06_protocol as protocol
from ..store import digest
from . import s06_v2_assessment as assessment

SCHEMA_VERSION = "active-computeference.s06-v2-runtime-driver.v1"
PREREGISTERED_DIGEST = "55f585c83debedbc692534d884bf3ae729620c9cc3166d2e8c51a7f41641dd59"
NATIVE_PHASES = {"fit": "fit", "validation": "validation", "heldout": "test"}
ROOT_PHASE_SCHEMA = "active-computeference.s06-v2-native-phase.v1"

Collector = Callable[[str, str], Mapping]
"""``collect(phase, group) -> native record`` for one preregistered group (guest-only)."""


class DriverRefused(protocol.ProtocolError):
    """The driver was asked to run without admission or outside the preregistration."""


def require_runtime_admission() -> None:
    """Refuse outside a v2-authorized controller or explicit contract fixture."""
    if not contracts.s06_v2_runtime_admitted():
        raise DriverRefused(contracts.S06_V2_REFUSAL)


def require_preregistration() -> None:
    """A1/A2: the protocol digest and the collector schedule equal the preregistration."""
    if protocol.protocol_digest() != PREREGISTERED_DIGEST:
        raise DriverRefused("s06_hierarchical_v2 protocol digest differs from the preregistration")
    schedule = {phase: tuple(contracts.S06_V2_TOPOLOGY_PARTITIONS[native]) for phase, native in NATIVE_PHASES.items()}
    if schedule != {phase: tuple(groups) for phase, groups in protocol.PARTITIONS.items()} \
            or dict(contracts.S06_V2_TOPOLOGY_SEEDS) != dict(protocol.SEEDS):
        raise DriverRefused("collector v2 schedule differs from the preregistered partitions and seeds")


def native_record(result: Mapping, raw: Mapping) -> dict:
    """Protocol-shaped native record from one ``run_network_trials`` result and its raw artifact.

    Only fields the protocol scores are copied; status, boot and completeness come from the
    retained native evidence and are never defaulted to success.
    """
    batch = result.get("batch") or {}
    return {"group": result.get("group"), "boot_id": batch.get("boot_id", raw.get("boot_id")),
            "status": result.get("status"), "selected_missing": list(raw.get("selected_missing") or []),
            "workload": raw.get("workload"), "fresh_topology": raw.get("fresh_topology"),
            "observations": raw.get("observations"),
            "trace_complete": batch.get("trace_complete"), "batch_sha256": result.get("batch_sha256"),
            "raw_native_artifact": result.get("raw_native_artifact")}


def _collect_phase(collect: Collector, phase: str, ledger: protocol.ProtocolLedger) -> list[Mapping]:
    if phase == "heldout" and ledger.holdout_authorization is None:
        raise protocol.HoldoutSealed("held-out natives are never collected before ledger authorization")
    records = []
    for group in protocol.PARTITIONS[phase]:
        record = collect(phase, group)
        if not isinstance(record, Mapping) or record.get("group") != group:
            raise DriverRefused(f"collector returned a record for another group than {group}")
        records.append(record)
    return records


def _receipt(ledger, outcome: str, steps: list, *, boot_start: str, boot_end: str | None, reasons=()) -> dict:
    return {"schema_version": SCHEMA_VERSION, "protocol_key": protocol.PROFILE_KEY,
            "protocol_digest": protocol.protocol_digest(), "runtime_admission": contracts.S06_V2_RUNTIME_ADMISSION,
            "outcome": outcome, "reasons": list(reasons), "steps": steps,
            "boot": {"protocol": ledger.boot_id if ledger else None, "start": boot_start, "end": boot_end},
            "ledger": ledger.record() if ledger else None,
            "qualification_scope": "S06 v2 on one virtual boot only; not full_stack_qualified, not physical_qualified"}


def terminal_path(state_dir: str | os.PathLike) -> Path:
    """Durable marker beside (never inside) the ledger journal: the run consumed v2.0.0."""
    return Path(state_dir) / f"{protocol.protocol_digest()}.driver-terminal.json"


def _phase_start_path(state_dir: Path, phase: str) -> Path:
    return state_dir / f"{protocol.protocol_digest()}.driver-{phase}-started.json"


def _write_state(path: Path, record: Mapping) -> None:
    raw = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


@contextmanager
def _run_lock(state_dir: Path):
    if state_dir.is_symlink():
        raise DriverRefused("ledger state directory must not be a symlink")
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = state_dir / f"{protocol.protocol_digest()}.driver.lock"
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise DriverRefused("the S06 v2 ledger already has a running driver") from error
        yield
    finally:
        os.close(descriptor)


class _NativeCollection:
    """Retain every actual group and issue the package dispatch only after the root phase grant."""

    def __init__(self, cohort_id, source_sha256, plan, store, directory, publish_root_phase):
        self.cohort_id = cohort_id
        self.source_sha256 = source_sha256
        self.plan_sha256 = digest(plan)
        self.store = store
        self.directory = directory
        self.publish_root_phase = publish_root_phase
        self.topologies = set()
        self.groups = []

    def grant(self, phase, ledger, parity_sha256):
        record = {
            "schema_version": ROOT_PHASE_SCHEMA, "protocol_digest": ledger.protocol_digest,
            "boot_id": ledger.boot_id, "cohort_id": self.cohort_id, "source_sha256": self.source_sha256,
            "plan_sha256": self.plan_sha256, "phase": phase,
            "fit_digest": ledger.fit.digest if ledger.fit else None, "parity_sha256": parity_sha256,
            "validation_digest": ledger.validation.digest if ledger.validation else None,
            "holdout_authorization": ledger.holdout_authorization,
        }
        _write_state(self.directory / f"{phase}-grant.json", record)
        self.publish_root_phase(record)
        return record

    def collect(self, collect, phase, group, grant):
        with s06_dispatch.driver_group(group, grant):
            native = collect(phase, group)
        key = self.store.publish(native)
        topology = native.get("fresh_topology") or {}
        row = {
            "phase": phase, "group": group, "native_artifact": key, "status": native.get("status"),
            "trace_complete": native.get("trace_complete"), "topology_run_id": topology.get("run_id"),
            "collection_artifact": native.get("collection_artifact"),
            "raw_native_artifact": native.get("raw_native_artifact"), "batch_sha256": native.get("batch_sha256"),
        }
        _write_state(self.directory / f"{group}-evidence.json", row)
        self.groups.append(row)
        if (
            native.get("boot_id") != grant["boot_id"] or native.get("status") != "completed"
            or native.get("trace_complete") is not True or not row["topology_run_id"]
            or not all(row[name] for name in ("collection_artifact", "raw_native_artifact", "batch_sha256"))
        ):
            raise DriverRefused(f"{group} has unavailable or incomplete native evidence")
        if row["topology_run_id"] in self.topologies:
            raise DriverRefused(f"{group} reused a topology already observed in this cohort")
        self.topologies.add(row["topology_run_id"])
        return native


def run_cohort(*, boot_id: str, state_dir: str | os.PathLike, collect: Collector,
               current_boot: Callable[[], str], parity: Callable[..., tuple[Any, dict]] | None = None,
               parity_options: Mapping | None = None, _native: _NativeCollection | None = None) -> dict:
    """Run (or resume) the single preregistered v2 cohort through its persistent ledger.

    ``collect`` runs one preregistered group natively (guest-only) and returns its protocol
    record; ``current_boot`` reads the live boot identity; ``parity`` defaults to the
    three-route :func:`s06_backends.run_parity`.  Returns a driver receipt whose ``outcome`` is
    ``passed``, ``failed``, ``inconclusive``, ``validation-<status>`` (held-out sealed) or
    ``already-scored``.  An inconclusive outcome is recorded durably beside the ledger and every
    later call refuses: a rerun needs a newly preregistered version with fresh groups.
    """
    require_runtime_admission()
    require_preregistration()
    if parity is None:
        from ..native.network_trials.s06_backends import run_parity as parity
    state_dir = Path(state_dir)
    with _run_lock(state_dir):
        return _run_locked_cohort(
            boot_id=boot_id,
            state_dir=state_dir,
            collect=collect,
            current_boot=current_boot,
            parity=parity,
            parity_options=parity_options,
            native=_native,
        )


def _run_locked_cohort(*, boot_id, state_dir, collect, current_boot, parity, parity_options, native):
    terminal = terminal_path(state_dir)
    if terminal.exists() or terminal.is_symlink():
        raise DriverRefused("this s06_hierarchical_v2 version already ended inconclusive; preregister a new version")
    start = current_boot()
    if start != boot_id:
        raise DriverRefused("the live boot differs from the protocol boot; the run would be inconclusive")
    ledger = assessment.open_ledger(boot_id, state_dir)
    steps: list[dict] = []
    parity_sha256 = None

    def boot_changed() -> str | None:
        now = current_boot()
        return None if now == boot_id else now

    def stop(outcome, reasons):
        receipt = _receipt(ledger, outcome, steps, boot_start=start, boot_end=current_boot(), reasons=reasons)
        if native is not None:
            receipt.update(cohort_id=native.cohort_id, execution_source_sha256=native.source_sha256,
                           plan_sha256=native.plan_sha256, groups=native.groups,
                           runtime_admission="root-phase-controller")
        if outcome == "inconclusive":
            _write_state(terminal, receipt)
        return receipt

    def collect_phase(phase):
        _write_state(_phase_start_path(state_dir, phase), {"phase": phase, "ledger": ledger.record()})
        try:
            if native is None:
                return _collect_phase(collect, phase, ledger), None
            if current_boot() != boot_id:
                raise DriverRefused("the live boot changed before native phase authorization")
            grant = native.grant(phase, ledger, parity_sha256)

            def authorized_collect(phase, group):
                return native.collect(collect, phase, group, grant)

            return _collect_phase(authorized_collect, phase, ledger), None
        except protocol.HoldoutSealed:
            raise
        except Exception as error:  # noqa: BLE001 - an interrupted collection is inconclusive, never retried
            return None, f"{phase} collection interrupted ({type(error).__name__}: {error})"

    if ledger.holdout is not None:
        return stop("already-scored", ["the held-out partition was already scored under this ledger"])
    for phase, committed in (
        ("fit", ledger.fit),
        ("validation", ledger.validation),
        ("heldout", ledger.holdout),
    ):
        marker = _phase_start_path(state_dir, phase)
        if committed is None and (marker.exists() or marker.is_symlink()):
            return stop("inconclusive", [f"{phase} collection started but its ledger step was not committed"])
    if ledger.fit is None:
        natives, failure = collect_phase("fit")
        if failure:
            return stop("inconclusive", [failure])
        try:
            fit = ledger.freeze_fit(natives)
        except protocol.ProtocolError as error:
            return stop("inconclusive", [str(error)])
        steps.append({"step": "fit", "fit_digest": fit.digest, "fit_data_digest": fit.fit_data_digest})
    if (changed := boot_changed()) is not None:
        return stop("inconclusive", [f"boot changed after fit: {changed}"])
    try:
        _, parity_receipt = parity(ledger.fit, **dict(parity_options or {}))
        outputs = parity_receipt["outputs"]
        result = protocol.backend_parity(ledger.fit, outputs)
    except Exception as error:  # noqa: BLE001 - a route failure is inconclusive; no route is substituted
        return stop("inconclusive", [f"backend parity unavailable ({type(error).__name__}: {error})"])
    if set(outputs) != set(protocol.BACKEND_ROUTES):
        return stop("inconclusive", ["backend parity must cover exactly the three registered routes"])
    steps.append({"step": "parity", "status": result.status, "digest": parity_receipt.get("digest"),
                  "max_abs_difference": result.max_abs_difference})
    if not result.passed:
        return stop("inconclusive", ["backend parity failed for the retained fit", *result.reasons])
    if native is not None:
        parity_sha256 = native.store.publish(parity_receipt)
        steps[-1]["parity_artifact"] = parity_sha256
    if ledger.validation is None:
        natives, failure = collect_phase("validation")
        if failure:
            return stop("inconclusive", [failure])
        if (changed := boot_changed()) is not None:
            return stop("inconclusive", [f"boot changed during validation collection: {changed}"])
        decision = assessment.validate(ledger, natives, outputs)["validation"]
        steps.append({"step": "validation", "status": decision["status"], "digest": decision.get("digest")})
    if ledger.validation.status != "passed":
        return stop("inconclusive" if ledger.validation.status == "inconclusive" else
                    f"validation-{ledger.validation.status}",
                    ["held-out stays sealed and uncollected unless the single validation check passed",
                     *ledger.validation.reasons])
    if ledger.holdout_authorization is None:
        token = ledger.authorize_holdout(ledger.fit.digest, ledger.validation.digest)
        steps.append({"step": "holdout-authorization", "authorization": token})
    natives, failure = collect_phase("heldout")
    if failure:
        return stop("inconclusive", [failure])
    if (changed := boot_changed()) is not None:
        return stop("inconclusive", [f"boot changed during held-out collection: {changed}"])
    heldout = ledger.score_holdout(ledger.holdout_authorization, natives, result)
    steps.append({"step": "heldout", "status": heldout.status, "digest": heldout.digest})
    return stop(heldout.status, list(heldout.reasons))


def guest_collector(trial_plan: Mapping, *, run_trials=None, store=None, retain_result=False) -> Collector:
    """Bind ``collect(phase, group)`` to native guest collection under one frozen plan.

    ``run_network_trials`` admits each group through ``contracts.admit`` and the plan
    validation, both of which refuse v2 while the runtime switch is ``refused``.
    """
    if run_trials is None:
        from ..native.network_trials import run_network_trials as run_trials
    if store is None:
        from ..paths import state_root
        from ..store import Store

        store = Store(state_root())

    def collect(phase: str, group: str) -> dict:
        if group not in protocol.PARTITIONS.get(phase, ()):
            raise DriverRefused(f"{group} is not a preregistered {phase} group")
        result = run_trials("S06", group=group, trials=128, trial_plan=dict(trial_plan))
        raw_key = result.get("raw_native_artifact")
        raw = store.artifact(raw_key) if raw_key else {}
        record = native_record(result, raw if isinstance(raw, Mapping) else {})
        if retain_result:
            record["collection_artifact"] = store.publish(result)
        return record

    return collect


def run_guest_cohort(*, cohort_id: str, source_sha256: str, publish_root_phase: Callable[[dict], None],
                     parity_options: Mapping | None = None) -> dict:
    """Run the prospective v2 cohort with current-source and privileged-operator custody."""
    from ..lab import is_guest
    from ..paths import state_root
    from ..provenance import source_identity
    from ..store import Store
    from .catalogue import profile_metadata

    if not is_guest():
        raise DriverRefused("S06 v2 empirical collection requires the dedicated VM")
    if str(UUID(cohort_id)) != cohort_id or source_identity()["sha256"] != source_sha256:
        raise DriverRefused("S06 v2 requires the selected fresh cohort and exact execution source")

    def boot():
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()

    with s06_dispatch.phase_controller():
        boot_id = boot()
        plan = collection_plan(profile_metadata("S06"), cohort_id=cohort_id, boot_id=boot_id,
                               admitted_at=datetime.now(UTC).isoformat())
        store = Store(state_root())
        directory = state_root() / "s06-hierarchical-v2"
        directory.mkdir(mode=0o700)
        _write_state(directory / "trial-plan.json", plan)
        native = _NativeCollection(cohort_id, source_sha256, plan, store, directory, publish_root_phase)
        receipt = run_cohort(boot_id=boot_id, state_dir=directory,
                             collect=guest_collector(plan, store=store, retain_result=True),
                             current_boot=boot, parity_options=parity_options, _native=native)
        _write_state(directory / "run-receipt.json", receipt)
        return receipt


def collection_plan(metadata: Mapping, *, cohort_id: str, boot_id: str, admitted_at: str) -> dict:
    """Frozen collection TrialPlan for the v2 partitions (admission identities only).

    The generic TrialPlan schema requires one prespecified threshold; v2 records only the already
    registered zero-exclusion rule (``excluded_fraction: 0.0``; any gap is inconclusive) and the
    registered drift rule.  No v1 accuracy threshold is stamped: v2 decisions come solely from
    the preregistered decision rule and ledger.  ``predictive_interval_mass`` is required by the
    schema and inert for v2.
    """
    from ..paths import project_root
    from ..trial_evidence.contracts import TrialPlan, mapping_identity

    require_preregistration()
    design = json.loads((project_root() / "profiles/qualification_protocols.json").read_text())
    if design["metrics"].get("excluded_fraction") != 0.0:
        raise DriverRefused("the registered zero-exclusion rule changed; v2 collection is not admitted")
    if metadata.get("profile_id") != "S06":
        raise DriverRefused("the v2 collection plan is for profile S06 only")
    minimum = protocol.CONNECTIONS_PER_STRATUM * len(protocol.LOSS_STRATA)
    plan = {
        "plan_id": f"{cohort_id}/S06/{protocol.PROFILE_KEY}",
        "admitted_at": admitted_at,
        "model_semantic_sha256": metadata["empirical_semantic_sha256"],
        "mapping_sha256": mapping_identity(metadata["mapping"]),
        "target_id": metadata["target_id"], "target_kind": metadata["target_kind"], "boot_id": boot_id,
        "workload_id": metadata["configuration"]["workload_id"],
        "workload_configuration_sha256": metadata["configuration"]["workload_configuration_sha256"],
        "collector_id": metadata["collector"]["collector_id"],
        "collector_source_sha256": metadata["collector"]["collector_source_sha256"],
        "fit_groups": list(protocol.PARTITIONS["fit"]),
        "validation_groups": list(protocol.PARTITIONS["validation"]),
        "test_groups": list(protocol.PARTITIONS["heldout"]),
        "minimum_observed_per_group": minimum,
        "maximum_excluded_fraction": 0.0,
        "predictive_interval_mass": 1.0 - protocol.ALPHA_FAMILYWISE,
        "thresholds": {"excluded_fraction": 0.0},
        "measurement_role": metadata["collector"]["collector_id"] + "/S06",
        "oracle_role": f"S06/{protocol.PROFILE_KEY}/preregistered-decision-rule",
        "independence_assumptions": list(metadata["mapping"]["assumptions"]) + [
            "Each scored group rebuilds one namespace pair and veth; connections within a group share one topology.",
            "Between-topology dependence is modelled by the preregistered beta-binomial design rho; "
            "all topologies share one VM and boot.",
            "Decisions use only the frozen s06_hierarchical_v2 rule and persistent ledger; "
            "no v1 metric threshold applies.",
        ],
        "observation_overhead": "Native traces and collector observation are included.",
        "drift": {**design["drift"], "minimum_observed_per_group": minimum, "maximum_excluded_fraction": 0.0},
    }
    return TrialPlan.model_validate(plan).model_dump()
