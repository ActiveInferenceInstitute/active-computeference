"""Real OTel W3C HTTP propagation with independently retained created IDs."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import random
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .oracles import export_accounting, parse_traceparent


def collect(path, run, *, seed, trials, workload=None):
    from active_computeference.native.probes import ProbeUnavailable

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
        from opentelemetry.sdk.trace.id_generator import IdGenerator
        from opentelemetry.sdk.trace.sampling import ALWAYS_OFF, ALWAYS_ON
        from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    except ImportError as error:
        raise ProbeUnavailable('native opentelemetry SDK unavailable; no substitute tracing implementation') from error
    sequence, created, exports, carriers, server_rows = 0, [], [], [], []
    lock = threading.Lock()
    losses = random.Random(seed + 10000)
    drop_probability = (workload or {}).get('mixture_probability', .25)
    drop_ids = set()

    class KnownIdGenerator(IdGenerator):
        def generate_span_id(self):
            nonlocal sequence
            with lock:
                sequence += 1
                value = int.from_bytes(hashlib.sha256(f'span:{seed}:{sequence}'.encode()).digest()[:8], 'big') or 1
                identity = f'{value:016x}'
                created.append(identity)
                if losses.random() < drop_probability:
                    drop_ids.add(identity)
                return value

        def generate_trace_id(self):
            return int.from_bytes(hashlib.sha256(f'trace:{seed}:{sequence}'.encode()).digest()[:16], 'big') or 1

        def is_trace_id_random(self):
            return False

    class RetainedExporter(SpanExporter):
        def export(self, spans):
            with lock:
                for span in spans:
                    identity = f'{span.context.span_id:016x}'
                    if identity not in drop_ids:
                        exports.append({'span_id': identity, 'trace_id': f'{span.context.trace_id:032x}',
                                        'parent_id': f'{span.parent.span_id:016x}' if span.parent else None,
                                        'start_unix_ns': str(span.start_time), 'end_unix_ns': str(span.end_time),
                                        'name': span.name})
            return SpanExportResult.SUCCESS

        def shutdown(self):
            return None

    provider = TracerProvider(id_generator=KnownIdGenerator(), sampler=ALWAYS_ON, shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(RetainedExporter()))
    tracer, propagator = provider.get_tracer('computeference.network-trials'), TraceContextTextMapPropagator()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_GET(self):
            carrier = {'traceparent': self.headers.get('traceparent', '')}
            remote = propagator.extract(carrier)
            before = time.monotonic_ns()
            with tracer.start_as_current_span('server', context=remote) as span:
                context = span.get_span_context()
                server_rows.append({'wire': carrier, 'span_id': f'{context.span_id:016x}',
                                    'trace_id': f'{context.trace_id:032x}',
                                    'start_monotonic_ns': str(before), 'end_monotonic_ns': str(time.monotonic_ns())})
                self.send_response(200)
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'OK')

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)
    thread.start()
    client_rows = []
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for index in range(trials):
            before = time.monotonic_ns()
            with tracer.start_as_current_span('client') as span:
                carrier = {}
                propagator.inject(carrier)
                parsed = parse_traceparent(carrier['traceparent'])
                carriers.append({'index': index, 'wire': carrier, 'parsed': parsed,
                                 'span_id': f'{span.get_span_context().span_id:016x}',
                                 'trace_id': f'{span.get_span_context().trace_id:032x}'})
                request = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/', headers=carrier)
                with opener.open(request, timeout=3) as response:
                    body, status = response.read(3), response.status
                client_rows.append({'index': index, 'status': status, 'body_sha256': hashlib.sha256(body).hexdigest(),
                                    'start_monotonic_ns': str(before), 'end_monotonic_ns': str(time.monotonic_ns())})
        drained = provider.force_flush(timeout_millis=1000)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        provider.shutdown()
    accounting = export_accounting(created, [row['span_id'] for row in exports])
    roles = {row['span_id']:('client',row['index']) for row in carriers}
    roles.update({row['span_id']:('server',index) for index,row in enumerate(server_rows)})
    for row in accounting['observations']:
        role, request_index = roles[row['span_id']]
        row.update(model_context=role, request_index=request_index,
                   dependence_id=f'http-request:{seed}:{request_index}')
    correlation_errors = []
    exported_by_id = {row['span_id']: row for row in exports}
    for expected, observed in zip(carriers, server_rows, strict=True):
        parsed = parse_traceparent(observed['wire']['traceparent'])
        if parsed['trace_id'] != expected['trace_id'] or parsed['parent_id'] != expected['span_id'] or observed['trace_id'] != expected['trace_id']:
            correlation_errors.append({'client': expected, 'server': observed})
        exported = exported_by_id.get(observed['span_id'])
        if exported is not None and exported['parent_id'] != expected['span_id']:
            correlation_errors.append({'exported_parent': exported, 'client': expected})
    # A distinct configured ALWAYS_OFF provider tests actual SDK sampling. Its
    # missing exports are not mixed into the admitted ALWAYS_ON/drop workload.
    off_provider = TracerProvider(sampler=ALWAYS_OFF, shutdown_on_exit=False)
    off_spans = []

    class SamplingExporter(SpanExporter):
        def export(self, spans):
            off_spans.extend(spans)
            return SpanExportResult.SUCCESS

        def shutdown(self):
            return None

    off_provider.add_span_processor(SimpleSpanProcessor(SamplingExporter()))
    with off_provider.get_tracer('sampling-negative').start_as_current_span('not-sampled') as span:
        off_recording, off_sampled = span.is_recording(), span.get_span_context().trace_flags.sampled
    off_provider.force_flush(timeout_millis=1000)
    off_provider.shutdown()
    invalid_wire = {'traceparent': '00-' + '0' * 32 + '-' + '1' * 16 + '-01'}
    invalid_context = trace.get_current_span(propagator.extract(invalid_wire)).get_span_context()
    # Separate fresh SDK provider and denominators for observation overhead.
    # Each paired block runs the same hash workload with randomized order; retain
    # signed timing differences, never clip negative scheduler/measurement noise.
    overhead_provider = TracerProvider(sampler=ALWAYS_ON, shutdown_on_exit=False)
    overhead_tracer = overhead_provider.get_tracer('paired-overhead')
    overhead_rng, overhead_rows = random.Random(seed + 20000), []
    checksum_payload = bytes(range(256)) * 4
    for block in range(24):
        modes = ['plain', 'sdk']
        overhead_rng.shuffle(modes)
        for order, mode in enumerate(modes):
            monotonic_before, realtime_before, cpu_before = time.monotonic_ns(), time.time_ns(), time.process_time_ns()
            digests = []
            for index in range(32):
                if mode == 'sdk':
                    with overhead_tracer.start_as_current_span('known-hash'):
                        digests.append(hashlib.sha256(checksum_payload).hexdigest())
                else:
                    digests.append(hashlib.sha256(checksum_payload).hexdigest())
            cpu_after, realtime_after, monotonic_after = time.process_time_ns(), time.time_ns(), time.monotonic_ns()
            overhead_rows.append({'block': block, 'order': order, 'mode': mode, 'iterations': 32,
                                  'monotonic_start_ns': str(monotonic_before), 'monotonic_end_ns': str(monotonic_after),
                                  'realtime_start_ns': str(realtime_before), 'realtime_end_ns': str(realtime_after),
                                  'process_cpu_ns': str(cpu_after - cpu_before),
                                  'checksum_vector_sha256': hashlib.sha256(''.join(digests).encode()).hexdigest()})
    overhead_provider.shutdown()
    result = {'observations': accounting['observations'], 'accounting': accounting, 'created_span_ids': created,
              'configured_drop_ids': sorted(drop_ids), 'exported_spans': exports, 'carriers': carriers,
              'server_observations': server_rows, 'client_observations': client_rows, 'drain_complete': drained,
              'propagation_errors': correlation_errors,
              'sampling_negative': {'recording': off_recording, 'sampled': bool(off_sampled), 'exported_count': len(off_spans)},
              'sdk_version': importlib.metadata.version('opentelemetry-sdk'),
              'paired_overhead': overhead_rows,
              'invalid_w3c_negative': {'wire': invalid_wire, 'native_context_valid': invalid_context.is_valid, 'native_trace_id': str(invalid_context.trace_id), 'native_span_id': str(invalid_context.span_id)},
              'measurement_role': 'actual SDK span identities and drained synchronous exporter receipts over loopback HTTP',
              'oracle_role': 'independent version00 W3C wire parser and set/multiplicity accounting over created identities',
              'clock_policy': 'SDK Unix timestamps retained separately from monotonic HTTP brackets; no unsampled inter-host offset claim',
              'observation_overhead': '24 randomized paired same-hash workload blocks compare plain versus fresh ALWAYS_ON SDK spans; raw signed timings retain scheduler/observer costs. No-exporter SDK overhead is separate from the W3C HTTP/export-loss pipeline and is not a production exporter cost estimate',
              'oracle_limits': 'one Python SDK and one project exporter; no independent collector implementation or production loss incidence',
              'native_measurement_complete': drained and len(created) == 2 * trials}
    (path / 'telemetry-result.json').write_text(json.dumps(result, sort_keys=True))
    return result
