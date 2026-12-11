"""Collection boundary for the root-owned, checksum-bound fixed network action."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from uuid import UUID

from .contracts import S06_FRESH_TOPOLOGY_SEEDS, qualification_transport_design
from .oracles import frame_accounting, ping_echo_accounting, tcp_info_retransmissions


def _command_interval(command):
    values = command['started_monotonic_ns'], command['completed_monotonic_ns']
    if any(not isinstance(value, str) or not value.isascii() or not value.isdecimal() for value in values):
        raise ValueError('transport command has no observed monotonic interval')
    return tuple(map(int, values))


def transport_payload_reference(workload, group):
    """Compute the exact application bytes and digest from the selected workload."""
    design = qualification_transport_design(group)
    size = design['payload_bytes'] if design is not None else 512 * workload['payload_bytes']
    return size, hashlib.sha256(bytes(range(256)) * (size // 256)).hexdigest()


def fresh_topology_identity(result, group, *, before=None):
    """Bind the prospective group to its observed namespace/veth creation and run UUID."""
    if group not in S06_FRESH_TOPOLOGY_SEEDS:
        return None
    witness = result["fresh_topology"]
    run_id = witness["run_id"]
    if not isinstance(run_id, str):
        raise ValueError("fresh S06 topology run identity must be a UUID string")
    identity = UUID(run_id)
    if (
        str(identity) != run_id
        or identity.version != 4
        or witness["schema_version"] != "active-computeference.s06-fresh-topology.v1"
        or result["group"] != group
    ):
        raise ValueError("fresh S06 topology identity differs from the prespecified group")
    prefix = identity.hex[:10]
    names = [f"gnn-n-{prefix}-{index}" for index in range(2)]
    handles = witness["namespace_handles"]
    if (
        result["namespaces"] != names
        or [row["name"] for row in handles] != names
        or any(type(row[key]) is not int or row[key] <= 0 for row in handles for key in ("device", "inode"))
        or len({(row["device"], row["inode"]) for row in handles}) != len(names)
    ):
        raise ValueError("fresh S06 namespaces have absent, shared or inconsistent kernel handles")
    left, right = "ga" + prefix, "gb" + prefix
    commands = [
        *(["ip", "netns", "add", name] for name in names),
        ["ip", "link", "add", left, "type", "veth", "peer", "name", right],
        ["ip", "link", "set", left, "netns", names[0]],
        ["ip", "link", "set", right, "netns", names[1]],
    ]
    previous = -1
    for argv in commands:
        receipts = [row for row in result["commands"] if row.get("argv") == argv]
        if len(receipts) != 1:
            raise ValueError("fresh S06 topology has missing or ambiguous creation commands")
        command = receipts[0]
        begin, end = _command_interval(command)
        if (
            command.get("outcome") != "passed"
            or command.get("executed") is not True
            or command.get("truncated") is not False
            or type(command.get("returncode")) is not int
            or command["returncode"] != 0
            or command.get("termination") is not None
            or command.get("drain_incomplete") is True
            or not previous <= begin <= end
        ):
            raise ValueError("fresh S06 namespace/veth creation did not complete in order")
        previous = end
    if before is not None and previous > before:
        raise ValueError("fresh S06 topology creation did not precede the transport intervention")
    return run_id


def transport_schedule(result, raw, group):
    """Verify both native qdisc applications and their original connection order."""
    design = qualification_transport_design(group)
    if design is None:
        return None
    expected_count = sum(block['connections'] for block in design['blocks'])
    workload = result['workload']
    if (workload.get('qualification_transport_design') != design
            or type(workload.get('payload_bytes')) is not int
            or workload.get('payload_bytes') != design['payload_bytes']
            or workload.get('delay_ms') != design['delay_ms']
            or workload.get('transport_connections') != expected_count):
        raise ValueError('native transport workload differs from the frozen matched design')
    blocks, rows = raw['transport_blocks'], raw['connection_trials']
    if len(blocks) != len(design['blocks']) or len(rows) != expected_count:
        raise ValueError('native transport blocks differ from the frozen matched design')
    if group in S06_FRESH_TOPOLOGY_SEEDS:
        fresh_topology_identity(result, group, before=_command_interval(blocks[0]['qdisc_setup'])[0])
    namespace = result['namespaces'][0]
    interface = 'ga' + namespace.removeprefix('gnn-n-').removesuffix('-0')
    first, previous = 0, -1
    for block, expected in zip(blocks, design['blocks'], strict=True):
        loss, count = expected['loss_percent'], expected['connections']
        command = block['qdisc_setup']
        begin, end = _command_interval(command)
        argv = ['ip', 'netns', 'exec', namespace, 'tc', 'qdisc', 'replace', 'dev', interface, 'root',
                'netem', 'loss', str(loss) + '%', 'delay', str(design['delay_ms']) + 'ms', 'reorder',
                str(design['reorder_percent']) + '%', str(design['reorder_correlation_percent']) + '%']
        if (block.get('loss_percent') != loss or block.get('connections') != count
                or block.get('first_attempt') != first or result['commands'].count(command) != 1
                or command.get('argv') != argv or command.get('outcome') != 'passed'
                or command.get('executed') is not True or command.get('truncated') is not False
                or type(command.get('returncode')) is not int or command['returncode'] != 0
                or command.get('termination') is not None or command.get('drain_incomplete') is True
                or not previous <= begin <= end):
            raise ValueError('native qdisc receipt differs from the frozen transport block')
        previous = end
        for attempt, row in enumerate(rows[first:first + count], first):
            client = row['client']
            client_begin, client_end = _command_interval(client)
            if (row.get('loss_percent') != loss or row.get('attempt') != attempt
                    or result['commands'].count(client) != 1 or not previous <= client_begin <= client_end):
                raise ValueError('native connection falls outside its prescribed transport block')
            sent = json.loads(client['stdout'])['sent_bytes']
            received = row['server']['received_bytes']
            if (client['argv'][-1] != str(design['payload_bytes'] // 256)
                    or type(sent) is not int or type(received) is not int
                    or sent != design['payload_bytes'] or received != design['payload_bytes']):
                raise ValueError('native transport payload byte count differs from the frozen design')
            previous = client_end
        first += count
    return blocks


def _transport_clients(raw, expected):
    """Admit complete native receipts before interpreting any socket counter."""
    rows = raw['connection_trials']
    if type(expected) is not int or expected < 1 or not isinstance(rows, list) or len(rows) != expected:
        raise ValueError('transport connection receipt count differs from declared topology')
    parsed = []
    for attempt, row in enumerate(rows):
        if type(row['attempt']) is not int or row['attempt'] != attempt:
            raise ValueError('transport connection receipt order differs from declared topology')
        receipt = row['client']
        if (receipt.get('outcome') != 'passed' or type(receipt.get('returncode')) is not int
                or receipt['returncode'] != 0 or receipt.get('executed') is not True
                or receipt.get('truncated') is not False or receipt.get('drain_incomplete') is True):
            raise ValueError(f'transport client {attempt} has no complete successful receipt')
        if type(row['server_returncode']) is not int or row['server_returncode'] != 0:
            raise ValueError(f'transport server {attempt} has no complete successful receipt')
        native = json.loads(receipt['stdout'])
        for field in ('client_socket', 'peer_socket'):
            endpoint = native[field]
            if (not isinstance(endpoint, list) or len(endpoint) != 4 or not isinstance(endpoint[0], str)
                    or not endpoint[0] or type(endpoint[1]) is not int or not 1 <= endpoint[1] <= 65535
                    or any(type(value) is not int or value < 0 for value in endpoint[2:])):
                raise ValueError(f'transport client {attempt} has no complete {field} identity')
        if native['peer_socket'][:2] != ['fd42:103::2', 18881 + attempt]:
            raise ValueError(f'transport client {attempt} peer differs from declared topology')
        start, observed = native['connection_start_monotonic_ns'], native['counter_observation_monotonic_ns']
        if (not isinstance(start, str) or not start.isdecimal() or not isinstance(observed, str)
                or not observed.isdecimal() or int(observed) < int(start)
                or not isinstance(native['counter_scope'], str) or not native['counter_scope']):
            raise ValueError(f'transport client {attempt} has no complete counter observation scope')
        counter = tcp_info_retransmissions(base64.b64decode(native['tcp_info_b64'], validate=True))
        # Decode required byte-stream fields now, while the full helper result is still retained on failure.
        response = base64.b64decode(native['response_b64'], validate=True).hex()
        if not isinstance(native['sent_sha256'], str) or not isinstance(row['server']['received_sha256'], str):
            raise ValueError(f'transport connection {attempt} has no byte-stream digest')
        parsed.append((native, counter, response))
    if raw['client'] != rows[0]['client'] or raw['server'] != rows[0]['server']:
        raise ValueError('transport primary aliases differ from first retained connection')
    return parsed


def collect(profile_id, group, run, path=None):
    from active_computeference.native.probes import ProbeUnavailable

    action = Path('/usr/local/sbin/computeference-network-action')
    if not action.is_file() or action.is_symlink():
        raise ProbeUnavailable('reviewed fixed network action is not provisioned')
    before = hashlib.sha256(action.read_bytes()).hexdigest()
    command = run(['/usr/bin/sudo', '-n', str(action), {'S04': 'ethernet', 'S05': 'routing', 'S06': 'transport'}[profile_id], group], timeout=90, output_limit=3*1024*1024)
    if path is not None:
        (path / 'fixed-action-command.json').write_text(json.dumps(command, sort_keys=True))
    if command.get('outcome') != 'passed' or command.get('output_truncated') is not False:
        incomplete = {'native_measurement_complete': False, 'action_receipt': command, 'reason': 'fixed native action incomplete'}
        if profile_id == 'S06':
            try:
                retained = json.loads(command['stdout'])
                if isinstance(retained, dict):
                    incomplete['helper_result'] = retained
            except (ValueError, KeyError, TypeError):
                pass  # Exact undecodable/partial bytes remain in the original action receipt.
        return incomplete
    result = json.loads(command['stdout'])
    from .contracts import configuration
    admitted = configuration(profile_id)['fixed_helper_sha256']
    if before != admitted['network-action.py'] or hashlib.sha256(action.read_bytes()).hexdigest() != before or result.get('helper_sha256') != admitted['network_experiment.py']:
        return {'native_measurement_complete':False,'action_receipt':command,'helper_result':result,'reason':'fixed wrapper/helper source identity differs from prespecified source'}
    if result.get('status') != 'completed' or result.get('cleanup_complete') is not True:
        return {'native_measurement_complete': False, 'action_receipt': command, 'helper_result': result, 'reason': 'fixed experiment or cleanup failed'}
    if profile_id == 'S06' and not isinstance(result.get('observations'), dict):
        return {'native_measurement_complete': False, 'action_receipt': command, 'helper_result': result,
                'reason': 'fixed transport helper has no complete native observation envelope'}
    raw = result['observations']
    result['action_receipt'] = command
    if profile_id == 'S04':
        try:
            emitted = json.loads(raw['sender']['stdout'])['sent']
            accounting = frame_accounting(emitted, raw['receiver']['frames'],raw['receiver']['window'])
        except (ValueError, KeyError, TypeError) as error:
            return {'native_measurement_complete': False, 'helper_result': result, 'action_receipt': command, 'reason': str(error)}
        result['frame_reference'] = accounting
        result['native_network_observations'] = raw
        result['observations'] = accounting['observations']
        from active_computeference.native.networking import probe_ns3_link
        simulator_path = path / 'ns3'
        simulator_path.mkdir()
        simulator_commands = []
        def simulator_run(argv, **kwargs):
            receipt = run(argv,cwd=simulator_path,**kwargs)
            simulator_commands.append(receipt)
            return receipt
        result['ns3'] = probe_ns3_link(simulator_path, simulator_run)
        result['ns3']['commands'] = simulator_commands
    elif profile_id == 'S05':
        expected = result['workload']['routing_packets']
        result['native_network_observations'] = raw
        result['observations'] = ping_echo_accounting(raw['forwarding_enabled']['stdout'], expected)
        result['expected_primary_observations'], result['primary_trace_complete'] = expected, True
        from .routing_policy import collect as collect_policy
        policy_path = path / 'bgp-policy'
        policy_path.mkdir()
        result['bgp_policy'] = collect_policy(policy_path, run, group=group)
    elif profile_id == 'S06':
        try:
            expected = result['workload']['transport_connections']
            matched = transport_schedule(result, raw, group)
            clients = _transport_clients(raw, expected)
            payload_size, marker = transport_payload_reference(result['workload'], group)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
            return {'native_measurement_complete': False, 'helper_result': result,
                    'action_receipt': command, 'reason': 'incomplete native transport receipts: ' + str(error)}
        client = clients[0][0]
        server = raw['server']
        result['stream_reference'] = {'expected_sha256': marker, 'expected_bytes': payload_size,
                                       'observed_server_sha256': server['received_sha256'],
                                       'observed_client_response_sha256': base64.b64decode(client['response_b64'], validate=True).hex()}
        packet_before = hashlib.sha256(action.read_bytes()).hexdigest()
        packet_receipt = run(['/usr/bin/sudo', '-n', str(action), 'packetdrill', group], timeout=90)
        try:
            packet_result = json.loads(packet_receipt['stdout'])
        except (ValueError, KeyError):
            packet_result = {'status': 'failed', 'reason': 'packetdrill helper returned no complete JSON'}
        result['packetdrill_witness'] = {'action_receipt': packet_receipt, 'result': packet_result,
                                        'action_identity':{'before':packet_before,'after':hashlib.sha256(action.read_bytes()).hexdigest()}}
        from .conformance import _packetdrill
        try:
            result['packetdrill_complete'] = _packetdrill(result)[2]
        except (ValueError, KeyError, TypeError, IndexError):
            result['packetdrill_complete'] = False
        result['selected_missing'] = [] if result['packetdrill_complete'] else ['S06:packetdrill','S06:loss-reordering','S06:timer-cases']
        rows = raw.get('connection_trials', [])
        observations = []
        for row, (native, counter, response) in zip(rows, clients, strict=True):
            observations.append({'attempt': row['attempt'], 'tcp_total_retrans': counter,
                                 **({'loss_percent': row['loss_percent']} if matched is not None else {}),
                                 'no_retrans_reference': 0, 'counter_scope':native['counter_scope'],
                                 'connection_identity':{'client':native['client_socket'],'peer':native['peer_socket']},
                                 'connection_start_monotonic_ns':native['connection_start_monotonic_ns'],
                                 'counter_observation_monotonic_ns':native['counter_observation_monotonic_ns'],
                                 'classification_admitted': row['client']['returncode'] == 0 and row['server_returncode'] == 0
                                     and native['sent_sha256'] == marker and row['server']['received_sha256'] == marker
                                     and response == marker
                                     and native['sent_bytes'] == row['server']['received_bytes'] == payload_size})
        result['native_network_observations'] = raw
        result['observations'] = observations
        result['expected_primary_observations'] = expected
        result['primary_trace_complete'] = [row['attempt'] for row in rows] == list(range(result['expected_primary_observations']))
    result['native_measurement_complete'] = profile_id != 'S06' or result['packetdrill_complete']
    return result
