"""VM-only S09/S10 independent layer collection; never a qualification shortcut."""

from __future__ import annotations

import http.client
import json
import ssl
import time
import uuid
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import state_root
from active_computeference.store import Store, digest, now


def _policy(fixture, seed, *, rows=None):
    from .oracles import authorization

    consumed = set()
    rows = [] if rows is None else rows
    nonce = "one-use-" + str(seed)
    for subject, action, key in (
        ("reader", "increment", "reader-" + str(seed)),
        ("writer", "read", "read-" + str(seed)),
        ("writer", "increment", nonce),
        ("writer", "increment", nonce),
    ):
        expected, commit = authorization(subject, action, key, consumed)
        observed = fixture.request("POST", "/authorize", {"action": action, "nonce": key}, subject=subject)
        if commit:
            consumed.add(key)
        rows.append(
            {
                "native": observed,
                "reference_http_status": expected,
                "equal": observed["http_status"] == expected,
            }
        )
    return rows


def _batch(profile, group, observations, started, completed, raw_sha, plan):
    from active_computeference.stack.events import ClockStamp, Event, TypedValue

    from .contracts import collector_identity, configuration, observation_mapping

    mapping, identity = observation_mapping(profile), collector_identity()
    run_id, events = str(uuid.uuid4()), []
    for index, row in enumerate(observations):
        value = row.get(mapping["field"])
        payload = (
            {}
            if value is None
            else {
                mapping["field"]: TypedValue(
                    mapping["value_kind"], value, mapping["width_bits"], mapping["units"]
                )
            }
        )
        events.append(
            Event(
                event_id=run_id + ":" + str(index),
                source=mapping["source"],
                destination=mapping["destination"],
                kind=mapping["event_kind"],
                transaction_id=run_id + ":trial:" + str(index),
                sequence=index,
                clock=ClockStamp("CLOCK_MONOTONIC/ns", str(time.monotonic_ns()), 1, "empirical"),
                payload=payload,
                outcome="missing" if value is None else "observed",
            ).to_dict()
        )
    config = configuration(profile)
    batch = {
        "schema_version": "active-computeference.native-trials.v1",
        "batch_id": str(uuid.uuid4()),
        "run_id": run_id,
        "target_id": "lima:active-computeference",
        "target_kind": "virtual",
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "workload_id": config["workload_id"],
        "workload_configuration_sha256": digest(config),
        "group": group,
        "protocol_sha256": digest(plan)
        if plan is not None
        else digest({"configuration": config, "mapping": mapping, "collector": identity}),
        "started_at": started,
        "completed_at": completed,
        "collector_id": identity["collector_id"],
        "collector_source_sha256": identity["collector_source_sha256"],
        "raw_artifacts": {"native_events": digest(events), "raw_native_collection": raw_sha},
        "expected_counts": {mapping["event_kind"]: 128},
        "trace_complete": len(observations) == 128,
        "events": events,
        "metadata": {
            "configuration": config,
            "mapping": mapping,
            "observation_instant": "post-drain collection; original native monotonic request brackets retained separately",
            "protocol_admission": "prespecified TrialPlan" if plan is not None else "exploratory only",
            "trial_plan": plan,
        },
    }
    from active_computeference.trial_evidence.contracts import EventBatch

    return EventBatch.model_validate(batch).model_dump()


def collect(profile, directory, run, group="fit", repetition=0, *, trial_plan=None):
    """Collect one fixed native layer and immutable raw closure under pre-admission."""
    from .contracts import (
        GROUP_SEEDS,
        collector_identity,
        configuration,
        observation_mapping,
        validate_trial_plan,
    )

    if (
        profile not in ("S09", "S10")
        or group not in ("fit", "validation", "heldout")
        or type(repetition) is not int
        or not 0 <= repetition <= 3
    ):
        raise ValueError("one declared service profile, phase and bounded repetition required")
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "native service experiments require the dedicated VM",
        }
    if repetition >= 2:
        return {
            "status": "unsupported",
            "executed": False,
            "reason": "two distinct frozen workloads per phase are implemented",
        }
    concrete = group + "-" + str(repetition + 1).zfill(2)
    plan = validate_trial_plan(profile, concrete, trial_plan) if trial_plan is not None else None
    from active_computeference.native.network_bootstrap import resolve_network_tools
    from active_computeference.provenance import source_identity

    from .fixture import launch
    from .tls import make_pki

    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    started, before, fixture, raw = now(), source_identity(), None, {}
    store = Store(state_root())
    try:
        tools = resolve_network_tools(development_legacy=plan is None)
        if profile == "S09":
            from .tls import collect as collect_tls

            raw = collect_tls(directory, run, group, count=128)
            for row in raw["observations"]:
                row["verify_code"] = (
                    0 if row["native_error"] is None else row["native_error"].get("verify_code")
                )
            fixture = launch(directory / "service", directory / "pki", tools=tools)
            raw["live_request_attempts"] = fixture.attempts
            raw["live_policy"] = []
            _policy(fixture, GROUP_SEEDS[concrete], rows=raw["live_policy"])
            native_negatives = raw["live_negative_client_credentials"] = []
            for subject in (None, "rogue"):
                row = {
                    "credential": "anonymous" if subject is None else "wrong-ca",
                    "attempt_id": str(uuid.uuid4()),
                    "response": None,
                    "native_rejection": None,
                    "transport_error": None,
                    "completed": False,
                }
                native_negatives.append(row)
                try:
                    row["response"] = fixture.request(
                        "POST",
                        "/authorize",
                        {"action": "increment", "nonce": "untrusted-" + str(subject)},
                        subject=subject,
                        secure=True,
                        attempt_id=row["attempt_id"],
                    )
                except (OSError, http.client.HTTPException) as error:
                    from .tls_evidence import error_record

                    # A client alert/transport failure is an observation only.
                    # Admission requires the independent correlated server log.
                    row["native_rejection" if isinstance(error, ssl.SSLError) else "transport_error"] = (
                        error_record(error)
                    )
                finally:
                    row["completed"] = True

        else:
            from .http import collect as collect_http

            raw["pki"] = make_pki(directory / "pki", run)
            fixture = launch(directory / "service", directory / "pki", tools=tools)
            raw["live_request_attempts"] = fixture.attempts
            raw.update(collect_http(fixture, directory, run, GROUP_SEEDS[concrete], tools=tools))
        raw["toolchain"] = tools
        raw["service"] = {"ready": fixture.ready, **fixture.finish()}
        if profile == "S09":
            from .tls_evidence import negative_client_evidence

            raw["negative_client_correlation"] = negative_client_evidence(raw)
            raw["native_measurement_complete"] = (
                raw["native_measurement_complete"] and raw["negative_client_correlation"]["passed"]
            )
        fixture = None
        if profile == "S10":
            from .http import assess_history

            raw["independent_history"] = assess_history(raw["service"]["events"])
        raw["raw_source_stable"] = before == source_identity()
        raw_sha = store.publish(raw)
        completed = now()
        status = (
            "completed"
            if raw.get("native_measurement_complete") and raw["raw_source_stable"]
            else "inconclusive"
        )
        result = {
            "status": status,
            "executed": True,
            "profile_id": profile,
            "group": concrete,
            "started_at": started,
            "completed_at": completed,
            "collector": collector_identity(),
            "configuration": configuration(profile),
            "mapping": observation_mapping(profile),
            "raw_native_artifact": raw_sha,
            "source_before": before,
            "source_after": source_identity(),
            "batch": _batch(profile, concrete, raw["observations"], started, completed, raw_sha, plan),
            "qualification": "not-inferred-from-collection",
            "retained_guest_directory": str(directory),
            "evidence_references": {
                "schema_version": "1.0.0",
                "artifacts": [{"sha256": raw_sha, "role": "native-service-and-independent-reference-output"}],
                "files": [],
            },
        }
        from active_computeference.campaigns.trace_controls import batch_controls

        controls = batch_controls(result["batch"], result["mapping"])
        controls_sha = store.publish(controls)
        result["trace_controls_artifact"] = controls_sha
        result["trace_controls_outcome"] = controls["outcome"]
        result["evidence_references"]["artifacts"].append(
            {"sha256": controls_sha, "role": "retained-native-trace-corruption-controls"}
        )
        # Retain the event body as a separately resolvable content-addressed child.
        store.publish(result["batch"]["events"])
        result["batch_sha256"] = digest(result["batch"])
    except Exception as error:
        if fixture is not None:
            raw["service"] = {"ready": fixture.ready, **fixture.finish()}
            fixture = None
        raw["failure"] = {"type": type(error).__name__, "message": str(error)}
        raw["failure_logs"] = {
            str(p.relative_to(directory)): p.read_text(errors="replace")[-262144:]
            for p in directory.rglob("*.log")
            if not p.is_symlink() and p.stat().st_size <= 1048576
        }
        raw["commands"] = {
            str(p.relative_to(directory)): json.loads(p.read_text())
            for p in directory.rglob("command-*.json")
        }
        raw_sha = store.publish(raw)
        result = {
            "status": "failed",
            "executed": True,
            "profile_id": profile,
            "group": concrete,
            "error": raw["failure"],
            "raw_native_artifact": raw_sha,
            "started_at": started,
            "completed_at": now(),
            "retained_guest_directory": str(directory),
            "evidence_references": {
                "schema_version": "1.0.0",
                "artifacts": [{"sha256": raw_sha, "role": "retained native service failure"}],
                "files": [],
            },
        }
    (directory / "collection-result.json").write_text(json.dumps(result, sort_keys=True))
    return result
