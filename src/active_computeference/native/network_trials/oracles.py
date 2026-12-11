"""Pure independent result/history and wire-format checks, never target verdicts."""
from __future__ import annotations

import base64
import hashlib
import re
from collections import Counter
from fractions import Fraction


def transaction_reference(schedule):
    rows, states = {0: 0}, []
    for index, attempt in enumerate(schedule):
        if set(attempt) != {'key', 'value'} or any(type(v) is not int for v in attempt.values()):
            raise ValueError('exact integer transaction inputs required')
        key, value = attempt['key'], attempt['value']
        state = '23505' if key in rows else '00000'
        if state == '00000':
            rows[key] = value
        states.append({'attempt': index, 'sqlstate': state})
    return {'attempts': states, 'rows': [[k, v] for k, v in sorted(rows.items())]}


def parse_transaction_markers(text, expected):
    result = []
    for row in text.splitlines():
        if not row.startswith('GNN_ATTEMPT:'):
            continue
        match = re.fullmatch(r'GNN_ATTEMPT:([0-9]+):([0-9A-Z]{5})', row)
        if not match:
            raise ValueError('malformed transaction marker')
        result.append({'attempt': int(match[1]), 'sqlstate': match[2]})
    if len(result) != expected or [row['attempt'] for row in result] != list(range(expected)):
        raise ValueError('transaction markers missing, duplicated or unordered')
    return result


def parse_terminal_transactions(text, expected):
    """Read terminal psql receipts; INSERT completion cannot imply COMMIT."""
    receipts, observations, previous = [], [], None
    for line in text.splitlines():
        if line.startswith('GNN_TERMINAL:'):
            match = re.fullmatch(r'GNN_TERMINAL:(\d+):(commit|rollback):([0-9A-Z]{5}):([0-9A-Z]{5})', line)
            if not match:
                raise ValueError('malformed terminal transaction receipt')
            index, operation, cause, terminal = int(match[1]), match[2], match[3], match[4]
            state = None
            if operation == 'commit' and cause == '00000':
                if terminal == '00000' and previous == 'COMMIT':
                    state = '00000'
                elif terminal in ('23505', '40001'):
                    state = terminal
            elif operation == 'rollback' and cause in ('23505', '40001') and terminal == '00000' and previous == 'ROLLBACK':
                state = cause
            observations.append({'attempt': index, 'sqlstate': state, 'classification_admitted': state is not None})
            receipts.append({'attempt': index, 'terminal_operation': operation, 'statement_sqlstate': cause,
                             'terminal_sqlstate': terminal, 'native_command_tag': previous})
        if line.strip():
            previous = line.strip()
    if len(receipts) != expected or [row['attempt'] for row in receipts] != list(range(expected)):
        raise ValueError('terminal transaction receipts missing, duplicated or unordered')
    return observations, receipts


def parse_integer_rows(text):
    rows = []
    for row in text.splitlines():
        if not re.fullmatch(r'-?[0-9]+\|-?[0-9]+', row):
            raise ValueError('unexpected native query row')
        rows.append(list(map(int, row.split('|'))))
    if len({row[0] for row in rows}) != len(rows):
        raise ValueError('duplicate native row identity')
    return rows


def export_accounting(expected, exported):
    if len(expected) != len(set(expected)) or any(type(x) is not str or not re.fullmatch(r'[0-9a-f]{16}', x) for x in expected + exported):
        raise ValueError('unique expected native span IDs and exact exported IDs required')
    count = Counter(exported)
    return {'observations': [{'span_id': identity, 'export_count': count[identity]} for identity in expected],
            'unknown_exports': sorted(set(exported) - set(expected)),
            'duplicate_exports': sorted(identity for identity, total in count.items() if total > 1),
            'expected_count': len(expected), 'exported_count': len(exported)}


def parse_traceparent(value):
    match = re.fullmatch(r'00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})', value)
    if not match or int(match[1], 16) == 0 or int(match[2], 16) == 0:
        raise ValueError('one valid W3C version00 traceparent required')
    return {'trace_id': match[1], 'parent_id': match[2], 'flags': int(match[3], 16)}


def ntp_reference(t1, t2, t3, t4):
    values = [Fraction(x) for x in (t1, t2, t3, t4)]
    if values[3] < values[0] or values[2] < values[1]:
        raise ValueError('NTP timestamps reverse within a clock domain')
    delay = (values[3] - values[0]) - (values[2] - values[1])
    if delay < 0:
        raise ValueError('negative NTP roundtrip delay')
    theta = ((values[1] - values[0]) + (values[2] - values[3])) / 2
    return {'offset_ns': str(theta), 'roundtrip_ns': str(delay),
            'offset_interval_ns': [str(theta - delay / 2), str(theta + delay / 2)],
            'assumption': 'nonnegative forward/reverse network delay, same timestamp scale and era; no unobserved symmetry assumption'}


def frame_accounting(sent, received, window=None):
    if not 16 <= len(sent) <= 768 or [row.get('sequence') for row in sent] != list(range(len(sent))):
        raise ValueError('complete unique bounded emitted frame schedule required')
    if any(type(row.get('bytes')) is not int or row['bytes'] != row.get('frame_bytes') or row.get('send_errno') is not None for row in sent):
        raise ValueError('unaccepted native send cannot become an emitted-frame trial')
    if window is not None and any(row.get('model_context') != ('unicast','broadcast','otherhost')[index%3] for index,row in enumerate(sent)):
        raise ValueError('native frame destination context differs from its declared emitted schedule')
    observed, mac = Counter(), Counter()
    context_mac = {context:Counter() for context in ('unicast','broadcast','otherhost')}
    for row in received:
        frame = base64.b64decode(row['frame_b64'], validate=True)
        if len(frame) < 50 or frame[12:14] != bytes.fromhex('88b5'):
            raise ValueError('unadmitted Ethernet type/size')
        sequence = int.from_bytes(frame[14:18], 'big')
        if sequence not in range(len(sent)) or len(frame) != sent[sequence]['frame_bytes'] or hashlib.sha256(frame).hexdigest() != sent[sequence]['frame_sha256']:
            raise ValueError('unexpected or corrupted Ethernet payload')
        if window is None or int(window['start_monotonic_ns']) <= int(row['observed_monotonic_ns']) <= int(window['deadline_monotonic_ns']):
            observed[sequence] += 1
        mac[row['packet_type']] += 1
        if window is not None:
            context_mac[sent[sequence]['model_context']][str(row['packet_type'])] += 1
    complete = window is not None and window.get('drain_complete') is True and window.get('socket_drops') == 0
    complete = complete and window.get('socket_packets') == len(received) + window.get('late_frame_count', 0)
    def admitted(row):
        return complete and int(window['start_monotonic_ns']) <= int(row['start_monotonic_ns']) <= int(row['end_monotonic_ns']) <= int(window['deadline_monotonic_ns'])
    return {'observations': [{'sequence': index, 'receive_count': observed[index],
                             **({'model_context':row['model_context'], 'classification_admitted':admitted(row)} if window is not None else {})}
                            for index,row in enumerate(sent)],
            'observer_complete':complete,
            'context_packet_types':{context:dict(counts) for context,counts in context_mac.items()},
            'duplicate_sequences': [index for index, count in observed.items() if count > 1],
            'packet_types': dict(mac), 'emitted_count': len(sent), 'received_count': sum(observed.values()),
            'missing_count': sum(not observed[index] for index in range(len(sent)))}


def parse_ycsb_trace(text):
    result = []
    for line in text.splitlines():
        if not line.startswith('GNN_TRACE\t'):
            continue
        fields = line.split('\t')
        if len(fields) != 4 or fields[1] not in ('R', 'W') or not fields[2].isalnum():
            raise ValueError('unsupported native YCSB trace operation')
        value = base64.b64decode(fields[3], validate=True).hex()
        result.append({'operation': fields[1], 'key': fields[2], 'value_hex': value})
    if not result:
        raise ValueError('native YCSB emitted no admitted trace')
    return result


def reference_replay(trace):
    state, rows = {}, []
    for index, row in enumerate(trace):
        kind, key = row['operation'], row['key']
        if kind == 'W':
            state[key] = row['value_hex']
            status, value = 0, ''
        elif kind == 'R':
            status, value = (0, state[key]) if key in state else (1, '')
        else:
            raise ValueError('unsupported trace replay operation')
        rows.append({'index': index, 'operation': kind, 'key': key, 'status_code': status, 'value_hex': value})
    return rows



def dns_question_without_edns(packet):
    """Admit one ordinary question and at most one complete EDNS0 OPT record."""
    import struct

    if not 12 <= len(packet) <= 4096:
        raise ValueError('bounded DNS wire question required')
    identity, flags, qd, an, ns, ar = struct.unpack('!6H', packet[:12])
    if qd != 1 or an or ns or ar not in (0, 1):
        raise ValueError('one DNS question and at most one EDNS OPT required')
    offset = 12
    while True:
        if offset >= len(packet):
            raise ValueError('truncated DNS question name')
        size = packet[offset]
        offset += 1
        if size == 0:
            break
        if size > 63 or offset + size > len(packet):
            raise ValueError('compressed or truncated question labels unsupported')
        offset += size
    end = offset + 4
    if end > len(packet):
        raise ValueError('truncated DNS question type/class')
    if ar:
        tail = packet[end:]
        if len(tail) < 11 or tail[0] != 0:
            raise ValueError('complete root EDNS OPT required')
        typ, size, ttl, length = struct.unpack('!HHIH', tail[1:11])
        if typ != 41 or not 512 <= size <= 4096 or (ttl >> 16) & 0xff or len(tail) != 11 + length:
            raise ValueError('only bounded EDNS version0 OPT admitted')
    elif end != len(packet):
        raise ValueError('unaccounted DNS wire bytes')
    return struct.pack('!6H', identity, flags, 1, 0, 0, 0) + packet[12:end], bool(ar)


def _dns_wire_name(packet, offset, suffixes):
    """Decode one name, admitting compression only to prior name boundaries."""
    labels, positions = [], []
    while True:
        if offset >= len(packet):
            raise ValueError('truncated DNS name')
        size = packet[offset]
        positions.append((offset, len(labels)))
        if size & 0xc0 == 0xc0:
            if offset + 2 > len(packet):
                raise ValueError('truncated DNS compression pointer')
            target = ((size & 0x3f) << 8) | packet[offset + 1]
            # RFC1035 compression refers to a prior occurrence. Restricting
            # targets to fully decoded boundaries also excludes header/data
            # references, forward/self references and compression cycles.
            if target >= offset or target not in suffixes:
                raise ValueError('DNS compression target is not a prior name boundary')
            labels.extend(suffixes[target])
            offset += 2
            break
        if size & 0xc0:
            raise ValueError('unsupported DNS label encoding')
        offset += 1
        if size == 0:
            break
        if offset + size > len(packet):
            raise ValueError('truncated DNS label')
        labels.append(packet[offset:offset + size].lower())
        offset += size
        if 1 + sum(1 + len(label) for label in labels) > 255:
            raise ValueError('expanded DNS name exceeds 255 octets')
    if 1 + sum(1 + len(label) for label in labels) > 255:
        raise ValueError('expanded DNS name exceeds 255 octets')
    for position, index in positions:
        suffixes[position] = tuple(labels[index:])
    return tuple(labels), offset


def _dns_wire_opt(packet, offset):
    """Read one root-owned EDNS0 pseudo-RR and structurally bounded options."""
    import struct

    if offset + 11 > len(packet) or packet[offset] != 0:
        raise ValueError('complete uncompressed root EDNS OPT required')
    kind, payload_size, ttl, length = struct.unpack_from('!HHIH', packet, offset + 1)
    if kind != 41 or not 512 <= payload_size <= 4096:
        raise ValueError('only bounded EDNS OPT admitted in additional section')
    if ttl >> 24 or (ttl >> 16) & 0xff or ttl & 0x7fff:
        raise ValueError('only EDNS0 with zero extended RCODE and reserved flags admitted')
    offset += 11
    end, options = offset + length, []
    if end > len(packet):
        raise ValueError('truncated EDNS OPT RDATA')
    while offset < end:
        if offset + 4 > end:
            raise ValueError('truncated EDNS option header')
        code, size = struct.unpack_from('!HH', packet, offset)
        offset += 4
        if offset + size > end:
            raise ValueError('truncated EDNS option data')
        options.append({'code':code, 'data_hex':packet[offset:offset + size].hex()})
        offset += size
    return {'udp_payload_size':payload_size, 'dnssec_ok':bool(ttl & 0x8000), 'options':options}, end


def _dns_a_message(packet, *, response):
    """Admit the selected one-question A/IN wire profile, not general DNS."""
    import struct

    if type(packet) is not bytes or not 12 <= len(packet) <= 4096:
        raise ValueError('bounded immutable DNS wire message required')
    identity, flags, qd, an, ns, ar = struct.unpack_from('!6H', packet)
    if qd != 1 or an != int(response) or ns != 0 or ar not in (0, 1):
        raise ValueError('one A/IN question, selected answer count and optional OPT required')
    if bool(flags & 0x8000) != response or flags & (0x7800 | 0x0200 | 0x0040 | 0x000f):
        raise ValueError('ordinary complete DNS query/success response required')
    if not response and flags & (0x0400 | 0x0080):
        raise ValueError('response-only DNS flags in query')
    suffixes = {}
    question, offset = _dns_wire_name(packet, 12, suffixes)
    if not question or offset + 4 > len(packet):
        raise ValueError('complete non-root DNS question required')
    if struct.unpack_from('!HH', packet, offset) != (1, 1):
        raise ValueError('only A/IN DNS question admitted')
    offset += 4
    answer = None
    if response:
        owner, offset = _dns_wire_name(packet, offset, suffixes)
        if owner != question or offset + 10 > len(packet):
            raise ValueError('complete DNS answer matching question owner required')
        kind, klass, ttl, length = struct.unpack_from('!HHIH', packet, offset)
        offset += 10
        if kind != 1 or klass != 1 or length != 4 or offset + length > len(packet):
            raise ValueError('one complete four-octet A/IN answer required')
        answer = {'ttl_seconds':ttl, 'address':'.'.join(str(value) for value in packet[offset:offset + 4])}
        offset += length
    opt = None
    if ar:
        opt, offset = _dns_wire_opt(packet, offset)
    if offset != len(packet):
        raise ValueError('unaccounted DNS wire bytes')
    return {'transaction_id':identity, 'flags':flags, 'question':question, 'answer':answer, 'edns':opt}


def dns_a_response_reference(query_packet, response_packet, *, expected_name):
    """Independently decode the admitted S08 origin query/response pair.

    RFC 1035 sections 4.1.1-4.1.4 and RFC 6891 sections 6.1.2-6.1.3
    define the wire fields. This bounded profile admits one ordinary A/IN
    question and one matching A/IN answer, no authority RRs, and at most
    one root EDNS0 OPT per message. EDNS options are retained structurally;
    no option, DNSSEC, CNAME, arbitrary RR or general resolver claim follows.
    Reserved EDNS flags are outside this selected profile, rather than a
    claim that a general RFC6891 receiver must reject unknown flags.
    It consumes wire bytes only, never generator or freshness metadata.
    """
    if type(expected_name) is not str:
        raise ValueError('exact expected DNS hostname required')
    try:
        labels = tuple(label.encode('ascii').lower() for label in expected_name.removesuffix('.').split('.'))
    except UnicodeEncodeError as error:
        raise ValueError('ASCII DNS hostname required by selected profile') from error
    if not labels or any(not 1 <= len(label) <= 63 for label in labels) or 1 + sum(1 + len(label) for label in labels) > 255:
        raise ValueError('bounded nonempty DNS hostname required')
    query = _dns_a_message(query_packet, response=False)
    response = _dns_a_message(response_packet, response=True)
    if (query['transaction_id'] != response['transaction_id'] or query['question'] != labels
        or response['question'] != labels or (query['flags'] & 0x0100) != (response['flags'] & 0x0100)
        or (query['edns'] is None) != (response['edns'] is None)):
        raise ValueError('DNS response transaction/question/recursion/EDNS binding differs')
    return {'transaction_id':query['transaction_id'], 'name':'.'.join(label.decode('ascii') for label in labels),
            **response['answer'], 'query_edns':query['edns'], 'response_edns':response['edns']}


def ping_echo_accounting(text, expected):
    """Count native replies by sequence only after exact transmitted accounting."""
    summary = re.findall(r'([0-9]+) packets transmitted, ([0-9]+) received', text)
    if len(summary) != 1 or int(summary[0][0]) != expected:
        raise ValueError('complete native ICMP transmitted-packet denominator required')
    replies = Counter(int(value) for value in re.findall(r'^[0-9]+ bytes from [^\n]*icmp_seq=([0-9]+)[^\n]*$', text, re.MULTILINE))
    if any(index not in range(1, expected + 1) for index in replies) or sum(replies.values()) != int(summary[0][1]):
        raise ValueError('native echo identities disagree with received packet accounting')
    return [{'sequence': index, 'reply_count': replies[index], 'expected_reply_count': 1}
            for index in range(1, expected + 1)]


def tcp_info_retransmissions(raw):
    """Independent Linux UAPI prefix decoder:8 bytes plus24 uint32 fields."""
    import struct
    if not isinstance(raw, bytes) or len(raw) < 104:
        raise ValueError('complete admitted Linux tcp_info counter prefix required')
    # v6.8 include/uapi/linux/tcp.h: tcpi_total_retrans is uint32 at100.
    return struct.unpack_from('=I', raw, 100)[0]


def bgp_policy_reference(prefixes, *, permit):
    import ipaddress
    admitted = ipaddress.ip_network(permit, strict=True)
    return sorted(str(network) for value in prefixes if (network := ipaddress.ip_network(value, strict=True)) == admitted)
