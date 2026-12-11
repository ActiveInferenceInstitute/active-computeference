"""Fixed workload admission and native-observable mappings for network trials."""
from __future__ import annotations

import hashlib
from pathlib import Path

from active_computeference.store import digest
from active_computeference.trial_evidence.contracts import ProjectionMapping

from .semantics import CONTEXTS

GROUP_SEEDS = {'fit-01': 101, 'fit-02': 102, 'validation-01': 201, 'validation-02': 202,
               'heldout-01': 301, 'heldout-02': 302,
               'qual-fit-01':104729,'qual-fit-02':130363,'qual-validation-01':155921,
               'qual-validation-02':181081,'qual-heldout-01':205019,'qual-heldout-02':230003}
GROUP_WORKLOADS = {
    name: {'seed':GROUP_SEEDS[name], 'frames':max(128, frames), 'payload_bytes':size, 'queue_limit':queue,
           'delay_ms':delay,'loss_percent':loss,'routing_packets':pings*8,'transport_connections':connections,
           'reconciliation_cycles':cycles,'memory_mib':memory,'cpu_millicores':cpu,
           'mixture_probability':mixture,'quic_payload_bytes':quic_size}
    for name,frames,size,queue,delay,loss,pings,connections,cycles,memory,cpu,mixture,quic_size in (
        ('fit-01',128,64,1,10,1,3,4,6,16,100,.25,1664),
        ('fit-02',160,80,2,12,2,4,4,6,20,125,.25,1792),
        ('validation-01',192,96,2,14,3,5,4,6,24,150,.25,1152),
        ('validation-02',224,112,3,16,4,6,4,6,28,175,.25,1280),
        ('heldout-01',96,128,4,18,5,7,4,6,32,200,.25,1664),
        ('heldout-02',256,160,5,20,6,8,4,6,36,225,.25,1792),
        ('qual-fit-01',136,68,2,11,1.5,4,4,7,18,110,.20,1152),
        ('qual-fit-02',168,84,3,13,2.5,5,5,8,22,135,.30,1408),
        ('qual-validation-01',200,100,4,15,3.5,6,4,7,26,160,.20,1664),
        ('qual-validation-02',232,116,5,17,4.5,7,5,8,30,185,.30,1920),
        ('qual-heldout-01',104,132,6,19,5.5,8,6,9,34,210,.225,2176),
        ('qual-heldout-02',248,148,7,21,6.5,9,6,10,38,235,.275,2432))}
for _name, _workload in GROUP_WORKLOADS.items():
    _workload['etcd_heartbeat_ms'] = {'qual-fit-01':80,'qual-fit-02':90,'qual-validation-01':110,
                                    'qual-validation-02':120,'qual-heldout-01':130,'qual-heldout-02':140}.get(_name,100)
    _workload['etcd_election_ms'] = _workload['etcd_heartbeat_ms'] * 10
    _workload['register_value_design'] = 'seed*1000+cluster_index*3+[1,2,3]'
PROFILES = ('S04', 'S05', 'S06', 'S07', 'S08', 'S11', 'S12', 'S13', 'S14', 'S16')

QUALIFICATION_TRANSPORT_GROUPS = tuple(group for group in GROUP_SEEDS if group.startswith('qual-'))
QUALIFICATION_TRANSPORT_CONNECTIONS = 24

S06_TOPOLOGY_PARTITIONS = {
    phase: tuple(f"qual-s06-topo-{native_phase}-{index:02d}" for index in range(1, 7))
    for phase, native_phase in (("fit", "fit"), ("validation", "validation"), ("test", "heldout"))
}
S06_TOPOLOGY_SEEDS = {
    group: 310000 + 100 * partition_index + group_index
    for partition_index, partition in enumerate(S06_TOPOLOGY_PARTITIONS.values())
    for group_index, group in enumerate(partition, 1)
}
S06_TOPOLOGY_CONNECTIONS = 48

# Prospective increase in measurement precision under the same scalar v1 gate.
S06_V1_PRECISION_KEY = 's06_topology_recalibration_precision'
S06_V1_PRECISION_CONNECTIONS = 96
S06_V1_PRECISION_PARTITIONS = {
    phase: tuple(group.replace('qual-s06-topo-', 'qual-s06-v1p-') for group in groups)
    for phase, groups in S06_TOPOLOGY_PARTITIONS.items()
}
S06_V1_PRECISION_SEEDS = {
    group: 330000 + 100 * partition_index + group_index
    for partition_index, partition in enumerate(S06_V1_PRECISION_PARTITIONS.values())
    for group_index, group in enumerate(partition, 1)
}

# Versioned hierarchical S06 protocol (s06_hierarchical_v2). Names and seeds are
# fresh and disjoint from v1; s06_protocol.PARTITIONS/SEEDS are the scientific
# source and tests require exact equality. Kept literal here so admission does not
# import the numerical protocol stack. Native phase "heldout" is the cohort "test".
S06_V2_PROFILE_KEY = 's06_hierarchical_v2'
S06_V2_TOPOLOGIES_PER_PARTITION = 24
S06_V2_TOPOLOGY_PARTITIONS = {
    phase: tuple(f"qual-s06-v2-{native_phase}-{index:02d}" for index in range(1, S06_V2_TOPOLOGIES_PER_PARTITION + 1))
    for phase, native_phase in (("fit", "fit"), ("validation", "validation"), ("test", "heldout"))
}
S06_V2_TOPOLOGY_SEEDS = {
    group: 320000 + 100 * partition_index + group_index
    for partition_index, partition in enumerate(S06_V2_TOPOLOGY_PARTITIONS.values())
    for group_index, group in enumerate(partition, 1)
}
S06_FRESH_TOPOLOGY_SEEDS = {
    **S06_TOPOLOGY_SEEDS, **S06_V1_PRECISION_SEEDS, **S06_V2_TOPOLOGY_SEEDS,
}
S06_TOPOLOGY_SCHEDULES = {
    's06_topology_recalibration': S06_TOPOLOGY_PARTITIONS,
    S06_V1_PRECISION_KEY: S06_V1_PRECISION_PARTITIONS,
    S06_V2_PROFILE_KEY: S06_V2_TOPOLOGY_PARTITIONS,
}
# The general-purpose runtime retains the v1 default. The dedicated guest
# controller admits v2 inside its phase-scoped call chain. Native dispatch
# additionally requires a one-use group capability and a root-owned phase grant.
S06_V2_RUNTIME_ADMISSION = 'refused'
S06_V2_RUNTIME_ADMISSION_STATES = ('refused', 'admitted')


def s06_v2_runtime_admitted():
    """Select v2 only inside its dedicated controller or an explicit contract fixture."""
    if S06_V2_RUNTIME_ADMISSION not in S06_V2_RUNTIME_ADMISSION_STATES:
        raise ValueError('S06 v2 runtime admission switch holds an unknown state')
    if S06_V2_RUNTIME_ADMISSION == 'admitted':
        return True
    from .s06_dispatch import controller_active

    return controller_active()


def s06_runtime_schedules():
    """Keep the precision revision of scalar v1 as the default in every state."""
    scalar = (S06_V1_PRECISION_KEY, 's06_topology_recalibration')
    return scalar + ((S06_V2_PROFILE_KEY,) if s06_v2_runtime_admitted() else ())


S06_RUNTIME_SCHEDULES = s06_runtime_schedules()
S06_V2_REFUSAL = ('S06 hierarchical v2 groups are preregistered only: runtime admission is refused until the '
                  'VM root network helper and launcher are reprovisioned and requalified')


def s06_topology_schedule(group):
    """Return ``(protocol_key, partitions)`` for one fresh-topology S06 group, else ``None``."""
    for key, partitions in S06_TOPOLOGY_SCHEDULES.items():
        if any(group in groups for groups in partitions.values()):
            return key, partitions
    return None

DNS_EXPIRY_DESIGN = {
    'protocol': 'active-computeference.s08-dns-cache-expiry.v2',
    'origin_ttl_seconds': 2,
    'clock': 'CLOCK_MONOTONIC/ns',
    'hostname_identity': 'group seed and fresh UUIDv4',
    'warm_completion_max_after_origin_ns': 500_000_000,
    'cold_start_min_after_prime_end_ns': 2_250_000_000,
    'cold_start_max_after_prime_end_ns': 3_250_000_000,
}


def qualification_transport_design(group):
    """Admitted equal-mixture workload on one fresh topology per scored group."""
    if isinstance(group, str) and group.startswith('qual-s06-v2-'):
        from .s06_protocol import transport_design
        return transport_design(group)
    connections = S06_V1_PRECISION_CONNECTIONS if group in S06_V1_PRECISION_SEEDS else (
        S06_TOPOLOGY_CONNECTIONS if group in S06_TOPOLOGY_SEEDS else QUALIFICATION_TRANSPORT_CONNECTIONS
    )
    if group not in S06_FRESH_TOPOLOGY_SEEDS and group not in QUALIFICATION_TRANSPORT_GROUPS:
        return None
    losses = (1.5, 4.5) if int(group.rsplit('-', 1)[1]) % 2 else (4.5, 1.5)
    count = connections // 2
    return {'payload_bytes': 40960, 'delay_ms': 14, 'reorder_percent': 25, 'reorder_correlation_percent': 50,
            'blocks': [{'loss_percent': loss, 'connections': count} for loss in losses]}


def admit(profile_id, group, trials):
    if group in S06_V2_TOPOLOGY_SEEDS and not s06_v2_runtime_admitted():
        raise ValueError(S06_V2_REFUSAL)
    known_group = group in GROUP_SEEDS or profile_id == 'S06' and group in S06_FRESH_TOPOLOGY_SEEDS
    if profile_id not in PROFILES or not known_group or type(trials) is not int or not 16 <= trials <= 256:
        raise ValueError('one declared network profile, group and 16..256 trials required')
    if profile_id == 'S07' and trials % 4:
        raise ValueError('QUIC trials must divide exactly across four native regimes')


def collector_identity():
    directory = Path(__file__).parent
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(directory.glob('*.py'))}
    for name in ('distributed.py', 'etcd_status.py'):
        dependency = directory.parent / name
        if dependency.is_symlink() or not dependency.is_file():
            raise ValueError('required native collector dependency is not a regular file: ' + name)
        files['native/' + name] = hashlib.sha256(dependency.read_bytes()).hexdigest()
    return {'collector_id': 'active_computeference.native.network_trials.v1',
            'collector_source_sha256': digest(files), 'source_files': files}


def configuration(profile_id, trials=128):
    if profile_id not in PROFILES or type(trials) is not int or not 16 <= trials <= 256:
        raise ValueError('declared profile and bounded trial count required')
    from active_computeference.paths import project_root
    names = ['k3s_container_experiment.py','container-action.py'] if profile_id == 'S16' else ['network_experiment.py','network-action.py'] if profile_id in ('S04','S05','S06','S08') else []
    helpers = {name:hashlib.sha256((project_root()/'lab'/name).read_bytes()).hexdigest() for name in names}
    admission_file = project_root()/'profiles/network-native-build-admission.json'
    import json
    tool_admission = json.loads(admission_file.read_text()) if admission_file.is_file() else None
    return {'workload_id': profile_id + '-bounded-native-v2', 'trials': trials,
            'fixed_helper_sha256':helpers, 'model_contexts':list(CONTEXTS.get(profile_id, ())),
            'semantic_admission':'terminal native operation facts v2; prior batches are not reinterpreted',
            'quic_stream_deadline_ns':4000000000 if profile_id == 'S07' else None,
            'etcd_epoch_deadline_ns':15000000000 if profile_id == 'S13' else None,
            'reconciliation_deadline_ns':10000000000 if profile_id == 'S16' else None,
            'reconciliation_stability_ns':500000000 if profile_id == 'S16' else None,
            'native_tools_build_admission':tool_admission,
            'abort_probability_by_group': {name:value['mixture_probability'] for name,value in GROUP_WORKLOADS.items()} if profile_id == 'S11' else None,
            'export_drop_probability_by_group': {name:value['mixture_probability'] for name,value in GROUP_WORKLOADS.items()} if profile_id == 'S14' else None,
            'physical_claims': False,
            'primary_sample_design': {'S05': 'group ping_count*8 actual ICMP echo requests in one routing topology',
                                      'S06': 'fresh client connections in a single named netem topology per group; qualification groups use the same balanced loss mixture and counterbalance block order',
                                      'S13': 'requested work units/16 fresh three-member cluster leader-crash experiments',
                                      'S16': 'group catalog reconciliation_cycles actual desired Deployment template generation changes in one fresh control plane; pod deletion is separate'}.get(profile_id, 'requested native operations PER explicit model context; contexts are never pooled'),
            **({'qualification_transport_design': {
                group: qualification_transport_design(group)
                for group in (*QUALIFICATION_TRANSPORT_GROUPS, *S06_FRESH_TOPOLOGY_SEEDS)
            },
                'qualification_transport_topology_partitions': {
                    phase: list(groups) for phase, groups in S06_TOPOLOGY_PARTITIONS.items()
                },
                'qualification_transport_topology_seeds': dict(S06_TOPOLOGY_SEEDS),
                'qualification_transport_v1_precision_partitions': {
                    phase: list(groups) for phase, groups in S06_V1_PRECISION_PARTITIONS.items()
                },
                'qualification_transport_v1_precision_seeds': dict(S06_V1_PRECISION_SEEDS),
                'qualification_transport_v2_topology_partitions': {
                    phase: list(groups) for phase, groups in S06_V2_TOPOLOGY_PARTITIONS.items()
                },
                'qualification_transport_v2_topology_seeds': dict(S06_V2_TOPOLOGY_SEEDS),
                'qualification_transport_protocols': sorted(S06_TOPOLOGY_SCHEDULES),
                'qualification_transport_runtime_protocols': list(s06_runtime_schedules()),
                'qualification_transport_v2_runtime_admission': 'admitted' if s06_v2_runtime_admitted() else 'refused',
                'qualification_transport_experimental_unit': 'fresh namespace pair and veth link per group; one shared VM/boot',
            } if profile_id == 'S06' else {}),
            **({'dns_cache_expiry': dict(DNS_EXPIRY_DESIGN)} if profile_id == 'S08' else {}),
            'consensus_clusters': trials // 16 if profile_id == 'S13' else None,
            'fixed_group_workloads': GROUP_WORKLOADS,
            'rocksdb_configuration': {'block_cache_bytes':16384, 'block_size_bytes':4096, 'key_count':256, 'value_bytes':512, 'synchronized_writes':True, 'ycsb_version':'0.17.0'} if profile_id == 'S12' else None, 'group_seed_catalog': dict(GROUP_SEEDS)}


def observation_mapping(profile_id):
    mapping = _observation_mapping(profile_id)
    if profile_id in CONTEXTS:
        mapping.update(context_field='model_context', contexts=list(CONTEXTS[profile_id]))
    return ProjectionMapping.model_validate(mapping).model_dump()


def _observation_mapping(profile_id):
    descriptions = {
        'S11': ('transaction.result', 'postgresql', 'sqlstate', 'text', None, 'SQLSTATE', 'text_classes_v1', ['23505', '40001'], ['00000'],
                'PostgreSQL16 terminal COMMIT receipt and SQLSTATE00000, or terminal ROLLBACK with retained23505/40001 abort cause; a pre-COMMIT statement marker is never a commit receipt'),
        'S12': ('rocksdb.data-cache-observation', 'rocksdb', 'data_cache_hit_delta', 'uint', 64, 'data blocks', 'integer_classes_v1', [1], [0],
                'RocksDB8.9 successful Get with exact submitted version bytes; only then classify one unambiguous BLOCK_CACHE_DATA_HIT/MISS delta; warm primed and cold fresh-cache contexts are separate'),
        'S14': ('span.export-observation', 'otel-sdk', 'export_count', 'uint', 32, 'exports', 'integer_classes_v1', [0], [1],
                'Known independently generated span identity absent after synchronous exporter drain; duplicates are separate errors'),
        'S08': ('dns.cache-observation', 'dnsmasq', 'upstream_query_count', 'uint', 32, 'upstream queries', 'integer_classes_v1', [0], [1],
                'One validated A/IN resolver response within retained origin TTL and positive answer TTL; warm primed and cold unique-name contexts are separate; expiry/retry remain separate'),
        'S04': ('ethernet.receive-observation', 'virtual-ethernet', 'receive_count', 'uint', 32, 'frames', 'integer_classes_v1', [0], [1],
                'One accepted emitted exact frame before absolute AF_PACKET receiver deadline; complete zero-drop observer and timely exact-byte reception, separate HOST/BROADCAST/OTHERHOST destination contexts'),
    }
    if profile_id in ('S07', 'S13', 'S16'):
        field, kind, source, positive, negative, clause = {
            'S07': ('stream_result','quic.stream-observation','quiche', ['byte_mismatch','stream_reset','stream_error','stream_deadline'], ['exact_bytes'],
                    'RFC9000 sections2/9: one server-observed admitted stream; exact submitted bytes versus retained native bytes or native terminal stream error/absolute4s deadline; missing handshake is excluded'),
            'S13': ('leader_epoch_result','etcd.leader-epoch-observation','etcd', ['recovery_deadline'], ['quorum_progress'],
                    'One actual elected-leader SIGKILL epoch with independently retained new leader identities and acknowledged/read-back quorum progress by one15s absolute post-fault deadline; observer failure stays missing'),
            'S16': ('reconciliation_failure','kubernetes.reconciliation-observation','k3s', [1], [0],
                    'One admitted actual Deployment desired template/generation change; observedGeneration, fresh ready pod UID and full desired updated/ready/total replicas maintained500ms by10s deadline; deletion recovery remains separate'),
        }[profile_id]
        text = profile_id != 'S16'
        return ProjectionMapping.model_validate({
            'mapping_id':profile_id+'-native-operation-v2','profile_id':profile_id,
            'query_description':'One native operation under the exact bounded terminal-state population contract',
            'native_clause':clause,'event_kind':kind,'source':source,'destination':profile_id+'-rate-observer',
            'semantics':'text_classes_v1' if text else 'integer_classes_v1','field':field,
            'value_kind':'text' if text else 'uint','width_bits':None if text else 32,'units':None if text else 'generation attempts',
            'positive_values':positive,'negative_values':negative,
            'assumptions':['Native observer admission is separate from operation success/failure.',
                           'Shared session, topology or control-plane dependence remains explicit; each context has its own GNN parameter.']}).model_dump()
    comparisons = {
        'S05': ('ipv6.echo-observation', 'linux-ipv6', 'reply_count', 'expected_reply_count', 32, 'ICMP echoes',
                'RFC4443 echo reply matching an actually transmitted native ping sequence; absence after bounded drain is this workload-conditioned route-unreachability query'),
        'S06': ('tcp.socket-observation', 'linux-tcp', 'tcp_total_retrans', 'no_retrans_reference', 32, 'TCP segments',
                'Linux UAPI tcp_info tcpi_total_retrans from one fresh client socket after completed connect, exact payload, write shutdown and read EOF; cumulative client-direction whole-connection scope includes SYN/data/FIN through the receipt instant; no payload-only or reverse-direction claim'),
        'S13': ('etcd.quorum-write-observation', 'etcd', 'acknowledged_write_count', 'expected_write_count', 32, 'etcd writes',
                'One native etcd write with a positive acknowledged header revision after abrupt elected-leader crash; uncertain or absent native write receipts remain missing; finite history checking is a separate obligation'),
        'S16': ('kubernetes.reconciliation-observation', 'k3s', 'ready_replica_count', 'desired_replicas', 32, 'replicas',
                'Native Deployment status.readyReplicas after each actual owned pod deletion versus explicit desired replicas; UID replacement, bounded deadline and resource limits remain separate obligations'),
    }
    if profile_id in comparisons:
        kind, source, field, reference, width, units, clause = comparisons[profile_id]
        return ProjectionMapping.model_validate({'mapping_id':profile_id+'-native-comparison-v1', 'profile_id':profile_id,
            'query_description':'Bounded native '+field+' against an explicit independent reference count',
            'native_clause':clause,'event_kind':kind,'source':source,'destination':profile_id+'-rate-observer',
            'semantics':'integer_reference_difference_v1','field':field,'reference_field':reference,
            'value_kind':'uint','width_bits':width,'units':units,
            'assumptions':['The primary samples share a named topology or control plane within each group; this dependence remains explicit.',
                           'Missing receipts are missing data; one numerical projection does not qualify all selected profile capabilities.']}).model_dump()
    if profile_id not in descriptions:
        raise ValueError('no native-observable projection is implemented for this profile')
    kind, source, field, value_kind, width, units, semantics, positive, negative, clause = descriptions[profile_id]
    return ProjectionMapping.model_validate({
        'mapping_id': profile_id + '-bounded-native-v1', 'profile_id': profile_id,
        'query_description': 'Workload-conditioned native ' + field + '; never a probe verdict',
        'native_clause': clause, 'event_kind': kind, 'source': source,
        'destination': profile_id + '-rate-observer', 'semantics': semantics, 'field': field,
        'value_kind': value_kind, 'width_bits': width, 'units': units,
        'positive_values': positive, 'negative_values': negative,
        'assumptions': ['Fixed controlled workload and named VM target; no production incidence claim',
                        'Group dependence and tool shared faults remain explicit; a projection is not full profile conformance'],
    }).model_dump()
