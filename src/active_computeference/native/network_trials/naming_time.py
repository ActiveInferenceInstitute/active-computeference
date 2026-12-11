"""Controlled dnsmasq cache and chronyd NTP, with exact wire/clock evidence."""
from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

from active_computeference.native.distributed import _stop
from active_computeference.native.request_fixture import dns_reply

from .contracts import DNS_EXPIRY_DESIGN
from .oracles import dns_question_without_edns
from .semantics import dns_freshness


def _port(udp=False):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def collect(path, run, *, seed, trials, workload=None, toolset=None):
    from active_computeference.native.probes import ProbeUnavailable

    if toolset is None:
        raise ProbeUnavailable('explicit admitted or development toolset required')
    dnsmasq = Path(toolset['paths']['dnsmasq'])
    dig = shutil.which('dig')
    if not dnsmasq.is_file() or not dig:
        raise ProbeUnavailable('exact private dnsmasq, chronyd and dig are required for naming/time trials')
    origin = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    origin.bind(('127.0.0.1', 0))
    origin.settimeout(.1)
    stop, lock, upstream = threading.Event(), threading.Lock(), []
    cache_port = _port(True)
    dns_log = path / 'dnsmasq.log'
    processes, handles, commands = [], [], []

    def origin_loop():
        dropped = False
        while not stop.is_set():
            try:
                packet, peer = origin.recvfrom(4096)
                received = time.monotonic_ns()
                question, edns = dns_question_without_edns(packet)
                response, name, rcode = dns_reply(question)
                row = {'name': name, 'received_monotonic_ns': str(received), 'query_hex': packet.hex()}
                with lock:
                    upstream.append(row)
                if name.startswith('retry-') and not dropped:
                    dropped = True
                    continue
                # The explicit expiry probe is separate from statistical cache trials.
                ttl = DNS_EXPIRY_DESIGN['origin_ttl_seconds'] if name.startswith('expiry-') else 20
                if rcode == 0:
                    # One A RR ends with TYPE/CLASS/TTL/RDLENGTH/address.
                    response = response[:-10] + struct.pack('!I', ttl) + response[-6:]
                if edns:
                    response = response[:10] + struct.pack('!H', 1) + response[12:] + b'\x00' + struct.pack('!HHIH', 41, 1232, 0, 0)
                with lock:
                    row.update(ttl_seconds=ttl,response_hex=response.hex(),response_sent_monotonic_ns=str(time.monotonic_ns()))
                origin.sendto(response, peer)
            except socket.timeout:
                continue
            except ValueError as error:
                with lock:
                    upstream.append({'rejected_wire_hex': packet.hex(), 'reason': str(error)})
            except OSError:
                break

    thread = threading.Thread(target=origin_loop, daemon=True)
    thread.start()
    dns_config = path / 'dnsmasq.conf'
    dns_config.write_text('\n'.join(['no-resolv', 'no-hosts', 'bind-interfaces', 'listen-address=127.0.0.1',
                                     'port=' + str(cache_port), 'server=127.0.0.1#' + str(origin.getsockname()[1]),
                                     'cache-size=128', 'fast-dns-retry=250,4000', 'log-queries=extra', 'log-facility=' + str(dns_log),
                                     'pid-file=' + str(path / 'dnsmasq.pid'), 'user=' + __import__('pwd').getpwuid(os.getuid()).pw_name]) + '\n')
    try:
        for argv, log in (([str(dnsmasq), '--keep-in-foreground', '--conf-file=' + str(dns_config)], path / 'dnsmasq.stderr'),):
            handle = log.open('w')
            handles.append(handle)
            processes.append(subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=handle, stderr=handle, start_new_session=True))
        time.sleep(.2)
        if any(process.poll() is not None for process in processes):
            raise RuntimeError('controlled DNS/NTP daemon failed to start')

        def query(name, *, retry_window=False):
            started = time.monotonic_ns()
            with lock:
                before = sum(row.get('name') == name for row in upstream)
            result = run([dig, '@127.0.0.1', '-p', str(cache_port), name, 'A', '+noedns', '+time=2' if retry_window else '+time=1', '+tries=3' if retry_window else '+tries=2'], timeout=7 if retry_window else 4, cwd=path)
            commands.append(result)
            (path / ('naming-command-' + str(len(commands)) + '.json')).write_text(json.dumps(result, sort_keys=True))
            with lock:
                after = sum(row.get('name') == name for row in upstream)
                origin_rows = [dict(row) for row in upstream if row.get('name') == name]
            observed_ns = time.monotonic_ns()
            if result.get('outcome') != 'passed' or result.get('output_truncated') is not False:
                raise RuntimeError('native DNS client incomplete')
            from active_computeference.native.request_composition import parse_dig
            decoded = parse_dig(result['stdout'])
            if decoded != {'rcode': 0, 'addresses': ['127.0.0.1']}:
                raise ValueError('controlled DNS result differs from independent A/IN reference')
            return {'hostname': name, 'upstream_query_count': after - before, 'dig': result, 'decoded': decoded,
                    'query_start_monotonic_ns':str(started), 'query_end_monotonic_ns':str(observed_ns),
                    **dns_freshness(result['stdout'],observed_ns=observed_ns,origin_rows=origin_rows)}

        primes = []
        rng, observed = random.Random(seed), []
        schedule = [(context,index) for context in ('warm','cold') for index in range(trials)]
        rng.shuffle(schedule)
        for context,index in schedule:
            name = f'{context}-{seed}-{index}.gnn.test'
            if context == 'warm':
                primes.append(query(name))
            row = query(name)
            row['model_context'] = context
            observed.append(row)
        expiry_name = f'expiry-{seed}-{uuid4().hex}.gnn.test'
        expiry = [query(expiry_name), query(expiry_name)]
        # A confirmed prime completion is after the cache insertion. Its end
        # gives a conservative origin for the bounded cold-probe start window.
        due = int(expiry[0]['query_end_monotonic_ns']) + DNS_EXPIRY_DESIGN['cold_start_min_after_prime_end_ns']
        while (remaining := due - time.monotonic_ns()) > 0:
            time.sleep(remaining / 1_000_000_000)
        expiry.append(query(expiry_name))
        retry = query(f'retry-{seed}.gnn.test', retry_window=True)
        action = Path('/usr/local/sbin/computeference-network-action')
        if not action.is_file() or action.is_symlink():
            raise ProbeUnavailable('reviewed fixed NTP action is not provisioned')
        action_before = hashlib.sha256(action.read_bytes()).hexdigest()
        ntp_receipt = run(['/usr/bin/sudo', '-n', str(action), 'ntp', _group_for_seed(seed)], timeout=90, cwd=path)
        commands.append(ntp_receipt)
        (path / ('naming-command-' + str(len(commands)) + '.json')).write_text(json.dumps(ntp_receipt, sort_keys=True))
        try:
            ntp = json.loads(ntp_receipt['stdout'])
        except (ValueError,KeyError):
            ntp = {'status':'failed','reason':'fixed NTP action returned no complete structured result'}
        ntp_witness = {'action_receipt':ntp_receipt,'result':ntp,
                       'action_identity':{'before':action_before,'after':hashlib.sha256(action.read_bytes()).hexdigest()}}
        from .conformance import _ntp_envelope
        try:
            ntp_complete = _ntp_envelope({'group':_group_for_seed(seed),'ntp_witness':ntp_witness,'ntp':ntp})
        except (ValueError,KeyError,TypeError,IndexError):
            ntp_complete = False
        return {'observations': [{'upstream_query_count': row['upstream_query_count'], 'model_context':row['model_context'],
                                 'classification_admitted':row['freshness_admitted'], 'hostname':row['hostname'],
                                 'answer_ttl_seconds':row['answer_ttl_seconds'],'origin_age_ns':row['origin_age_ns']} for row in observed],
                'queries': observed, 'priming': primes, 'expiry': expiry, 'retry': retry,
                'upstream': upstream, 'ntp': ntp, 'ntp_witness':ntp_witness,'group':_group_for_seed(seed),'commands': commands,
                'dns_log': dns_log.read_text() if dns_log.exists() else None,
                'ntp_measurement_complete':ntp_complete,
                'configuration': {'dns': dns_config.read_text(), 'ntp': ntp.get('observations', {}).get('configuration'),
                                  'dns_cache_expiry': dict(DNS_EXPIRY_DESIGN)},
                'native_measurement_complete':ntp_complete,
                'clock_perturbation': ntp.get('observations', {}).get('clock_perturbation'),
                'oracle_role': 'independent upstream query counts/retained DNS wire, exact NTP four-timestamp interval calculation',
                'scope': 'controlled dnsmasqcache and chronydlocal-reference NTP on guest high ports; no production resolver or physical clock accuracy claim'}
    finally:
        (path / 'dns-origin-ledger.json').write_text(json.dumps(upstream, sort_keys=True))
        for process in processes:
            _stop(process)
        for handle in handles:
            handle.close()
        stop.set()
        origin.close()
        thread.join(timeout=1)


def _group_for_seed(seed):
    from .contracts import GROUP_SEEDS
    return next(name for name, value in GROUP_SEEDS.items() if value == seed)
