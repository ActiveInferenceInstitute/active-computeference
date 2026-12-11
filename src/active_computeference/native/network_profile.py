"""Fixed, VM-only Python 3.15 collector profiles, separate from calibration."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import sys
import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from active_computeference.evidence_references import ArtifactReference, ReferenceSet
from active_computeference.lab import is_guest
from active_computeference.paths import state_root
from active_computeference.performance.analysis import sampling_summary
from active_computeference.performance.runner import _run
from active_computeference.provenance import source_identity
from active_computeference.store import Store


class NetworkProfileArgs(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    profile_id: Literal['S04','S05','S06','S07','S08','S11','S12','S13','S14','S16']
    group: Literal['fit-01','fit-02'] = 'fit-01'
    mode: Literal['baseline','trace','memory','wall','cpu','flamegraph'] = 'trace'


def run_profile(parameters, _compiled=None):
    """Profile one actual native collection; never repeat a result as new data."""
    args = NetworkProfileArgs.model_validate(parameters)
    if not is_guest():
        return {'status':'unavailable','executed':False,'reason':'collector profiling requires the dedicated VM'}
    if sys.version_info[:2] != (3,15):
        return {'status':'unavailable','executed':False,'reason':'collector profiling requires actual CPython 3.15'}
    before = source_identity()
    directory = state_root()/'network-profiles'/uuid.uuid4().hex
    directory.mkdir(parents=True,mode=0o700)
    store, references = Store(state_root()), []

    def retain(role, value):
        key = store.publish(value)
        references.append(ArtifactReference(sha256=key,role=role))
        return key

    output = directory/'measurement.json'
    target = ['-m','active_computeference.native.network_profile_worker',args.profile_id,
              args.group,args.mode,str(output)]
    argv, raw = [sys.executable], None
    if args.mode in ('wall','cpu','flamegraph'):
        raw = directory/('sampling.html' if args.mode == 'flamegraph' else 'sampling.jsonl')
        argv += ['-m','profiling.sampling','run','--mode','cpu' if args.mode == 'cpu' else 'wall',
                 '--all-threads','--native','--realtime-stats','-r','250',
                 '--flamegraph' if args.mode == 'flamegraph' else '--jsonl','-o',str(raw)]
        if args.mode != 'cpu':
            argv += ['--blocking']
    receipt = _run(argv+target,timeout=360)
    process_artifact = retain('collector-profiler-process',receipt)
    result = {'schema_version':'active-computeference.network-profile.v1',
              'status':receipt['status'],'executed':True,'request':args.model_dump(),
              'instrumented_development':True,'source_before':before,'source_after':source_identity(),
              'process_artifact':process_artifact,'measurement':None,
              'native_collection_artifact':None,'raw_profile_artifacts':[],
              'context':{'python':sys.version,'executable_sha256':hashlib.sha256(Path(sys.executable).resolve().read_bytes()).hexdigest(),
                         'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                         'kernel':platform.release(),'machine':platform.machine(),
                         'coverage_instrumented':bool(os.environ.get('COVERAGE_PROCESS_START') or os.environ.get('COVERAGE_RUN'))},
              'measurement_contract':{'native_invocations':1,'trials':128,'warmup':None,
                                      'sampler_rate_requested_hz':250 if raw else None,
                                      'timing_scope':'one run_network_trials invocation, including lazy collector imports and native subprocess waits; top-level imports and runtime/receipt discovery excluded',
                                      'cpu_scope':'current collector Python process, separate child resource counters; descendants not sampled',
                                      'sampling_scope':'whole target Python process including imports/receipt discovery and its threads; synthetic native attribution; no native stack unwinding',
                                      'memory_scope':'Python allocator traces only; excludes native RSS and most native allocations',
                                      'comparison':'one fresh actual collection per mode; no causal speedup or overhead estimate from these unequal native runs'},
              'scientific_qualification':False,'performance_improvement_claimed':False,
              'retained_directory':str(directory)}
    if output.is_file() and not output.is_symlink() and output.stat().st_size <= 16_000_000:
        try:
            measurement = json.loads(output.read_text())
            if measurement['request'] != args.model_dump() or measurement['runtime']['version'][:4] != '3.15':
                raise ValueError('profile target/request/runtime differs')
            result['measurement'] = measurement
            native = store.artifact(measurement['native_collection_artifact'])
            references.append(ArtifactReference(sha256=measurement['native_collection_artifact'],role='instrumented native collection'))
            result['native_collection_artifact'] = measurement['native_collection_artifact']
            if native.get('status') != 'completed':
                result['status'] = native.get('status','inconclusive')
            retain('collector-profiler-measurement',measurement)
        except (KeyError,TypeError,ValueError) as error:
            result['status'], result['reason'] = 'inconclusive','invalid retained measurement: '+str(error)
    else:
        result['status'] = receipt['status'] if receipt['status'] != 'completed' else 'failed'
        result['reason'] = 'missing or oversized collector profiling measurement'
    for path in (directory/'trace.pstats',directory/'memory.snapshot',raw):
        if path is None or not path.is_file() or path.is_symlink():
            continue
        size = path.stat().st_size
        if size > 32*1024*1024:
            result['status'] = 'inconclusive'
            result.setdefault('oversized_retained_files',[]).append({'path':str(path),'bytes':size})
            continue
        payload = path.read_bytes()
        key = retain('raw collector '+path.name,{'encoding':'base64','payload':base64.b64encode(payload).decode(),
                     'path':path.name,'bytes':len(payload),'sha256':hashlib.sha256(payload).hexdigest()})
        result['raw_profile_artifacts'].append({'filename':path.name,'artifact':key,'bytes':len(payload)})
        if path.suffix == '.jsonl':
            try:
                result['sampling'] = sampling_summary(payload.decode())
                if result['sampling'].get('mode') != args.mode:
                    raise ValueError('observed sampler mode differs from the requested mode')
                if result['sampling']['samples_total'] == 0:
                    raise ValueError('zero observed sampler stacks')
            except ValueError as error:
                result['status'], result['sampling_error'] = 'inconclusive',str(error)
    if raw is not None and not raw.is_file():
        result['status'] = receipt['status'] if receipt['status'] != 'completed' else 'failed'
        result['reason'] = 'sampler returned no retained raw output'
    result['source_stable'] = result['source_before'] == result['source_after']
    if not result['source_stable']:
        result['status'] = 'inconclusive'
    result['evidence_references'] = ReferenceSet(artifacts=references).model_dump()
    with (directory/'receipt.json').open('x') as stream:
        json.dump(result,stream,sort_keys=True,allow_nan=False)
    key = store.publish(result)
    store.add_record('NativeCollectorProfile',result)
    return {'status':result['status'],'executed':True,'receipt_artifact':key,
            'request':args.model_dump(),'source_stable':result['source_stable'],
            'scientific_qualification':False,
            'evidence_references':ReferenceSet(artifacts=[ArtifactReference(sha256=key,role='native collector profile receipt')]).model_dump()}
