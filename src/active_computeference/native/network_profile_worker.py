"""Finite trusted profiling target; never accepts executable source or a PID."""

from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import state_root
from active_computeference.performance.worker import _trace_rows, runtime_identity
from active_computeference.store import Store

from .network_profile import NetworkProfileArgs


def measure(args, directory):
    if not is_guest() or sys.version_info[:2] != (3,15):
        raise PermissionError('native collector profiling requires the dedicated CPython3.15 VM')
    from .network_trials import run_network_trials

    trace, memory = None, None
    if args.mode == 'trace':
        from profiling.tracing import Profile
        trace = Profile()
    elif args.mode == 'memory':
        import tracemalloc
        tracemalloc.start(16)
    children_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    wall, cpu = time.perf_counter_ns(),time.process_time_ns()
    if trace is not None:
        trace.enable()
    try:
        native = run_network_trials(args.profile_id,group=args.group,trials=128)
    finally:
        if trace is not None:
            trace.disable()
    elapsed = {'wall_ns':time.perf_counter_ns()-wall,'process_cpu_ns':time.process_time_ns()-cpu}
    children_after = resource.getrusage(resource.RUSAGE_CHILDREN)
    if args.mode == 'memory':
        current,peak = tracemalloc.get_traced_memory()
        snapshot = tracemalloc.take_snapshot()
        tracemalloc.stop()
        snapshot.dump(str(directory/'memory.snapshot'))
        memory = {'current_bytes':current,'peak_bytes':peak,'traceback_frames':16,
                  'allocations':[{'traceback':str(row.traceback),'bytes':row.size,'count':row.count}
                                 for row in snapshot.statistics('traceback')[:200]],
                  'scope':'Python allocation traces; native allocations and native RSS unassessed'}
    store = Store(state_root())
    result = {'request':args.model_dump(),'runtime':runtime_identity(),'timing':elapsed,
              'native_collection_artifact':store.publish(native),'memory':memory,
              'children_resource_delta':{'user_seconds':children_after.ru_utime-children_before.ru_utime,
                                         'system_seconds':children_after.ru_stime-children_before.ru_stime,
                                         'input_blocks':children_after.ru_inblock-children_before.ru_inblock,
                                         'output_blocks':children_after.ru_oublock-children_before.ru_oublock,
                                         'scope':'waited-for direct/propagated children; excludes separate privileged supervisor accounting'},
              'self_maxrss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              'child_maxrss_kib':children_after.ru_maxrss,
              'children_maxrss_scope':'maximum, not additive across processes; includes premeasurement child imports if any'}
    if trace is not None:
        trace.dump_stats(str(directory/'trace.pstats'))
        result['trace'] = {'engine':'profiling.tracing.Profile','rows':_trace_rows(trace),
                           'scope':'current collector Python thread; native subprocess execution excluded'}
    return result


def main():
    profile,group,mode,output = sys.argv[1:]
    args = NetworkProfileArgs(profile_id=profile,group=group,mode=mode)
    path = Path(output)
    with path.open('x') as stream:
        json.dump(measure(args,path.parent),stream,sort_keys=True,allow_nan=False)


if __name__ == '__main__':
    main()
