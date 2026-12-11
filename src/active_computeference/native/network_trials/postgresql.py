"""Owned disposable PostgreSQL transaction, isolation and recovery experiment."""
from __future__ import annotations

import json
import random
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

from .oracles import parse_integer_rows, parse_terminal_transactions, transaction_reference


def _port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def collect(path, run, *, seed, trials, workload=None):
    from active_computeference.native.probes import ProbeUnavailable

    candidates = sorted(Path('/usr/lib/postgresql').glob('*/bin/initdb'))
    if not candidates:
        raise ProbeUnavailable('an admitted PostgreSQL initdb/pg_ctl implementation is unavailable')
    binary = candidates[-1].parent
    pg_ctl, psql = str(binary / 'pg_ctl'), shutil.which('psql')
    if not psql:
        raise ProbeUnavailable('native psql unavailable')
    data, log = path / 'database', path / 'postgresql.log'
    unix = Path(tempfile.mkdtemp(prefix='gnn-pg-'))
    port = _port()
    commands = []

    def command(argv, timeout=20):
        receipt = run(argv, timeout=timeout, cwd=path)
        commands.append(receipt)
        if receipt.get('outcome') != 'passed' or receipt.get('output_truncated') is not False:
            raise RuntimeError('native PostgreSQL subprocess incomplete')
        return receipt

    def sql(text):
        script = path / ('query-' + str(len(commands)) + '.sql')
        script.write_text(text)
        return command([psql, '-X', '-A', '-t', '-h', str(unix), '-p', str(port), '-U', 'gnn', '-d', 'postgres', '-f', str(script)])

    rng = random.Random(seed)
    abort_probability = (workload or {}).get('mixture_probability', .25)
    schedule = [{'key': 0 if rng.random() < abort_probability else index + 1, 'value': rng.randrange(2**30)} for index in range(trials)]
    reference = transaction_reference(schedule)
    result = {'commands': commands, 'schedule': schedule, 'reference': reference,
              'oracle_role': 'independent Python finite-map INSERT/unique-key reference plus exact final row comparison',
              'oracle_limits': 'SQLSTATE itself is supplied by PostgreSQL; no independent database implementation or unbounded serializability proof',
              'configuration': {'isolation': 'SERIALIZABLE', 'fsync': True, 'synchronous_commit': True,
                                'abort_class': '23505 unique_violation', 'abort_probability': abort_probability,
                                'server_version': command([str(binary / 'postgres'), '--version'])['stdout'].strip()},
              'fault_scope': 'SIGQUIT immediate stop of this owned disposable database only; no filesystem/machine reset'}
    started = False
    try:
        command([str(binary / 'initdb'), '-D', str(data), '-A', 'trust', '--no-locale', '--encoding=UTF8', '-U', 'gnn'])
        # Host listening is disabled: native clients use this fresh private Unix
        # socket. The owned instance has no dependency on an operator database.
        options = '-h "" -p ' + str(port) + ' -k ' + str(unix) + ' -c fsync=on -c synchronous_commit=on'
        command([pg_ctl, '-D', str(data), '-o', options, '-l', str(log), '-w', '-t', '10', 'start'])
        started = True
        sql('\\set ON_ERROR_STOP on\nCREATE TABLE measured(k BIGINT PRIMARY KEY,v BIGINT NOT NULL);\nINSERT INTO measured VALUES(0,0);\n')
        statements = ['\\set ON_ERROR_STOP off', '\\set VERBOSITY sqlstate']
        for index, attempt in enumerate(schedule):
            statements.extend(['BEGIN ISOLATION LEVEL SERIALIZABLE;',
                               f'INSERT INTO measured VALUES({attempt["key"]},{attempt["value"]});',
                               '\\if :ERROR', '\\set gnn_cause :SQLSTATE', 'ROLLBACK;',
                               f'\\echo GNN_TERMINAL:{index}:rollback::gnn_cause::SQLSTATE',
                               '\\else', 'COMMIT;', f'\\echo GNN_TERMINAL:{index}:commit:00000::SQLSTATE', '\\endif'])
        executed = sql('\n'.join(statements) + '\n')
        observed, terminal_receipts = parse_terminal_transactions(executed['stdout'], trials)
        rows = parse_integer_rows(sql('SELECT k,v FROM measured ORDER BY k;\n')['stdout'])
        result.update({'observations': observed, 'terminal_transaction_receipts':terminal_receipts, 'rows_before_crash': rows,
                       'transaction_mismatches': sum({k:a[k] for k in ('attempt','sqlstate')} != b for a, b in zip(observed, reference['attempts'], strict=True)),
                       'query_mismatch': int(rows != reference['rows'])})
        # Two overlapping SERIALIZABLE transactions read the same predicate,
        # then change disjoint rows. Exact postconditions are checked separately.
        sql('CREATE TABLE isolation(k INT PRIMARY KEY,v INT); INSERT INTO isolation VALUES(1,1),(2,1);\n')
        workers = []
        try:
            for index in (1, 2):
                script = path / f'isolation-{index}.sql'
                script.write_text('\\set ON_ERROR_STOP off\n\\set VERBOSITY sqlstate\nBEGIN ISOLATION LEVEL SERIALIZABLE;\nSELECT sum(v) FROM isolation;\nSELECT pg_sleep(0.4);\nUPDATE isolation SET v=0 WHERE k=' + str(index) + ';\n\\echo GNN_UPDATE::SQLSTATE\nCOMMIT;\n\\echo GNN_COMMIT::SQLSTATE\n')
                out = (path / f'isolation-{index}.stdout').open('w')
                err = (path / f'isolation-{index}.stderr').open('w')
                process = subprocess.Popen([psql, '-X', '-A', '-t', '-h', str(unix), '-p', str(port), '-U', 'gnn', '-d', 'postgres', '-f', str(script)],
                                           stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
                workers.append((process, out, err))
            for process, _, _ in workers:
                process.wait(timeout=8)
        finally:
            for process, out, err in workers:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=2)
                out.close()
                err.close()
        isolation = []
        for index in (1, 2):
            isolation.append({'stdout': (path / f'isolation-{index}.stdout').read_text(),
                              'stderr': (path / f'isolation-{index}.stderr').read_text(),
                              'returncode': workers[index-1][0].returncode})
        final_isolation = parse_integer_rows(sql('SELECT k,v FROM isolation ORDER BY k;\n')['stdout'])
        result['isolation'] = {'sessions': isolation, 'rows': final_isolation,
                               'serialization_abort_count': sum('40001' in item['stdout'] for item in isolation),
                               'remaining_sum': sum(row[1] for row in final_isolation),
                               'reference': 'SSI forbids both read-same-predicate/write-skew transactions from committing; exact one abort and one remaining value under this schedule'}
        command([pg_ctl, '-D', str(data), '-m', 'immediate', '-w', '-t', '10', 'stop'])
        started = False
        command([pg_ctl, '-D', str(data), '-o', options, '-l', str(log), '-w', '-t', '10', 'start'])
        started = True
        after = parse_integer_rows(sql('SELECT k,v FROM measured ORDER BY k;\n')['stdout'])
        result['rows_after_recovery'] = after
        result['recovery_mismatch'] = int(after != reference['rows'])
        result['native_measurement_complete'] = True
        return result
    finally:
        if started:
            command([pg_ctl, '-D', str(data), '-m', 'immediate', '-w', '-t', '10', 'stop'])
        result['server_log'] = log.read_text(errors='replace')[-262144:] if log.is_file() else None
        (path / 'postgresql-result.json').write_text(json.dumps(result, sort_keys=True))
        shutil.rmtree(unix)
