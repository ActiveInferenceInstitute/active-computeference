"""Guest-only modular network/database/telemetry observations and exact custody.

Completed collection means retained native data, never scientific qualification.
All profile/capability/reference/calibration adjudication remains separate.
"""
from __future__ import annotations

import json
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import state_root
from active_computeference.stack.events import ClockStamp, Event, TypedValue
from active_computeference.store import Store, digest

from .contracts import (
    GROUP_SEEDS,
    GROUP_WORKLOADS,
    S06_FRESH_TOPOLOGY_SEEDS,
    S06_TOPOLOGY_PARTITIONS,
    S06_TOPOLOGY_SCHEDULES,
    S06_V1_PRECISION_CONNECTIONS,
    S06_V1_PRECISION_SEEDS,
    S06_V2_REFUSAL,
    S06_V2_TOPOLOGY_SEEDS,
    admit,
    collector_identity,
    configuration,
    observation_mapping,
    qualification_transport_design,
    s06_v2_runtime_admitted,
)
from .contracts import (
    S06_TOPOLOGY_SEEDS as S06_TOPOLOGY_SEEDS,
)


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _event_batch(profile_id, group, measurements, started_at, completed_at, raw_artifact, trial_plan=None, declared_trials=128, *, trace_accounting=None, topology_run_id=None):
    mapping = observation_mapping(profile_id)
    events, run_id = [], topology_run_id if topology_run_id is not None else str(uuid.uuid4())
    for index, row in enumerate(measurements):
        value = row.get(mapping['field'])
        kind = mapping['value_kind']
        payload = {} if value is None else {mapping['field']: TypedValue(kind, value, mapping['width_bits'], mapping['units'])}
        if mapping.get('reference_field') is not None and row.get(mapping['reference_field']) is not None:
            payload[mapping['reference_field']] = TypedValue(kind, row[mapping['reference_field']], mapping['width_bits'], mapping['units'])
        if mapping.get('context_field'):
            context = row.get(mapping['context_field'])
            if context not in mapping['contexts']:
                raise ValueError('native row lacks its exact declared model context')
            payload[mapping['context_field']] = TypedValue('text', context)
        # This is a post-drain/recovery observation instant. It is explicitly
        # not backdated into the native transaction/span/frame creation window.
        observed = time.monotonic_ns()
        events.append(Event(event_id=f'{run_id}:{index}', source=mapping['source'],
                            destination=mapping['destination'], kind=mapping['event_kind'],
                            transaction_id=f'{run_id}:trial:{index}', sequence=index,
                            clock=ClockStamp('CLOCK_MONOTONIC/ns', str(observed), 1, 'empirical'),
                            payload=payload, outcome='observed' if value is not None and row.get('classification_admitted', True) else 'missing').to_dict())
    config, identity = configuration(profile_id, declared_trials), collector_identity()
    accounting = trace_accounting or {'expected_count': declared_trials, 'complete': False,
                                     'reason': 'native trace accounting was not supplied'}
    batch = {'schema_version': 'active-computeference.native-trials.v1', 'batch_id': str(uuid.uuid4()),
            'run_id': run_id, 'target_id': 'lima:active-computeference', 'target_kind': 'virtual',
            'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'workload_id': config['workload_id'], 'workload_configuration_sha256': digest(config),
            'group': group, 'protocol_sha256': digest(trial_plan) if trial_plan is not None else digest({'mapping': mapping, 'configuration': config,
                                                      'group_seeds': GROUP_SEEDS, 'collector': identity}),
            'started_at': started_at, 'completed_at': completed_at, 'collector_id': identity['collector_id'],
            'collector_source_sha256': identity['collector_source_sha256'],
            'raw_artifacts': {'native_events': digest(events), 'raw_native_collection': raw_artifact},
            'expected_counts': {mapping['event_kind']: accounting['expected_count']},
            'trace_complete': accounting['complete'] is True and len(measurements) == accounting['expected_count'],
            'events': events, 'metadata': {'observation_instant': 'post-drain collection, not original operation time',
                                         'configuration': config, 'mapping': mapping,
                                         'protocol_admission': 'prespecified TrialPlan' if trial_plan is not None else 'collector protocol only; a separately prespecified TrialPlan is required for calibration',
                                         'trial_plan': trial_plan, 'trace_accounting': accounting}}
    from active_computeference.trial_evidence.contracts import EventBatch
    return EventBatch.model_validate(batch).model_dump()


def run_network_trials(profile_id, *, group='fit-01', trials=128, trial_plan=None):
    """Run one fixed profile/group inside the dedicated guest and retain raw data."""
    admit(profile_id, group, trials)
    dispatch = None
    if group in S06_V2_TOPOLOGY_SEEDS:
        from . import s06_dispatch

        dispatch = s06_dispatch.require_group(group)
    if not is_guest():
        return {'status': 'unavailable', 'executed': False, 'host_empirical_execution': False,
                'reason': 'native network trials require the admitted dedicated Linux VM'}
    if group in S06_FRESH_TOPOLOGY_SEEDS and trial_plan is None:
        raise ValueError('prospective S06 topology groups require their frozen calibration plan')
    if trial_plan is not None:
        trial_plan = validate_trial_plan(profile_id, group, trials, trial_plan)
    from active_computeference.provenance import source_identity
    from active_computeference.stack.harness import run_bounded, target_fingerprint

    started_at, before = _utc(), source_identity()
    if dispatch is not None:
        s06_dispatch.consume(dispatch, trial_plan, before["sha256"])
    path = Path(tempfile.mkdtemp(prefix='network-' + profile_id + '-', dir=_scratch_root()))
    store, result = Store(state_root()), None
    try:
        from active_computeference.native.network_bootstrap import resolve_network_tools
        toolset = resolve_network_tools(development_legacy=trial_plan is None)
        tool_manifest_artifact = store.publish(toolset['manifest']) if 'manifest' in toolset else None
        tool_identity = {key:value for key,value in toolset.items() if key != 'manifest'}
        if profile_id == 'S16':
            from .orchestration import collect
            raw = collect(path, run_bounded, group=group)
        elif profile_id == 'S07':
            from .quic_recovery import collect
            raw = collect(path, run_bounded, seed=GROUP_SEEDS[group], trials=trials, workload=GROUP_WORKLOADS[group])
        elif profile_id == 'S11':
            from .postgresql import collect
            raw = collect(path, run_bounded, seed=GROUP_SEEDS[group], trials=trials, workload=GROUP_WORKLOADS[group])
        elif profile_id == 'S12':
            from .rocksdb import collect
            raw = collect(path, run_bounded, seed=GROUP_SEEDS[group], trials=trials, workload=GROUP_WORKLOADS[group], toolset=toolset)
        elif profile_id == 'S14':
            from .telemetry import collect
            raw = collect(path, run_bounded, seed=GROUP_SEEDS[group], trials=trials, workload=GROUP_WORKLOADS[group])
        elif profile_id in ('S04', 'S05', 'S06'):
            from .fixed_network import collect
            raw = collect(profile_id, group, run_bounded, path)
        elif profile_id == 'S13':
            from .consensus import collect
            raw = collect(path, run_bounded, seed=GROUP_SEEDS[group], trials=trials, workload=GROUP_WORKLOADS[group])
        else:
            from .naming_time import collect
            raw = collect(path, run_bounded, seed=GROUP_SEEDS[group], trials=trials, workload=GROUP_WORKLOADS[group], toolset=toolset)
        raw_key = store.publish(raw)
        from .conformance import assess_native
        capability_witnesses = assess_native(profile_id, raw)
        completed = _utc()
        result = {'status': 'completed' if raw.get('native_measurement_complete', True) else 'failed', 'executed': True, 'profile_id': profile_id, 'group': group,
                  'collector': collector_identity(), 'configuration': configuration(profile_id, trials),
                  'raw_native_artifact': raw_key, 'native_target': target_fingerprint(),
                  'native_capability_witnesses':capability_witnesses,
                  'native_toolset':tool_identity,'native_tool_manifest_artifact':tool_manifest_artifact,
                  'started_at': started_at, 'completed_at': completed, 'source_before': before,
                  'source_after': source_identity(), 'retained_storage': str(path),
                  'qualification': 'not-inferred-from-collection', 'probe_verdicts_used_as_observations': False,
                  'evidence_references': {'schema_version': '1.0.0', 'artifacts': [{'sha256': raw_key, 'role': 'complete native collection and independent reference output'}], 'files': []}}
        if tool_manifest_artifact is not None:
            result['evidence_references']['artifacts'].append({'sha256':tool_manifest_artifact,'role':'admitted immutable native tool build manifest'})
        after_toolset = resolve_network_tools(development_legacy=trial_plan is None)
        if {key:value for key,value in after_toolset.items() if key != 'manifest'} != tool_identity:
            result['status'] = 'inconclusive'
            result['reason'] = 'native toolset identity changed during collection'
        if profile_id in ('S04', 'S05', 'S06', 'S07', 'S08', 'S11', 'S12', 'S13', 'S14', 'S16') and raw.get('observations') is not None:
            topology_run_id = None
            if profile_id == 'S06' and group in S06_FRESH_TOPOLOGY_SEEDS:
                from .fixed_network import fresh_topology_identity

                topology_run_id = fresh_topology_identity(raw, group)
            result['mapping'] = observation_mapping(profile_id)
            result['batch'] = _event_batch(profile_id, group, raw['observations'], started_at, completed, raw_key, trial_plan, trials,
                                           trace_accounting=native_trace_accounting(profile_id, group, trials, raw),
                                           topology_run_id=topology_run_id)
            result['batch_sha256'] = digest(result['batch'])
        if result['source_before'] != result['source_after']:
            result['status'] = 'inconclusive'
            result['reason'] = 'source changed during collection'
        return result
    except Exception as error:
        from active_computeference.native.probes import ProbeUnavailable
        result = {'status': 'unavailable' if isinstance(error, ProbeUnavailable) else 'failed',
                  'executed': True, 'profile_id': profile_id, 'group': group,
                  'error': {'type': type(error).__name__, 'message': str(error)[:2048]},
                  'retained_failure': str(path), 'started_at': started_at, 'completed_at': _utc(),
                  'source_before': before, 'source_after': source_identity()}
        failure_files = {}
        for name in ('postgresql-result.json', 'dnsmasq.stderr', 'dnsmasq.log', 'dns-origin-ledger.json', 'chronyd.log', 'fixed-action-command.json', 'container-action-receipt.json'):
            file = path / name
            if file.is_file() and not file.is_symlink() and file.stat().st_size <= 1048576:
                failure_files[name] = {'text': file.read_text(errors='replace')}
        for file in sorted([*path.glob('rocksdb-command-*.json'), *path.glob('naming-command-*.json')])[:256]:
            if not file.is_symlink() and file.stat().st_size <= 1048576:
                failure_files[file.name] = {'text': file.read_text(errors='replace')}
        key = store.publish(failure_files)
        result['evidence_references'] = {'schema_version': '1.0.0', 'artifacts': [{'sha256': key, 'role': 'native failed-run diagnostics'}], 'files': []}
        return result
    finally:
        if result is not None:
            with (path / 'collection-result.json').open('x') as stream:
                json.dump(result, stream, sort_keys=True, allow_nan=False)


def _scratch_root():
    path = state_root() / 'network-trials'
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def native_trace_accounting(profile_id, group, trials, raw):
    """Tie completeness to the emitted native schedule and drained receipts."""
    observed = raw.get('observations', [])
    if profile_id == 'S04':
        expected = 3 * GROUP_WORKLOADS[group]['frames']
        complete = raw.get('frame_reference', {}).get('emitted_count') == expected
        complete = complete and [row.get('sequence') for row in observed] == list(range(expected))
        complete = complete and raw.get('frame_reference', {}).get('observer_complete') is True
    elif profile_id == 'S07':
        expected = 4*trials
        cases = raw.get('cases', [])
        complete = len(cases) == 4 and all(len(case.get('received',[])) == trials for case in cases)
        complete = complete and all(len({row.get('resource') for row in case['received']}) == trials for case in cases)
    elif profile_id == 'S11':
        expected = trials
        complete = [row.get('attempt') for row in observed] == list(range(expected))
    elif profile_id == 'S12':
        expected = 2*trials
        complete = len(raw.get('schedule', [])) == expected and [row.get('index') for row in raw.get('native_reads', [])] == list(range(expected))
    elif profile_id == 'S14':
        expected = 2*trials
        identities = raw.get('created_span_ids', [])
        complete = raw.get('drain_complete') is True and len(identities) == expected and len(set(identities)) == expected
        complete = complete and [row.get('span_id') for row in observed] == identities
    elif profile_id == 'S08':
        expected = 2*trials
        complete = len(raw.get('queries', [])) == expected and all(row.get('dig', {}).get('returncode') == 0 for row in raw.get('queries', []))
    elif profile_id == 'S06' and (design := qualification_transport_design(group)) is not None:
        losses = [block['loss_percent'] for block in design['blocks'] for _ in range(block['connections'])]
        expected = len(losses)
        complete = (raw.get('primary_trace_complete') is True
                    and [row.get('attempt') for row in observed] == list(range(expected))
                    and [row.get('loss_percent') for row in observed] == losses)
    elif profile_id in ('S05', 'S06', 'S13', 'S16'):
        expected = raw.get('expected_primary_observations', trials)
        complete = raw.get('primary_trace_complete') is True
    else:
        expected, complete = trials, False
    from .semantics import CONTEXTS
    contexts = CONTEXTS.get(profile_id,())
    context_counts = {context:sum(row.get('model_context') == context for row in observed) for context in contexts}
    per_context = GROUP_WORKLOADS[group]['frames'] if profile_id == 'S04' else trials
    if contexts:
        complete = complete and all(count == per_context for count in context_counts.values())
    return {'expected_count': expected, 'observed_count': len(observed), 'complete': bool(complete) and len(observed) == expected,
            'context_counts':context_counts,'requested_trials_per_context':per_context if contexts else None,
            'accounting_role': 'emitted native identities and drained operation receipts; unavailable responses remain missing',
            'shared_dependence': 'one native process/topology/cluster per group; events are not independent machine replicates'}


def _prospective_transport_partitions(trial_plan):
    """Return the one complete preregistered S06 topology schedule named by a plan.

    Schedules are recognized only whole; any mixture, subset or reordering is refused.
    Hierarchical v2 remains subject to its dedicated controller and runtime admission.
    """
    groups = {phase: tuple(trial_plan.get(f'{phase}_groups', ())) for phase in S06_TOPOLOGY_PARTITIONS}
    if not any(name in S06_FRESH_TOPOLOGY_SEEDS for names in groups.values() for name in names):
        return None
    if not any(groups == schedule for schedule in S06_TOPOLOGY_SCHEDULES.values()):
        raise ValueError('prospective S06 partitions must match one complete fixed disjoint topology schedule')
    if any(name in S06_V2_TOPOLOGY_SEEDS for names in groups.values() for name in names) \
            and not s06_v2_runtime_admitted():
        raise ValueError(S06_V2_REFUSAL)
    return groups


def scheduled_native_group(profile_id, phase, repetition, trial_plan=None):
    """Resolve a group from exactly one admitted prospective or legacy schedule."""
    phase_names = {'fit':'fit', 'validation':'validation', 'heldout':'test'}
    if phase not in phase_names or type(repetition) is not int or repetition < 0:
        raise ValueError('one common campaign phase and bounded repetition required')
    prospective = _prospective_transport_partitions(trial_plan) if profile_id == 'S06' and trial_plan else None
    if prospective is not None:
        labels = prospective[phase_names[phase]]
        if repetition >= len(labels):
            raise ValueError('prospective S06 repetition is outside the prespecified topology schedule')
        return labels[repetition], S06_FRESH_TOPOLOGY_SEEDS[labels[repetition]]
    if repetition > 3:
        raise ValueError('one common campaign phase and bounded repetition required')
    if repetition >= 2:
        return None
    concrete = f'{phase}-{repetition + 1:02d}'
    if trial_plan is not None:
        candidate = 'qual-' + concrete
        if candidate in trial_plan.get(f'{phase_names[phase]}_groups', ()):
            concrete = candidate
    return concrete, GROUP_SEEDS[concrete]


def collect(profile_id, directory, run, group='fit', repetition=0, *, trial_plan=None):
    """Adapter for the common fixed layer collector with explicit phase mapping."""
    if profile_id in ('S09', 'S10'):
        from active_computeference.native.service_trials import collect as collect_service
        return collect_service(profile_id, directory, run, group, repetition, trial_plan=trial_plan)
    scheduled = scheduled_native_group(profile_id, group, repetition, trial_plan)
    if scheduled is None:
        return {'status': 'unsupported', 'executed': False,
                'reason': 'only two distinct prespecified workloads per phase are implemented'}
    concrete, seed = scheduled
    result = run_network_trials(profile_id, group=concrete, trials=128, trial_plan=trial_plan)
    result['common_campaign_group_mapping'] = {'phase': group, 'repetition': repetition,
                                               'native_group': concrete, 'seed': seed}
    with (directory / 'network-collection-reference.json').open('x') as stream:
        json.dump(result, stream, sort_keys=True, allow_nan=False)
    return result


def validate_trial_plan(profile_id, group, trials, trial_plan):
    """Admit the exact calibration contract before any native operation starts."""
    from active_computeference.campaigns.query_models import load_empirical_model
    from active_computeference.trial_evidence.contracts import TrialPlan, instant, mapping_identity

    plan = TrialPlan.model_validate(trial_plan)
    if profile_id == 'S06':
        prospective = _prospective_transport_partitions(plan.model_dump())
        if group in S06_FRESH_TOPOLOGY_SEEDS and (
                prospective is None or not any(group in names for names in prospective.values())):
            raise ValueError('prospective S06 group requires all fixed topology partitions of its own schedule')
        if (group in S06_V1_PRECISION_SEEDS
                and plan.minimum_observed_per_group != S06_V1_PRECISION_CONNECTIONS):
            raise ValueError('S06 precision plan requires the prespecified observed connection count')
    mapping = observation_mapping(profile_id)
    identity = collector_identity()
    model = load_empirical_model(profile_id)
    exact = {'mapping_sha256': mapping_identity(mapping), 'collector_id': identity['collector_id'],
             'collector_source_sha256': identity['collector_source_sha256'],
             'workload_id': configuration(profile_id, trials)['workload_id'],
             'workload_configuration_sha256': digest(configuration(profile_id, trials)),
             'target_id': 'lima:active-computeference', 'target_kind': 'virtual',
             'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
             'model_semantic_sha256': model['semantic_sha256']}
    if any(getattr(plan, key) != expected for key, expected in exact.items()):
        raise ValueError('calibration plan differs from exact native collector/model/configuration/target admission')
    if group not in plan.fit_groups + plan.validation_groups + plan.test_groups or instant(plan.admitted_at) > instant(_utc()):
        raise ValueError('native group is outside the admitted plan or collection precedes admission')
    return plan.model_dump()
