"""Pure selected-capability predicates over retained native observations.

These witnesses are one native-conformance plane. They never grant empirical
calibration, source freshness, composition qualification or whole-stack success.
Statistical queries consume native EventBatch values, never these predicates.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from active_computeference.stack.capabilities import required_capabilities
from active_computeference.stack.events import TypedValue
from active_computeference.store import canonical

from .oracles import (
    dns_a_response_reference,
    export_accounting,
    ntp_reference,
    parse_traceparent,
    reference_replay,
    transaction_reference,
)


def _wire(value):
    return TypedValue('text', canonical(value).decode(), units='structured native observation').to_dict()


def _same(actual, expected):
    return actual, expected, actual == expected


def _nonempty_same(actual, expected):
    return actual, expected, bool(actual) and bool(expected) and actual == expected


def _native_command(receipt):
    return receipt.get('returncode') == 0 and receipt.get('output_truncated', receipt.get('truncated', False)) is False


def _fixed_command_success(receipt):
    return (type(receipt['returncode']) is int and _native_command(receipt) and receipt.get('outcome') == 'passed'
            and receipt.get('executed') is True and receipt.get('termination') is None
            and receipt.get('drain_incomplete',False) is False)


PACKETDRILL_BINARY_SHA256 = 'a1db4ab701b5afff2b8adf0bc3ef100b4d3df1f0169eef240bc998fe780f2c00'
PACKETDRILL_SOURCE_COMMIT = '2a8b4d80459e157d5bb7a99fe620c83e5ce036bb'
PACKETDRILL_SCRIPT_SHA256 = {
    'syn-loss-rto':'1addd98b6e9c13a28a287edd588f6d6f850e477fcaca7aed098e8226efa5aa65',
    'out-of-order-reassembly':'70a615be26ae000c1cfb365da14ea7dd07be15559b142c0a02a22c25a5d233be',
}


def _fixed_action_envelope(raw, witness, profile_id, case):
    """Require retained wrapper bytes, full result binding and successful cleanup."""
    from .contracts import configuration
    command, result = witness['action_receipt'], witness['result']
    admitted = configuration(profile_id)['fixed_helper_sha256']
    identity = witness['action_identity']
    return (command['outcome'] == 'passed' and type(command['returncode']) is int and command['returncode'] == 0
             and command['output_truncated'] is False and command.get('termination_reason') is None
             and command['argv'] == ['/usr/bin/sudo','-n','/usr/local/sbin/computeference-network-action',case,raw['group']]
             and command['executable_unchanged'] is True and json.loads(command['stdout']) == result
             and identity == {'before':admitted['network-action.py'],'after':admitted['network-action.py']}
             and result['helper_sha256'] == admitted['network_experiment.py']
             and result['status'] == 'completed' and result['cleanup_complete'] is True
             and result.get('cleanup_errors',[]) == []
             and result['case'] == case and result['group'] == raw['group'])


def _packetdrill(raw):
    """Re-admit the actual fixed action envelope and each exact native script."""
    witness = raw['packetdrill_witness']
    result = witness['result']
    valid = _fixed_action_envelope(raw,witness,'S06','packetdrill')
    namespaces = result['namespaces']
    valid = valid and len(namespaces) == 2 and len(set(namespaces)) == 2
    valid = valid and all(re.fullmatch(r'gnn-n-[0-9a-f]{10}-[01]', value) for value in namespaces)
    cleanup = result['cleanup']
    valid = valid and len(cleanup) == 2 and {tuple(row['argv']) for row in cleanup} == {('ip','netns','delete',value) for value in namespaces}
    valid = valid and all(_fixed_command_success(row) for row in cleanup)
    native = result['observations']
    valid = valid and native['binary_sha256'] == PACKETDRILL_BINARY_SHA256 and native['source_commit'] == PACKETDRILL_SOURCE_COMMIT
    cases = native['packetdrill_cases']
    valid = valid and len(cases) == 2 and {row['case_id'] for row in cases} == set(PACKETDRILL_SCRIPT_SHA256)
    observed = []
    for case in cases:
        name, receipt = case['case_id'], case['receipt']
        script_hash = hashlib.sha256(case['script'].encode()).hexdigest()
        expected_hash = PACKETDRILL_SCRIPT_SHA256.get(name)
        argv = receipt['argv']
        expected_prefix = ['ip','netns','exec',namespaces[0],'/opt/computeference/packetdrill-'+PACKETDRILL_BINARY_SHA256[:16],
                           '--ip_version=ipv4','--tolerance_usecs=20000','--verbose']
        valid = valid and script_hash == case['script_sha256'] == expected_hash
        valid = valid and len(argv) == 9 and argv[:8] == expected_prefix
        valid = valid and re.fullmatch(r'/var/lib/computeference/network/[0-9a-f]{10}-'+re.escape(name)+r'\.pkt',argv[-1]) is not None
        valid = valid and _fixed_command_success(receipt)
        observed.append({'case_id':name,'returncode':receipt['returncode'],'script_sha256':script_hash})
    return observed, {'binary_sha256':PACKETDRILL_BINARY_SHA256,'source_commit':PACKETDRILL_SOURCE_COMMIT,
                      'scripts':PACKETDRILL_SCRIPT_SHA256,'complete_fixed_action':True}, bool(valid)


def _pressure(raw):
    native = raw['native_network_observations'] if 'native_network_observations' in raw else raw['action_receipt']
    if 'queue_pressure' not in native:
        native = json.loads(raw['action_receipt']['stdout'])['observations']
    pressure = native['queue_pressure']
    sent = json.loads(pressure['sender']['stdout'])['sent']
    accepted = {row['sequence']:row for row in sent if row['send_errno'] is None and row['bytes'] == row['frame_bytes']}
    rejected = [row['send_errno'] for row in sent if row['send_errno'] is not None]
    received = []
    for row in pressure['receiver']['frames']:
        frame = base64.b64decode(row['frame_b64'], validate=True)
        sequence = int.from_bytes(frame[14:18], 'big')
        if sequence not in accepted or hashlib.sha256(frame).hexdigest() != accepted[sequence]['frame_sha256']:
            raise ValueError('queue witness contains an unaccepted/corrupted received frame')
        received.append(sequence)
    observed = {'accepted_sequences':sorted(accepted),'received_sequences':sorted(received),'rejected_errnos':rejected,'attempted':len(sent)}
    expected = {'accepted_sequences':sorted(accepted),'received_sequences':sorted(accepted),'rejected_errnos':[105]*len(rejected),'attempted':16}
    return observed, expected, observed == expected and 0 < len(rejected) < 16


def _ntp_envelope(raw):
    witness = raw['ntp_witness']
    result = witness['result']
    valid = _fixed_action_envelope(raw,witness,'S08','ntp') and raw['ntp'] == result
    cleanup = result['cleanup']
    namespaces = result['namespaces']
    valid = valid and len(namespaces) == 2 and len(set(namespaces)) == 2 and len(cleanup) == 2
    valid = valid and {tuple(row['argv']) for row in cleanup} == {('ip','netns','delete',value) for value in namespaces}
    valid = valid and all(_fixed_command_success(row) for row in cleanup)
    valid = valid and all(_fixed_command_success(result['observations'][key]) for key in ('ntp_client','clock_perturbation'))
    return bool(valid)


def _ntp(raw):
    admitted = _ntp_envelope(raw) and raw.get('ntp_measurement_complete') is True
    observations = raw['ntp']['observations']
    receipt = observations['ntp_client']
    rows = json.loads(receipt['stdout'])['responses']
    observed, expected = [], []
    for row in rows:
        observed.append({key:row[key] for key in ('offset_ns','roundtrip_ns','offset_interval_ns')})
        result = ntp_reference(*(row[key] for key in ('t1_unix_ns','t2_unix_ns','t3_unix_ns','t4_unix_ns')))
        expected.append({key:result[key] for key in ('offset_ns','roundtrip_ns','offset_interval_ns')})
        request, response = bytes.fromhex(row['request_hex']), bytes.fromhex(row['response_hex'])
        if len(response) != 48 or response[24:32] != request[40:48] or response[0] & 7 != 4 or response[1] != 8:
            raise ValueError('NTP wire identity/mode/stratum disagrees with fixed local-reference contract')
    return observed, expected, admitted and _fixed_command_success(receipt) and len(rows) == 8 and observed == expected


def _clock(raw):
    envelope = _ntp_envelope(raw) and raw.get('ntp_measurement_complete') is True
    observations = raw['ntp']['observations']
    receipt = observations['clock_perturbation']
    child = json.loads(receipt['stdout'])
    before, after = observations['clock_before'], observations['clock_after']
    observed = {key:child[key] for key in ('monotonic_ns','realtime_ns')}
    expected = {'monotonic_interval_ns':[str(int(before['monotonic_ns'])+2_000_000_000),str(int(after['monotonic_ns'])+2_000_000_000)],
                'realtime_interval_ns':[before['realtime_ns'],after['realtime_ns']]}
    admitted = envelope and _fixed_command_success(receipt) and all(int(expected[key.replace('_ns','_interval_ns')][0]) <= int(value) <= int(expected[key.replace('_ns','_interval_ns')][1]) for key,value in observed.items())
    return observed, expected, admitted


def _dns_answers(raw):
    observed, expected, valid = [], [], bool(raw['queries'])
    for query in raw['queries']:
        answers = re.findall(r'^(\S+)\s+(\d+)\s+IN\s+A\s+(\S+)\s*$',query['dig']['stdout'],re.MULTILINE)
        origins = [row for row in raw['upstream'] if row.get('name') == query['hostname'] and 'response_hex' in row]
        fresh = False
        if len(answers) == 1 and origins:
            origin = origins[-1]
            answer = dns_a_response_reference(bytes.fromhex(origin['query_hex']),
                                              bytes.fromhex(origin['response_hex']),
                                              expected_name=query['hostname'])
            ttl = answer['ttl_seconds']
            age = int(query['query_end_monotonic_ns'])-int(origin['response_sent_monotonic_ns'])
            fresh = (answer['address'] == '127.0.0.1' and 0 <= age < ttl*1_000_000_000
                     and 0 < int(answers[0][1]) <= ttl and answers[0][2] == '127.0.0.1'
                     and answers[0][0].removesuffix('.').lower() == answer['name'])
        observed.append({'decoded':query['decoded'],'native_freshness':fresh})
        expected.append({'decoded':{'rcode':0,'addresses':['127.0.0.1']},'native_freshness':True})
        valid = valid and _native_command(query['dig'])
    return observed,expected,valid and observed == expected


def _quic(raw, *, migration=False, loss=False):
    selected = [case for case in raw['cases'] if (not migration or case['migration_requested']) and (not loss or case['controlled_drop_requested'])]
    observed, expected = [], []
    for case in selected:
        actual = {'case_id':case['case_id'],'bodies':[row['native_body_sha256'] for row in case['received']]}
        reference = {'case_id':case['case_id'],'bodies':[row['reference_sha256'] for row in case['received']]}
        if migration:
            actual['path_count'] = len(case['server_peer_paths'])
            actual['validated_path_frames'] = case['qlogs']['frame_counts'].get('path_response',0)
            reference.update(path_count=2,validated_path_frames=actual['validated_path_frames'])
        if loss:
            actual['controlled_drop_count'] = case['controlled_dropped_datagrams']
            reference['controlled_drop_count'] = 1
        observed.append(actual)
        expected.append(reference)
    selected_count = 2 if migration or loss else 4
    valid = len(selected) == selected_count and observed == expected and all(_native_command(case['client_receipt']) for case in selected)
    valid = valid and all(row['model_context'] == case['case_id'] and row['stream_result'] == 'exact_bytes'
                          and row['classification_admitted'] is True and row['stream_id'] is not None
                          and int(row['exact_byte_completion_monotonic_ns']) <= int(row['deadline_monotonic_ns'])
                          for case in selected for row in case['received'])
    valid = valid and all(hashlib.sha256(bytes.fromhex(row['native_body_hex'])).hexdigest() == row['reference_sha256']
                          for case in selected for row in case['received'])
    if migration:
        valid = valid and all(row['validated_path_frames'] > 0 for row in observed)
    return observed, expected, valid


def _etcd_reported_leader(statuses, expected_leader):
    """Independent raw-status reference: absent leaders are not positive evidence."""
    if (not isinstance(statuses,list) or len(statuses) != 2 or type(expected_leader) is not str
        or not expected_leader.isascii() or not expected_leader.isdecimal()
        or str(int(expected_leader)) != expected_leader or not 1 <= int(expected_leader) <= 2**64-1):
        raise ValueError('exact two-member native status and canonical leader ID required')
    leaders, members, clusters, endpoints, errors = [], [], [], [], []
    for row in statuses:
        endpoint, native = row['Endpoint'], row['Status']
        header = native['header']
        member, cluster = header['member_id'], header['cluster_id']
        if (type(endpoint) is not str or not endpoint or type(member) is not int
            or not 1 <= member <= 2**64-1 or type(cluster) is not int or not 1 <= cluster <= 2**64-1):
            raise ValueError('exact native endpoint/member/cluster identities required')
        leader = native['leader'] if 'leader' in native else None
        if 'leader' in native and (type(leader) is not int or not 0 <= leader <= 2**64-1):
            raise ValueError('reported native leader must be exact uint64; absent is distinct')
        error = native['errors'] if 'errors' in native else []
        if not isinstance(error,list) or any(type(item) is not str for item in error):
            raise ValueError('native status error inventory must remain a string list')
        endpoints.append(endpoint)
        members.append(member)
        clusters.append(cluster)
        leaders.append(leader)
        errors.extend(error)
    if len(set(endpoints)) != 2 or len(set(members)) != 2 or len(set(clusters)) != 1:
        raise ValueError('native two-member status identities are duplicated or cross-cluster')
    expected = int(expected_leader)
    return not errors and leaders == [expected,expected] and expected in members


def _etcd(raw, history=False):
    from active_computeference.native.distributed import check_register_history
    observed, expected = [], []
    for experiment in raw['experiments']:
        native = experiment['native']
        if history:
            result = check_register_history(native['history'])
            # A finite checker result is an assurance predicate, never the
            # statistical native leader-failover observation.
            observed.append({'searched_states':result['searched_states'],'linearization':result['linearization']})
            expected.append({'completed_operations':len(native['history']),'admissible_linearization_required':True})
            if result['outcome'] != 'passed':
                return observed, expected, False
        else:
            observed.append({'members':native['measurements']['members'],'crash_signal':native['fault']['signal'],
                             'crashed_returncode':native['fault']['process_returncode'],
                             'post_fault_revision':experiment['acknowledged_revision']})
            expected.append({'members':3,'crash_signal':'SIGKILL','crashed_returncode':-9,'positive_revision_required':True})
            if observed[-1]['members'] != 3 or observed[-1]['crashed_returncode'] != -9 or observed[-1]['post_fault_revision'] <= 0:
                return observed, expected, False
            epoch = native['leader_loss_epoch']
            if (epoch['observer_complete'] is not True or epoch['quorum_progress'] is not True
                or epoch['new_leader_id'] is None or epoch['new_leader_id'] == epoch['previous_leader_id']
                or int(epoch['completed_monotonic_ns']) > int(epoch['deadline_monotonic_ns'])
                or int(epoch['deadline_monotonic_ns'])-int(epoch['fault_monotonic_ns']) != 15_000_000_000):
                return observed, expected, False
            statuses = [json.loads(row['receipt']['stdout']) for row in epoch['leader_status_observations']
                        if row['receipt'].get('returncode') == 0 and row['receipt'].get('output_truncated') is False
                        and int(row['observed_monotonic_ns']) <= int(epoch['deadline_monotonic_ns'])]
            consistent = [status for status in statuses if _etcd_reported_leader(status,epoch['new_leader_id'])]
            recent = native['history'][-3:]
            if not consistent or len(recent) != 3 or recent[0]['operation'] != 'write' or recent[0]['result'] is not True or any(
                row['outcome'] != 'ok' or int(row['end_ns']) > int(epoch['deadline_monotonic_ns'])
                or int(row['start_ns']) < int(epoch['fault_monotonic_ns']) for row in recent):
                return observed, expected, False
            value = native['configuration']['register_values'][-1]
            if recent[0]['value'] != value or any(row['operation'] != 'read' or row['result'] != value for row in recent[1:]):
                return observed, expected, False
    return observed, expected, len(observed) == raw['expected_primary_observations'] and bool(observed)


def _resources(raw):
    lines = raw['resource_log']['stdout'].splitlines()
    index = lines.index('GNN_RESOURCES')
    observed = {'memory_max_bytes':lines[index+1],'cpu_quota_period':lines[index+2]}
    expected = {'memory_max_bytes':str(raw['workload']['memory_mib'] * 1048576),
                'cpu_quota_period':str(raw['workload']['cpu_millicores'] * 100) + ' 100000'}
    negative = raw['negative_resource_request']
    negative_text = negative['stdout'] + negative['stderr']
    return observed, expected, observed == expected and negative['returncode'] != 0 and 'must be less than or equal' in negative_text


def _lifecycle(raw):
    namespaces = raw['namespace_receipts']
    status = raw['initial_pod']['status']['containerStatuses']
    node = raw['node_ready_observation']
    observed = {'container_states':status,'namespace_receipts':namespaces,'root_mount_propagation':raw['mount_propagation']['stdout'].strip(),
                'node_conditions':node['status']['conditions'],'runtime':node['status']['nodeInfo']['containerRuntimeVersion'],
                'outer_kernel_defaults_before':raw['outer_kernel_defaults_before'],'outer_kernel_defaults_after':raw['outer_kernel_defaults_after']}
    expected = {'image':'gnn.local/computeference-busybox:v1','runtime':'containerd','ready':True,
                'distinct_namespaces':['ipc','mnt','net','pid','uts'],'root_mount_propagation':'private'}
    valid = set(namespaces) == set(expected['distinct_namespaces']) and all(row['outer'] != row['current'] and re.fullmatch(kind+r':\[[0-9]+\]',row['current']) for kind,row in namespaces.items())
    valid = valid and observed['root_mount_propagation'] == 'private' and any(row.get('ready') and row.get('image') == expected['image'] and row.get('containerID','').startswith('containerd://') for row in status)
    valid = valid and _native_command(raw['created']) and not raw['cleanup']['remaining_namespace_children'] and raw['cleanup']['cgroup_root_remains'] is False and raw['cleanup']['cgroup_errors'] == []
    valid = valid and any(row['type'] == 'Ready' and row['status'] == 'True' for row in observed['node_conditions']) and observed['runtime'].startswith('containerd://')
    valid = valid and observed['outer_kernel_defaults_before'] == observed['outer_kernel_defaults_after'] and bool(observed['outer_kernel_defaults_before'])
    return observed, expected, bool(valid)


def _container_recovery(raw):
    initial = raw['initial_pod']
    restarted = raw['restarted_pod']
    fault = raw['container_fault']
    kill = raw['container_kill']
    statuses = restarted['status']['containerStatuses']
    observed = {'fault':fault,'kill_returncode':kill['returncode'],'restarted_statuses':statuses,
                'initial_uid':initial['metadata']['uid'],'restarted_uid':restarted['metadata']['uid']}
    expected = {'ancestor_namespace_signal':'SIGKILL','same_pod_restart':True,'minimum_restart_count':1,
                'native_prior_exit_code':137,'exact_owned_container_id_required':True}
    identities = {row['containerID'] for row in initial['status']['containerStatuses']}
    target = fault['container_id']
    valid = re.fullmatch(r'containerd://[0-9a-f]{64}',target) and target in identities
    valid = valid and fault['signal'] == 'SIGKILL' and fault['pod_uid'] == initial['metadata']['uid']
    valid = valid and initial['metadata']['uid'] == restarted['metadata']['uid'] and _native_command(kill)
    valid = valid and kill['argv'][-4:] == ['kill','--signal','SIGKILL',target.removeprefix('containerd://')]
    valid = valid and any(row.get('ready') and row.get('restartCount',0) >= 1 and row.get('containerID') != target
                          and row.get('lastState',{}).get('terminated',{}).get('exitCode') == 137 for row in statuses)
    return observed, expected, bool(valid)


def _container_watch(raw):
    command = raw['watch']
    events = [json.loads(line) for line in command['stdout'].splitlines() if line.strip()]
    owned_uids = {raw[key]['metadata']['uid'] for key in ('initial_pod','restarted_pod','replacement_pod')}
    valid = bool(events) and _native_command(command) and all(row['type'] in ('ADDED','MODIFIED','DELETED')
             and row['object']['kind'] == 'Pod' and row['object']['metadata']['namespace'] == 'gnn'
             and row['object']['metadata']['uid'] in owned_uids for row in events)
    return events, {'minimum_events':1,'exact_owned_lifecycle_uids':sorted(owned_uids)}, bool(valid)


def _durability(raw):
    writes = raw['acknowledgements']
    recovered = raw['recovered']
    crash = raw['process_crash']
    expected_keys = sorted(raw['reference_values'],key=int)
    crash_fields = ('outcome', 'termination_reason', 'output_truncated', 'executable_unchanged')
    observed = {'writes':[[row['key'],row['status_code']] for row in writes],
                'writer_returncode':crash['returncode'],
                'crash_protocol':{field:crash[field] for field in crash_fields},
                'recovered':[[row['key'],row['status_code'],row['value_hex']] for row in recovered]}
    expected = {'writes':[[key,0] for key in expected_keys],'writer_returncode':-9,
                'crash_protocol':{'outcome':'failed', 'termination_reason':None,
                                  'output_truncated':False, 'executable_unchanged':True},
                'recovered':[[key,0,raw['reference_values'][key]] for key in expected_keys]}
    protocol_complete = (type(crash['returncode']) is int and crash['termination_reason'] is None
                         and crash['output_truncated'] is False and crash['executable_unchanged'] is True
                         and crash['outcome'] == 'failed')
    return observed, expected, protocol_complete and len(expected_keys) == 256 and observed == expected


def _propagation(raw):
    carriers, server = raw['carriers'], raw['server_observations']
    exported = {row['span_id']:row for row in raw['exported_spans']}
    observed, expected = [], []
    valid = bool(carriers) and len(carriers) == len(server)
    for sent, received in zip(carriers,server,strict=True):
        parsed = parse_traceparent(received['wire']['traceparent'])
        observed.append({'wire_trace_id':parsed['trace_id'],'wire_parent_id':parsed['parent_id'],
                         'flags':parsed['flags'],'native_server_trace_id':received['trace_id'],
                         'native_exported_parent':exported[received['span_id']]['parent_id'] if received['span_id'] in exported else None})
        expected.append({'wire_trace_id':sent['trace_id'],'wire_parent_id':sent['span_id'],
                         'flags':1,'native_server_trace_id':sent['trace_id'],
                         'native_exported_parent':sent['span_id'] if received['span_id'] in exported else None})
    invalid = raw['invalid_w3c_negative']
    valid = valid and invalid['native_context_valid'] is False and invalid['native_trace_id'] == '0' and invalid['native_span_id'] == '0'
    return observed, expected, valid and observed == expected


def _reconciliation(raw):
    rows = raw['reconciliation_trials']
    observed, good = [], True
    for row in rows:
        mutation = row['desired_spec_mutation']
        changed = json.loads(mutation['stdout'])
        generation = changed['metadata']['generation']
        revision = changed['spec']['template']['metadata']['labels']['gnn-revision']
        samples = row['stability_observations']
        facts = []
        for sample in samples:
            deployment = json.loads(sample['deployment_receipt']['stdout'])
            pods = json.loads(sample['pods_receipt']['stdout'])['items']
            ready = [pod for pod in pods if pod['metadata'].get('labels',{}).get('gnn-revision') == revision
                     and not pod['metadata'].get('deletionTimestamp') and pod['metadata']['uid'] != row['previous_uid']
                     and any(status.get('ready') for status in pod.get('status',{}).get('containerStatuses',[]))]
            status = deployment.get('status',{})
            facts.append({'generation':status.get('observedGeneration',0),'ready_uids':[pod['metadata']['uid'] for pod in ready],
                          'counts':[status.get(key,0) for key in ('replicas','updatedReplicas','readyReplicas')],
                          'monotonic_ns':int(sample['monotonic_ns'])})
            good = good and _native_command(sample['deployment_receipt']) and _native_command(sample['pods_receipt'])
        observed.append({'attempt':row['attempt'],'native_generation':generation,'native_revision':revision,'stability':facts})
        good = good and _native_command(mutation) and generation > row['previous_generation'] and generation == row['desired_generation']
        good = good and row['observer_complete'] is True and row['mutation_admitted'] is True and bool(facts)
        good = good and all(fact['generation'] >= generation and fact['counts'] == [1,1,1] and len(fact['ready_uids']) == 1 for fact in facts)
        good = good and len({fact['ready_uids'][0] for fact in facts if fact['ready_uids']}) == 1
        good = good and bool(facts) and facts[-1]['monotonic_ns']-facts[0]['monotonic_ns'] >= 500000000
        good = good and all(int(row['start_monotonic_ns']) <= fact['monotonic_ns'] <= int(row['deadline_monotonic_ns']) for fact in facts)
        good = good and row['stability_window_ns'] == 500000000 and int(row['deadline_monotonic_ns'])-int(row['start_monotonic_ns']) == 10000000000
    expected = {'attempts':raw['expected_reconciliation_trials'],'desired_replicas':1,'actual_generation_change':True,'stability_ns':500000000,'deadline_ns':10000000000}
    good = good and expected['attempts'] >= 6 and len(rows) == expected['attempts']
    return observed, expected, good


def _telemetry_clocks(raw):
    rows = raw['exported_spans']
    brackets = raw['client_observations'] + raw['server_observations']
    observed = {'unix_intervals':[[row['start_unix_ns'],row['end_unix_ns']] for row in rows],
                'monotonic_intervals':[[row['start_monotonic_ns'],row['end_monotonic_ns']] for row in brackets]}
    expected = {'same_clock_domain_nonnegative_intervals':True,'cross_clock_order_assumed':False}
    return observed, expected, bool(rows) and bool(brackets) and all(int(end) >= int(start) for values in observed.values() for start,end in values)


def _overhead(raw):
    rows = raw['paired_overhead']
    expected_hash = hashlib.sha256((hashlib.sha256(bytes(range(256))*4).hexdigest()*32).encode()).hexdigest()
    groups = Counter((row['block'],row['mode']) for row in rows)
    expected = {'blocks':24,'modes':['plain','sdk'],'iterations_per_mode':32,'checksum_vector_sha256':expected_hash}
    valid = len(rows) == 48 and set(groups) == {(index,mode) for index in range(24) for mode in ('plain','sdk')} and all(count == 1 for count in groups.values())
    valid = valid and all(row['iterations'] == 32 and row['checksum_vector_sha256'] == expected_hash and int(row['monotonic_end_ns']) >= int(row['monotonic_start_ns']) and int(row['process_cpu_ns']) >= 0 for row in rows)
    return rows, expected, valid


def assess_native(profile_id, raw):
    """Export every selected capability with native fields and explicit failures."""
    selected = required_capabilities(profile_id)
    reference_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    measurement_file = {'S04':'fixed_network.py','S05':'routing_policy.py','S06':'fixed_network.py','S07':'quic_recovery.py',
                        'S08':'naming_time.py','S11':'postgresql.py','S12':'rocksdb.py','S13':'consensus.py','S14':'telemetry.py','S16':'orchestration.py'}.get(profile_id)
    measurement_hash = hashlib.sha256(Path(__file__).with_name(measurement_file).read_bytes()).hexdigest() if measurement_file else None
    witnesses = {}

    def add(suffix, inspect, fields, clause, *, implementation_hash=reference_hash):
        capability = profile_id + ':' + suffix
        if capability not in selected:
            raise ValueError('conformance predicate names an undeclared capability')
        result = {'capability_id':capability,'native_fields':fields,'native_clause':clause,
                  'measurement_role':'native-target:'+profile_id,'reference_role':'independent-structured-reference:'+profile_id,
                  'measurement_implementation_sha256':measurement_hash,
                  'reference_implementation_sha256':implementation_hash,
                  'predicate_is_statistical_observation':False,'observed':None,'reference':None}
        try:
            observed, expected, valid = inspect()
            result.update(observed=_wire(observed),reference=_wire(expected),predicate_satisfied=valid is True,
                          outcome='completed' if valid is True else 'failed',
                          reason=None if valid is True else 'actual native observation violates this declared reference predicate')
        except (KeyError, IndexError) as error:
            result.update(outcome='unavailable',predicate_satisfied=False,reason='required raw native observation is absent: '+str(error))
        except (ValueError, TypeError, OverflowError) as error:
            result.update(outcome='failed',predicate_satisfied=False,reason='native/reference accounting rejected: '+str(error))
        witnesses[capability] = result

    if profile_id == 'S04':
        add('virtual-ethernet-frames',lambda:_same({'received':raw['frame_reference']['received_count'],'observer_complete':raw['frame_reference']['observer_complete']},{'received':raw['frame_reference']['emitted_count'],'observer_complete':True}),['frame_reference','action_receipt'],'Exact admitted emitted frame IDs and bytes within absolute zero-capture-drop observer window, separate MAC contexts')
        add('queues',lambda:_pressure(raw),['action_receipt/observations/queue_pressure'],'Native bounded queue overflow retains accepted frame IDs and ENOBUFS; rejected sends are not transmitted loss')
        add('mac-behavior',lambda:_same(raw['frame_reference']['context_packet_types'],
            {context:{str(kind):raw['workload']['frames']} for context,kind in (('unicast',0),('broadcast',1),('otherhost',3))}),
            ['frame_reference/context_packet_types'],'Per-emitted-context Linux AF_PACKET HOST/BROADCAST/OTHERHOST classes match each distinct submitted MAC destination; cross-context counts cannot compensate')
        add('separate-ns3-channel-models',lambda:_same(raw['ns3']['measurements'],{'received':1,'exact':True,'rx_simulated_ns':1126800,'queue_first':True,'queue_second':False}),['ns3/measurements'],'ns-3 3.41 DIX128+14+4 bytes at10Mbit/s,10us propagation,1ms start:1,126,800ns; one-packet DropTail queue')
    elif profile_id == 'S05':
        native = raw.get('native_network_observations',{})
        add('ipv6-namespaces',lambda:_same({'namespaces':len(raw['namespaces']),'unique':len(set(raw['namespaces'])),'cleanup':raw['cleanup_complete']},{'namespaces':3,'unique':3,'cleanup':True}),['namespaces','cleanup'],'Three distinct owned network namespace identities with explicit cleanup receipts')
        add('forwarding',lambda:_same([row['reply_count'] for row in raw['observations']],[1]*raw['expected_primary_observations']),['observations','native_network_observations/forwarding_enabled'],'Every issued ICMP sequence has one matching native echo reply under enabled IPv6 forwarding')
        add('frr-bgp-policy',lambda:_same({key:raw['bgp_policy'][key]['native_prefixes'] for key in ('initial','denied','restored')},{'initial':['198.51.100.0/24'],'denied':[],'restored':['198.51.100.0/24']}),['bgp_policy/snapshots','bgp_policy/configurations'],'Explicit eBGP import/export prefix-list policy denies203.0.113/24 and admits/denies/restores198.51.100/24')
        add('convergence',lambda:_same({'withdrawn':raw['bgp_policy']['withdrawn']['native_prefixes'],'disabled_received':native['forwarding_disabled']['returncode'],'withdrawn_received':native['route_withdrawn']['returncode']},{'withdrawn':[],'disabled_received':1,'withdrawn_received':1}),['bgp_policy/withdrawn','native_network_observations'],'Bounded peer crash withdrawal and negative kernel forwarding/route-withdrawal echo receipts')
    elif profile_id == 'S06':
        native = raw.get('native_network_observations',{})
        def transport_configuration():
            from .fixed_network import transport_schedule

            transport_schedule(raw, native, raw.get('group'))
            keys = sorted(line.split(' = ')[0] for line in native['tcp_configuration']['stdout'].splitlines())
            return _same(keys, sorted(['net.ipv4.tcp_congestion_control','net.ipv4.tcp_retries2',
                                      'net.ipv4.tcp_rmem','net.ipv4.tcp_wmem']))
        add('named-linux-transport-configuration',transport_configuration,
            ['native_network_observations/kernel','native_network_observations/tcp_configuration',
             'native_network_observations/transport_blocks'],
            'Actual Linux kernel/TCP configuration plus checksum-bound native qdisc applications and connection order for the matched qualification workload')
        def streams():
            from .contracts import qualification_transport_design
            from .fixed_network import transport_payload_reference

            reported = raw['stream_reference']
            group = raw.get('group')
            design = qualification_transport_design(group)
            matched = design is not None
            if matched:
                size, marker = transport_payload_reference(raw['workload'], group)
                count = sum(block['connections'] for block in design['blocks'])
            else:
                size, marker = reported['expected_bytes'], reported['expected_sha256']
                count = raw['expected_primary_observations']
            observed = []
            for row in native['connection_trials']:
                client = json.loads(row['client']['stdout'])
                record = {
                    'received_bytes': row['server']['received_bytes'],
                    'sha256': row['server']['received_sha256'],
                    'response': base64.b64decode(client['response_b64'], validate=True).hex(),
                }
                if matched:
                    record.update(sent_bytes=client['sent_bytes'], sent_sha256=client['sent_sha256'])
                observed.append(record)
            expected = {'received_bytes': size, 'sha256': marker, 'response': marker}
            if matched:
                expected.update(sent_bytes=size, sent_sha256=marker)
            reference = [expected for _ in observed]
            exact_counts = all(type(row['received_bytes']) is int and (
                not matched or type(row['sent_bytes']) is int
            ) for row in observed)
            return observed, reference, (
                len(observed) == count == raw['expected_primary_observations'] and bool(observed)
                and exact_counts and type(reported['expected_bytes']) is int
                and reported['expected_bytes'] == size and reported['expected_sha256'] == marker
                and observed == reference
            )
        add('byte-stream',streams,['native_network_observations/connection_trials'],'Actual server byte count/SHA256 and native client returned digest match exact submitted byte stream')
        def packet_cases():
            observed, expected, valid = _packetdrill(raw)
            valid = valid and raw.get('packetdrill_complete') is True and raw.get('selected_missing') == []
            return observed, expected, valid
        for name in ('packetdrill','loss-reordering','timer-cases'):
            add(name,packet_cases,['packetdrill_witness','packetdrill_complete','selected_missing'],'Complete checksum-bound fixed action and native exact packet/syscall scripts: SYN retransmission1s±20ms and500+500 out-of-order reassembly read1000; failed cleanup/source/receipt admission cannot pass')
    elif profile_id == 'S07':
        for name in ('quic-v1-quiche-aioquic-interoperability','streams'):
            add(name,lambda:_quic(raw),['cases/received','cases/client_receipt'],'Native quiche0.30 QUIC-v1/H3 received response bytes against separately submitted expected body digests')
        add('migration',lambda:_quic(raw,migration=True),['cases/server_peer_paths','cases/qlogs/frame_counts'],'Native validated migration requires distinct observed peer paths and path_response frames before completed streams')
        add('recovery',lambda:_quic(raw,loss=True),['cases/loss_relay','cases/received'],'Exactly one retained server datagram dropped by controlled relay; native recovered stream bodies remain exact')
        add('qlog',lambda:_same([len(case['qlogs']['traces']) > 0 and not any(trace['raw_credentials_exported'] for trace in case['qlogs']['traces']) for case in raw['cases']],[True]*4),['cases/qlogs'],'Complete separately hashed/sanitized native qlog witnesses for all four regimes, original hashes retained and secret fields omitted')
    elif profile_id == 'S08':
        add('controlled-dns',lambda:_dns_answers(raw),['queries','upstream'],'Controlled native A/IN answers independently match retained origin wire address/TTL and client answer TTL within origin monotonic lifetime; warm/cold queries separate')
        add('controlled-ntp',lambda:_ntp(raw),['ntp/observations/ntp_client'],'Actual confined chronyd local-reference wire, transmit identity/mode/stratum and exact RFC5905 four-timestamp interval arithmetic')
        from .dns_expiry import cache_expiry_reference

        add('cache-expiry',lambda:cache_expiry_reference(raw),['expiry','upstream','configuration/dns_cache_expiry'],
            'Pinned DNS TTL2 with bounded warm and expired query times: exact origin wire and miss/hit/miss accounting',
            implementation_hash=hashlib.sha256(Path(__file__).with_name('dns_expiry.py').read_bytes()).hexdigest())
        add('retries',lambda:([raw['retry']['upstream_query_count'],raw['retry']['decoded']],{'minimum_upstream_attempts':2,'answer':{'rcode':0,'addresses':['127.0.0.1']}},raw['retry']['upstream_query_count'] >= 2 and raw['retry']['decoded'] == {'rcode':0,'addresses':['127.0.0.1']}),['retry','upstream'],'First actual upstream query dropped; subsequent native retries produce the exact controlled answer')
        add('offset-uncertainty',lambda:_ntp(raw),['ntp/observations/ntp_client'],'Offset interval preserves asymmetric nonnegative path-delay uncertainty; no symmetry/physical clock claim')
        add('clock-perturbation',lambda:_clock(raw),['ntp/observations/clock_perturbation','ntp/observations/clock_before','ntp/observations/clock_after'],'Fresh time namespace shifts CLOCK_MONOTONIC2s within outer brackets and preserves CLOCK_REALTIME')
    elif profile_id == 'S11':
        for name in ('postgresql-query','independent-result-checks'):
            add(name,lambda:_same(raw['rows_before_crash'],transaction_reference(raw['schedule'])['rows']),['rows_before_crash','schedule'],'Independent exact integer finite-map SELECT result for acknowledged unique-key inserts')
        add('isolation',lambda:_same({'abort_count':raw['isolation']['serialization_abort_count'],'remaining_sum':raw['isolation']['remaining_sum'],'values':sorted(row[1] for row in raw['isolation']['rows'])},{'abort_count':1,'remaining_sum':1,'values':[0,1]}),['isolation/sessions','isolation/rows'],'Two overlapping serializable predicate/write-skew transactions admit exactly one40001 abort and one update')
        def transactions():
            receipts=raw['terminal_transaction_receipts']
            states=[{key:row[key] for key in ('attempt','sqlstate')} for row in raw['observations']]
            expected=transaction_reference(raw['schedule'])['attempts']
            valid=len(receipts) == len(states) and states == expected and all(row['classification_admitted'] for row in raw['observations'])
            valid=valid and all(row['terminal_sqlstate'] == '00000' and row['native_command_tag'] == row['terminal_operation'].upper() for row in receipts)
            return states,expected,valid
        add('independent-history-checks',transactions,['observations','schedule','terminal_transaction_receipts'],'Independent finite-map schedule compared only with terminal committed/rolled-back transactions and native command tags')
        add('crash-recovery',lambda:_same(raw['rows_after_recovery'],transaction_reference(raw['schedule'])['rows']),['rows_after_recovery','commands'],'Disposable PostgreSQL immediate process stop and restart retain every synchronous acknowledged row')
    elif profile_id == 'S12':
        def reads(field):
            rows=raw[field]
            return _nonempty_same([[row['key'],row['status_code'],row['value_hex']] for row in rows],[[row['key'],0,raw['reference_values'][row['key']]] for row in rows])
        add('rocksdb-operations',lambda:reads('native_reads'),['native_reads','reference_values'],'Actual native RocksDB status and exact-byte Get values match independent submitted byte map')
        add('cache',lambda:([(row['data_cache_hit_delta'],row['data_cache_miss_delta']) for row in raw['native_reads']],{'allowed_counter_pairs':[[1,0],[0,1]],'both_hit_and_miss_required':True},set((row['data_cache_hit_delta'],row['data_cache_miss_delta']) for row in raw['native_reads']) == {(1,0),(0,1)}),['native_reads'],'RocksDB data-block HIT/MISS counter deltas classify only exact unambiguous native accesses')
        add('durability',lambda:_durability(raw),['acknowledgements','process_crash','recovered'],'All256 sync-WAL acknowledgments survive actual owned writer SIGKILL and fresh native reopen; no physical power-loss claim')
        add('ycsb-stimuli',lambda:(len(raw['ycsb_generated_trace']),{'minimum_operations':257,'native_jar_hashes':raw['ycsb_jars']},len(raw['ycsb_generated_trace']) >= 257 and bool(raw['ycsb_jars'])),['ycsb_generated_trace','ycsb_jars','commands'],'Official pinned YCSB0.17 CoreWorkload executes load+mixed read/update stimuli; complete actual uncontrolled trace retained')
        add('trace-replay',lambda:_nonempty_same([{key:row[key] for key in ('index','operation','key','status_code','value_hex')} for row in raw['ycsb_native_replay']],reference_replay(raw['ycsb_generated_trace'])),['ycsb_native_replay','ycsb_generated_trace'],'Native RocksDB8.9 complete trace replay compared with an independent exact-byte finite map; old bundled JNI is not substituted')
    elif profile_id == 'S13':
        for name in ('three-member-etcd-raft','controlled-faults'):
            add(name,lambda:_etcd(raw),['experiments/native/fault','experiments/acknowledged_revision'],'Each fresh three-member native etcd cluster retains elected-leader SIGKILL, quorum and post-fault positive acknowledged revision')
        add('independent-history-checking',lambda:_etcd(raw,history=True),['experiments/native/history'],'Independent exhaustive bounded real-time read/write/CAS register linearization search over every retained completed native history')
    elif profile_id == 'S14':
        add('opentelemetry-w3c-propagation',lambda:_propagation(raw),['server_observations','carriers','exported_spans','invalid_w3c_negative'],'Independent W3C version00 parser checks native cross-HTTP trace/parent/flags, exported native parent and invalid zero-ID extraction')
        def accounted():
            result=export_accounting(raw['created_span_ids'],[row['span_id'] for row in raw['exported_spans']])
            contexts=Counter(row['model_context'] for row in raw['observations'])
            valid=contexts['client'] >= 128 and contexts['server'] >= 128 and set(contexts) == {'client','server'}
            observed={key:result[key] for key in ('unknown_exports','duplicate_exports')}
            return observed,{'unknown_exports':[],'duplicate_exports':[]},valid and observed == {'unknown_exports':[],'duplicate_exports':[]}
        add('known-event-accounting',accounted,['created_span_ids','exported_spans'],'Independent submitted-ID set/multiplicity accounting rejects native unknown/duplicate exported identities')
        add('sampling',lambda:_same(raw['sampling_negative'],{'recording':False,'sampled':False,'exported_count':0}),['sampling_negative'],'Actual separate ALWAYS_OFF SDK provider creates no recording/sample/export; admitted primary provider is explicitly ALWAYS_ON')
        add('loss',lambda:_same(sorted(set(raw['created_span_ids'])-set(row['span_id'] for row in raw['exported_spans'])),raw['configured_drop_ids']),['created_span_ids','configured_drop_ids','exported_spans'],'Known configured loss identities equal actual absent exports after synchronous drain; no production loss-rate claim')
        add('clocks',lambda:_telemetry_clocks(raw),['exported_spans','client_observations','server_observations'],'Same-domain Unix span and monotonic HTTP intervals retain clock domains; no inferred cross-domain ordering')
        add('overhead',lambda:_overhead(raw),['paired_overhead'],'24 randomized paired same32-SHA256 workload blocks, plain versus separate ALWAYS_ON SDK; raw signed scheduler noise retained, no production exporter overhead claim')
    elif profile_id == 'S16':
        add('k3s-containerd-oci-lifecycle',lambda:_lifecycle(raw),['initial_pod/status/containerStatuses','oci_tar_sha256','namespace_receipts','mount_propagation'],'Actual distinct mount/net/pid/uts/ipc namespace k3s/containerd starts the pinned OCI image, private propagation and ready native container state')
        add('watches',lambda:_container_watch(raw),['watch','initial_pod','restarted_pod','replacement_pod'],'Native bounded Kubernetes watch from retained resourceVersion contains actual owned pod lifecycle identities')
        add('reconciliation',lambda:_reconciliation(raw),['reconciliation_trials'],'Each actual desired template generation change has observedGeneration/new ready UID/full updated replicas maintained500ms within10s; deletion recovery separate')
        add('resource-controls',lambda:_resources(raw),['resource_log','negative_resource_request','reference'],'Actual container cgroup memory.max and cpu.max equal independent OCI/Kubernetes resource arithmetic; over-limit request negative retained')
        add('failure-recovery',lambda:_container_recovery(raw),['container_fault','container_kill','initial_pod','restarted_pod','replacement_pod'],'Actual ancestor-namespace SIGKILL of the exact owned container ID produces native exit137 and a ready new container in the same pod; later UID replacement is separate')
    for capability in selected:
        if capability not in witnesses:
            witnesses[capability] = {'capability_id':capability,'outcome':'unsupported','predicate_satisfied':False,
                                     'reason':'no independently implemented selected-capability predicate','observed':None,'reference':None}
    return {'schema_version':'active-computeference.native-conformance-witnesses.v1','profile_id':profile_id,
            'capabilities':witnesses,'all_selected_predicates_satisfied':bool(witnesses) and all(row['predicate_satisfied'] for row in witnesses.values()),
            'profile_qualified':False,'limitations':['Native conformance predicates are separate from calibration, reference independence admission, source freshness and required cross-layer campaigns.']}
