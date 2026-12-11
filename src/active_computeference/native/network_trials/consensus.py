"""Repeated fresh native quorum experiments with separate finite-history checks."""
from __future__ import annotations

import json
import time

from .semantics import leader_epoch_observation


def collect(path, run, *, seed, trials, workload=None):
    from active_computeference.native.distributed import probe_etcd
    from active_computeference.native.probes import ProbeUnavailable

    count = trials // 16
    experiments, observations = [], []
    for index in range(count):
        directory = path / f'cluster-{seed}-{index}'
        directory.mkdir()
        receipts = []

        def recorded(argv, **kwargs):
            receipt = run(argv, cwd=directory, **kwargs)
            receipts.append(receipt)
            (directory / f'command-{len(receipts)}.json').write_text(json.dumps(receipt, sort_keys=True))
            return receipt

        started = time.monotonic_ns()
        try:
            values = tuple(str(seed * 1000 + index * 3 + offset) for offset in (1,2,3))
            heartbeat = (workload or {}).get('etcd_heartbeat_ms',100)
            election = (workload or {}).get('etcd_election_ms',1000)
            raw = probe_etcd(directory, recorded, values=values, heartbeat_ms=heartbeat, election_ms=election,epoch_deadline_seconds=15)
            commands = [row for row in receipts if row.get('argv', [])[-3:] == ['put', 'gnn-register', values[-1]]]
            if len(commands) > 1:
                raise ValueError('duplicate native post-fault write receipt')
            command = commands[0] if commands else {}
            response = json.loads(command['stdout']) if command.get('returncode') == 0 else None
            revision = response.get('header', {}).get('revision') if response is not None else None
            # This count is derived from a retained native etcd API revision,
            # never from the finite-history oracle or probe assertions.
            epoch = raw['leader_loss_epoch']
            observations.append({'cluster_id': directory.name,
                                 **leader_epoch_observation(epoch,revision,expected_before=values[1],expected_after=values[2])})
            experiments.append({'cluster_id': directory.name, 'native': raw, 'commands': receipts,
                                'acknowledged_revision': revision, 'start_monotonic_ns': str(started),
                                'end_monotonic_ns': str(time.monotonic_ns())})
        except (ProbeUnavailable, ValueError, OSError, TimeoutError) as error:
            observations.append({'cluster_id': directory.name, 'leader_epoch_result':None,'classification_admitted': False})
            experiments.append({'cluster_id': directory.name, 'error': {'type': type(error).__name__, 'message': str(error)},
                                'commands': receipts, 'start_monotonic_ns': str(started), 'end_monotonic_ns': str(time.monotonic_ns()),
                                'native_process_receipt': (directory / 'etcd-process-receipt.json').read_text() if (directory / 'etcd-process-receipt.json').is_file() else None})
    result = {'observations': observations, 'experiments': experiments,
              'expected_primary_observations': count, 'primary_trace_complete': len(experiments) == count,
              'native_measurement_complete': len(experiments) == count and all('native' in row for row in experiments),
              'oracle_role': 'independent bounded exhaustive real-time read/write/CAS register history search for each fresh three-member native cluster',
              'dependence': 'each primary sample has a fresh three-member process/data set; all clusters still share VM/kernel/disk/software identities',
              'scope': 'acknowledged post-elected-leader-SIGKILL write, plus full retained finite history; process crash is not physical power loss'}
    (path / 'consensus-result.json').write_text(json.dumps(result, sort_keys=True))
    return result
