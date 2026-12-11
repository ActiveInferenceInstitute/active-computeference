"""Native FRR eBGP explicit import/export policy and bounded convergence."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .oracles import bgp_policy_reference


def collect(path, run, *, group):
    from active_computeference.native.distributed import _port, _stop
    from active_computeference.native.probes import ProbeUnavailable

    binary = Path('/usr/lib/frr/bgpd')
    vtysh = shutil.which('vtysh')
    if not binary.is_file() or not vtysh:
        raise ProbeUnavailable('named native FRR bgpd/vtysh required for explicit policy')
    ports, addresses = [_port(), _port()], ['127.0.0.1', '127.0.0.2']
    prefixes = ['198.51.100.0/24', '203.0.113.0/24']
    processes, handles, commands, configurations, observations = [], [], [], [], []
    sockets = Path(tempfile.mkdtemp(prefix='gnn-bgp-'))
    try:
        for index in range(2):
            directory = path / f'peer-{index}'
            directory.mkdir()
            socket_directory = sockets / f'peer-{index}'
            socket_directory.mkdir()
            peer = 1-index
            policy = 'GNN-IN' if index == 1 else 'GNN-ANY'
            text = f'''hostname gnn-policy-{index}
log stdout
ip prefix-list GNN-IN seq 5 permit {prefixes[0]}
ip prefix-list GNN-IN seq 10 deny any
route-map GNN-IN permit 10
 match ip address prefix-list GNN-IN
route-map GNN-ANY permit 10
router bgp {64512+index}
 bgp router-id 192.0.2.{index+1}
 bgp ebgp-requires-policy
 no bgp network import-check
 bgp allow-martian-nexthop
 timers bgp 1 3
 neighbor {addresses[peer]} remote-as {64512+peer}
 neighbor {addresses[peer]} port {ports[peer]}
 neighbor {addresses[peer]} update-source {addresses[index]}
 neighbor {addresses[peer]} ebgp-multihop 2
 address-family ipv4 unicast
  neighbor {addresses[peer]} activate
  neighbor {addresses[peer]} soft-reconfiguration inbound
  neighbor {addresses[peer]} route-map {policy} in
  neighbor {addresses[peer]} route-map GNN-ANY out
'''
            if index == 0:
                text += ''.join('  network '+prefix+'\n' for prefix in prefixes)
            text += ' exit-address-family\n'
            config = directory / 'bgpd.conf'
            config.write_text(text)
            (directory / 'vtysh.conf').write_text('')
            configurations.append({'text':text, 'sha256':hashlib.sha256(text.encode()).hexdigest()})
            handle = (directory/'bgpd.log').open('wb')
            handles.append(handle)
            argv = [str(binary), '-S','-Z','-n','-f',str(config),'-i',str(directory/'pid'),
                    '--vty_socket',str(socket_directory),'-p',str(ports[index]),'-l',addresses[index],'-P','0']
            processes.append(subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=handle, stderr=handle, start_new_session=True))
        directory = path/'peer-1'
        prefix = [vtysh,'--vty_socket',str(sockets/'peer-1'),'--config_dir',str(directory),'-d','bgpd']

        def command(values):
            receipt = run(prefix + [part for value in values for part in ('-c',value)], cwd=path, timeout=4)
            commands.append(receipt)
            (path/f'command-{len(commands)}.json').write_text(json.dumps(receipt, sort_keys=True))
            return receipt

        def snapshot(state, expected, limit=8):
            deadline = time.monotonic()+limit
            while True:
                receipt = command(['show bgp ipv4 unicast json'])
                try:
                    table = json.loads(receipt['stdout']) if receipt.get('returncode') == 0 else None
                except ValueError:
                    table = None
                if table is not None and (table.get('localAS') != 64513 or table.get('routerId') != '192.0.2.2'):
                    raise ValueError('FRR query reached a different daemon identity')
                routes = table.get('routes', {}) if table is not None else None
                row = {'state':state,'observed_monotonic_ns':str(time.monotonic_ns()),'native_table':table,
                       'reference_prefixes':expected,'native_prefixes':sorted(prefix for prefix in prefixes if routes is not None and routes.get(prefix)),
                       'receipt':receipt}
                observations.append(row)
                if (table is not None and row['native_prefixes'] == expected) or time.monotonic() >= deadline or processes[1].poll() is not None:
                    return row
                time.sleep(.1)

        admitted = bgp_policy_reference(prefixes, permit=prefixes[0])
        initial = snapshot('explicit-import-filter', admitted)
        deny = command(['configure terminal', f'ip prefix-list GNN-IN seq 5 deny {prefixes[0]}', 'end', f'clear bgp {addresses[0]} soft in'])
        denied = snapshot('import-policy-deny', [])
        allow = command(['configure terminal', f'ip prefix-list GNN-IN seq 5 permit {prefixes[0]}', 'end', f'clear bgp {addresses[0]} soft in'])
        restored = snapshot('import-policy-restored', admitted)
        _stop(processes[0])
        withdrawn = snapshot('peer-process-crash-withdrawal', [])
        return {'group':group, 'initial':initial,'deny_command':deny,'denied':denied,'allow_command':allow,
                'restored':restored,'withdrawn':withdrawn,'snapshots':observations,'configurations':configurations,
                'native_binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest(),
                'native_version':run([str(binary),'--version'],cwd=path,timeout=3),
                'native_measurement_complete':all(row['native_table'] is not None for row in (initial,denied,restored,withdrawn)),
                'oracle_role':'independent IP-network containment filter over submitted prefixes, exact named policy transitions and observed FRR RIB sets',
                'scope':'independent eBGP import/export policy control plane on owned loopback/high ports; the separate namespace IPv6 harness observes kernel forwarding; no implied Zebra/BGP-to-kernel composition'}
    finally:
        for process in processes:
            _stop(process)
        for handle in handles:
            handle.close()
        (path/'processes.json').write_text(json.dumps({'returncodes':[p.returncode for p in processes],
            'logs':{f'peer-{index}':(path/f'peer-{index}/bgpd.log').read_text(errors='replace')[-131072:] for index in range(len(handles))}},sort_keys=True))
        shutil.rmtree(sockets)
