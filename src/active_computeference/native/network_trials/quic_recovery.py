"""Native quiche/aioquic HTTP3 streams under migration and UDP loss.

Only fixed local targets are constructed. The loss relay records packet hashes
and precise direction/endpoint receipts; it never supplies application results.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
import json
import shutil
import time
from collections import Counter
from pathlib import Path

from active_computeference.native.distributed import redact_quic_tokens

from .semantics import quic_stream_observation


def payload(seed, index, size):
    header = f'computeference-quic:{seed}:{index}:'.encode()
    body = hashlib.sha256(header).hexdigest().encode()
    return header + (body * ((size + len(body) - 1) // len(body)))[:size]


def _qlogs(directory):
    result, frame_counts, event_counts = [], Counter(), Counter()
    for file in sorted(directory.glob('*')):
        if file.suffix not in ('.qlog', '.sqlog') or file.stat().st_size > 8 * 1024 * 1024:
            continue
        raw = file.read_bytes()
        if file.suffix == '.qlog':
            value = json.loads(raw)
            events = [event for trace in value.get('traces', []) for event in trace.get('events', [])]
        else:
            value = [json.loads(record) for record in raw.decode().split('\x1e') if record.strip()]
            events = [event for event in value if isinstance(event, dict) and 'name' in event]
        safe, omitted = redact_quic_tokens(value)
        for event in events:
            if not isinstance(event, dict):
                continue
            event_counts[event.get('name', 'unknown')] += 1
            for frame in event.get('data', {}).get('frames', []):
                frame_counts[frame.get('frame_type', 'unknown')] += 1
        result.append({'name': file.name, 'private_original_sha256': hashlib.sha256(raw).hexdigest(),
                       'bytes': len(raw), 'credential_omitted_paths': omitted, 'qlog': safe,
                       'raw_credentials_exported': False})
    return {'traces': result, 'frame_counts': dict(frame_counts), 'event_counts': dict(event_counts)}


def collect(path, run, *, seed, trials, workload=None):
    from active_computeference.native.probes import ProbeUnavailable, _certificate

    try:
        from aioquic.asyncio import QuicConnectionProtocol, serve
        from aioquic.h3.connection import H3Connection
        from aioquic.h3.events import HeadersReceived
        from aioquic.quic.configuration import QuicConfiguration
        from aioquic.quic.events import ProtocolNegotiated
        from aioquic.quic.logger import QuicFileLogger
    except ImportError as error:
        raise ProbeUnavailable('native aioquic unavailable; quiche is never replaced by another client') from error
    peer = shutil.which('quiche-client')
    if not peer:
        raise ProbeUnavailable('independent native quiche-client unavailable')
    certificate, key = _certificate(path, lambda argv, **kw: run(argv, cwd=path, **kw))
    # The declared minimum applies independently to every impairment context.
    count = trials
    size = (workload or {}).get('quic_payload_bytes', 1024 + (seed % 8) * 128)
    expected = {f's{index:03}': payload(seed, index, size) for index in range(count)}
    peer_sha = hashlib.sha256(Path(peer).resolve().read_bytes()).hexdigest()
    all_cases, observations = [], []

    async def one_case(name, migration, loss):
        directory = path / name
        directory.mkdir()
        qlog, responses = directory / 'qlog', directory / 'responses'
        qlog.mkdir()
        responses.mkdir()
        packets, paths, requests, relay_rows = [], set(), [], []
        tasks = set()

        class Protocol(QuicConnectionProtocol):
            http = None

            def datagram_received(self, data, address):
                paths.add(address)
                packets.append({'peer': list(address), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                                'monotonic_ns': str(time.monotonic_ns())})
                return super().datagram_received(data, address)

            def quic_event_received(self, event):
                if isinstance(event, ProtocolNegotiated):
                    self.http = H3Connection(self._quic)
                if self.http is None:
                    return
                for http_event in self.http.handle_event(event):
                    if isinstance(http_event, HeadersReceived):
                        headers = dict(http_event.headers)
                        resource = headers.get(b':path', b'').decode().removeprefix('/')
                        body = expected.get(resource)
                        requests.append({'stream_id': http_event.stream_id, 'resource': resource,
                                         'monotonic_ns': str(time.monotonic_ns())})
                        if body is None:
                            self.http.send_headers(http_event.stream_id, [(b':status', b'404')], end_stream=True)
                        else:
                            self.http.send_headers(http_event.stream_id, [(b':status', b'200'), (b'content-length', str(len(body)).encode())])
                            self.http.send_data(http_event.stream_id, body, end_stream=True)
                self.transmit()

        configuration = QuicConfiguration(is_client=False, alpn_protocols=['h3'], quic_logger=QuicFileLogger(str(qlog)),
                                          max_data=8 * 1024 * 1024, max_stream_data=1024 * 1024)
        configuration.load_cert_chain(str(certificate), str(key))
        server = await serve('127.0.0.1', 0, configuration=configuration, create_protocol=Protocol)
        server_address = server._transport.get_extra_info('sockname')
        relay, upstreams, destination = None, {}, server_address
        dropped = False
        creating = asyncio.Lock()

        class Upstream(asyncio.DatagramProtocol):
            def __init__(self, client):
                self.client = client

            def datagram_received(self, data, address):
                nonlocal dropped
                should_drop = loss and not dropped
                dropped = dropped or should_drop
                relay_rows.append({'direction': 'server-to-client', 'client': list(self.client), 'server': list(address),
                                   'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data),
                                   'dropped': should_drop, 'monotonic_ns': str(time.monotonic_ns())})
                if not should_drop:
                    relay.sendto(data, self.client)

        class Relay(asyncio.DatagramProtocol):
            def datagram_received(self, data, address):
                async def route():
                    async with creating:
                        if address not in upstreams:
                            transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: Upstream(address), local_addr=('127.0.0.1', 0))
                            upstreams[address] = transport
                    transport = upstreams[address]
                    relay_rows.append({'direction': 'client-to-server', 'client': list(address),
                                       'forwarding_source': list(transport.get_extra_info('sockname')),
                                       'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data),
                                       'dropped': False, 'monotonic_ns': str(time.monotonic_ns())})
                    transport.sendto(data, server_address)
                task = asyncio.create_task(route())
                tasks.add(task)
                task.add_done_callback(tasks.discard)

        if loss:
            relay, _ = await asyncio.get_running_loop().create_datagram_endpoint(Relay, local_addr=('127.0.0.1', 0))
            destination = relay.get_extra_info('sockname')
        urls = [f'https://localhost:{destination[1]}/{resource}' for resource in expected]
        command = ['/usr/bin/env', '-u', 'SSLKEYLOGFILE', 'RUST_LOG=info', 'QLOGDIR=' + str(qlog), peer,
                   '--http-version', 'HTTP/3', '--wire-version', '1', '--idle-timeout', '4000',
                   '--trust-origin-ca-pem', str(certificate), '--connect-to', f'127.0.0.1:{destination[1]}',
                   '--dump-responses', str(responses), '--enable-active-migration']
        if migration:
            command.append('--perform-migration')
        command.extend(urls)
        exact_completions = {}
        try:
            native_job = asyncio.create_task(asyncio.to_thread(run, command, cwd=path, timeout=12, output_limit=1048576))
            while True:
                for resource, reference in expected.items():
                    file = responses/resource
                    if resource not in exact_completions and file.is_file() and not file.is_symlink() and file.read_bytes() == reference:
                        exact_completions[resource] = time.monotonic_ns()
                latest_deadline = max((int(row['monotonic_ns'])+4_000_000_000 for row in requests), default=0)
                if native_job.done() and (not requests or time.monotonic_ns() >= latest_deadline):
                    break
                await asyncio.sleep(.01)
            receipt = await native_job
        finally:
            server.close()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if relay is not None:
                relay.close()
            for transport in upstreams.values():
                transport.close()
            await asyncio.sleep(.05)
        received = []
        by_resource = {row['resource']:row for row in requests}
        session_id = 'quiche-session:' + path.name + ':' + name
        for resource, reference in expected.items():
            file = responses / resource
            body = file.read_bytes() if file.is_file() and not file.is_symlink() else None
            request = by_resource.get(resource)
            received.append(quic_stream_observation(context=name, session_id=session_id, resource=resource,
                request=request, body=body, reference=reference, observed_ns=time.monotonic_ns(),
                deadline_ns=int(request['monotonic_ns'])+4_000_000_000 if request else 0,
                exact_completion_ns=exact_completions.get(resource)))
        return {'case_id': name, 'migration_requested': migration, 'controlled_drop_requested': loss,
                'client_receipt': receipt, 'native_server_requests': requests, 'server_peer_paths': [list(row) for row in sorted(paths)],
                'native_packets': packets, 'loss_relay': relay_rows, 'controlled_dropped_datagrams': sum(row['dropped'] for row in relay_rows),
                'received': received, 'qlogs': _qlogs(qlog),
                'byte_mismatch_count': sum(row['native_body_sha256'] != row['reference_sha256'] for row in received)}

    async def campaign():
        for name, migration, loss in (('baseline', False, False), ('migration', True, False), ('loss', False, True), ('migration-loss', True, True)):
            case = await asyncio.wait_for(one_case(name, migration, loss), timeout=17)
            all_cases.append(case)
            observations.extend(case['received'])

    asyncio.run(campaign())
    # Missing native files are explicit unknown observations. Do not manufacture
    # a0-byte read when the native client never created a response artifact.
    complete = len(observations) == 4 * count
    return {'observations': observations, 'cases': all_cases, 'native_measurement_complete': complete,
            'quiche_binary_sha256': peer_sha, 'quiche_binary_unchanged': peer_sha == hashlib.sha256(Path(peer).resolve().read_bytes()).hexdigest(),
            'aioquic_version': importlib.metadata.version('aioquic'), 'payload_bytes': size, 'streams_per_case': count,
            'oracle_role': 'independent expected-body bytes/digest and observed packet/path accounting across native quiche and aioquic implementations',
            'limitations': ['One declared QUIC-v1/H3 local target and controlled UDP loss; no internet or physical-network performance claim.',
                            'Each impairment context has its own GNN parameter and full requested stream count; one session per context shares dependence.',
                            'Server-observed HTTP3 request admits the stream after handshake; unobserved session admission remains missing, never a fabricated stream failure.',
                            'Exported qlogs omit ephemeral secret/token fields; original private qlog bytes remain in guest scratch.']}
