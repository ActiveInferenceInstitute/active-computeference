"""Pure admission of native operation facts to narrowly declared GNN trials.

These predicates classify individual measured operations, never layer verdicts.
Observer gaps remain missing even when an independent conformance check fails.
"""
from __future__ import annotations

import hashlib
import re

CONTEXTS = {
    'S04': ('unicast', 'broadcast', 'otherhost'),
    'S07': ('baseline', 'migration', 'loss', 'migration-loss'),
    'S08': ('warm', 'cold'), 'S12': ('warm', 'cold'),
    'S14': ('client', 'server'),
}


def quic_stream_observation(*, context, session_id, resource, request, body, reference,
                            observed_ns, deadline_ns, terminal_error=None, exact_completion_ns=None):
    """Admit only a server-observed, hence handshake-admitted, native stream."""
    admitted = request is not None
    outcome = None
    if admitted and body is not None and body != reference:
        outcome = 'byte_mismatch'
    elif admitted and body == reference and exact_completion_ns is not None and exact_completion_ns <= deadline_ns:
        outcome = 'exact_bytes'
    elif admitted and terminal_error in ('stream_reset', 'stream_error'):
        outcome = terminal_error
    elif admitted and observed_ns >= deadline_ns:
        outcome = 'stream_deadline'
    return {'model_context': context, 'session_id': session_id, 'resource': resource,
            'stream_id': request.get('stream_id') if admitted else None,
            'stream_result': outcome, 'classification_admitted': outcome is not None,
            'request_admission_monotonic_ns': request.get('monotonic_ns') if admitted else None,
            'deadline_monotonic_ns': str(deadline_ns) if admitted else None,
            'observation_monotonic_ns': str(observed_ns),
            'exact_byte_completion_monotonic_ns': str(exact_completion_ns) if exact_completion_ns is not None else None,
            'response_received_bytes': len(body) if body is not None else None,
            'reference_bytes': len(reference), 'native_body_hex': body.hex() if body is not None else None,
            'native_body_sha256': hashlib.sha256(body).hexdigest() if body is not None else None,
            'reference_sha256': hashlib.sha256(reference).hexdigest()}


def rocksdb_read_observation(row, reference, context):
    hit, miss = row['data_cache_hit_delta'], row['data_cache_miss_delta']
    valid = row.get('operation') == 'R' and row.get('status_code') == 0 and row.get('value_hex') == reference
    return {'model_context': context, 'data_cache_hit_delta': hit,
            'data_cache_miss_delta': miss, 'key': row['key'],
            'observed_value_hex': row['value_hex'], 'reference_value_sha256': hashlib.sha256(bytes.fromhex(reference)).hexdigest(),
            'native_status_code': row.get('status_code'), 'exact_version_valid': valid,
            'classification_admitted': valid and (hit, miss) in ((1, 0), (0, 1))}


def dns_freshness(stdout, *, observed_ns, origin_rows):
    """Independent A/IN TTL parser plus conservative monotonic lifetime bound."""
    answers = re.findall(r'^\S+\s+(\d+)\s+IN\s+A\s+(\S+)\s*$', stdout, re.MULTILINE)
    matching = [row for row in origin_rows if row.get('response_sent_monotonic_ns') is not None]
    if len(answers) != 1 or answers[0][1] != '127.0.0.1' or not matching:
        return {'freshness_admitted': False, 'answer_ttl_seconds': None, 'origin_age_ns': None}
    origin = matching[-1]
    age = observed_ns - int(origin['response_sent_monotonic_ns'])
    ttl = int(answers[0][0])
    # TTL0 cannot establish freshness across the client observation bracket.
    admitted = 0 <= age < origin['ttl_seconds'] * 1_000_000_000 and 0 < ttl <= origin['ttl_seconds']
    return {'freshness_admitted': admitted, 'answer_ttl_seconds': ttl, 'origin_age_ns': str(age),
            'origin_ttl_seconds': origin['ttl_seconds'], 'origin_response_monotonic_ns': origin['response_sent_monotonic_ns']}


def reconciliation_observation(row):
    """One actual desired-spec generation, observed through its stability window."""
    admitted = (row.get('observer_complete') is True and row.get('mutation_admitted') is True
                and type(row.get('desired_generation')) is int)
    samples = row.get('stability_observations', [])
    desired_generation = row.get('desired_generation')
    stable = type(desired_generation) is int and bool(samples) and all(
        sample.get('observed_generation', -1) >= desired_generation
        and sample.get('ready_replicas') == row['desired_replicas']
        and sample.get('updated_replicas') == row['desired_replicas']
        and sample.get('replicas') == row['desired_replicas']
        and sample.get('ready_uid') and sample['ready_uid'] != row['previous_uid']
        for sample in samples)
    stable = stable and int(samples[-1]['monotonic_ns']) - int(samples[0]['monotonic_ns']) >= row['stability_window_ns']
    stable = stable and int(samples[-1]['monotonic_ns']) <= int(row['deadline_monotonic_ns'])
    stable = stable and len({sample.get('ready_uid') for sample in samples}) == 1
    failure = 0 if stable and admitted else 1 if admitted and row.get('deadline_expired') is True else None
    return {'attempt': row['attempt'], 'reconciliation_failure': failure,
            'classification_admitted': failure is not None,
            'desired_generation': desired_generation, 'observed_generation': row.get('observed_generation'),
            'desired_replicas': row['desired_replicas'], 'deadline_expired': row.get('deadline_expired')}


def leader_epoch_observation(epoch, revision, *, expected_before, expected_after):
    """Classify exact timed leadership/progress facts, never a probe pass flag."""
    start, end, deadline = (int(epoch[key]) for key in ('fault_monotonic_ns','completed_monotonic_ns','deadline_monotonic_ns'))
    admitted = epoch.get('observer_complete') is True and deadline-start == 15_000_000_000 and end >= start
    new_leader = epoch.get('new_leader_id')
    progress = (admitted and new_leader is not None and new_leader != epoch.get('previous_leader_id')
                and type(revision) is int and revision > 0 and epoch.get('read_before_new_write') == expected_before
                and epoch.get('quorum_readback') == [expected_after]*2 and end <= deadline)
    outcome = 'quorum_progress' if progress else 'recovery_deadline' if admitted and end >= deadline else None
    return {'leader_epoch_result':outcome,'classification_admitted':outcome is not None,
            'epoch':epoch,'acknowledged_revision':revision}
