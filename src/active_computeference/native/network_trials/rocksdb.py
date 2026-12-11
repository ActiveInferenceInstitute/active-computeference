"""Native RocksDB cache counters, synchronized WAL crash and YCSB trace replay."""
from __future__ import annotations

import hashlib
import json
import random
import shutil
from pathlib import Path

from .oracles import parse_ycsb_trace, reference_replay
from .semantics import rocksdb_read_observation

CPP = r'''
#include <rocksdb/db.h>
#include <rocksdb/cache.h>
#include <rocksdb/advanced_cache.h>
#include <rocksdb/table.h>
#include <rocksdb/statistics.h>
#include <fstream>
#include <iostream>
#include <sstream>
#include <vector>
#include <signal.h>
#include <unistd.h>
using namespace rocksdb;
static std::string unhex(std::string s){std::string r;for(size_t i=0;i<s.size();i+=2)r.push_back(std::stoi(s.substr(i,2),nullptr,16));return r;}
static std::string hex(std::string s){const char*x="0123456789abcdef";std::string r;for(unsigned char c:s){r+=x[c>>4];r+=x[c&15];}return r;}
int main(int argc,char**argv){
 if(argc!=4)return 2;
 std::string mode=argv[1];Options options;options.create_if_missing=mode!="observe";
 options.compression=kNoCompression;options.statistics=CreateDBStatistics();
 BlockBasedTableOptions table;table.block_cache=NewLRUCache(16384);table.block_size=4096;
 options.table_factory.reset(NewBlockBasedTableFactory(table));DB*db=nullptr;
 auto opened=DB::Open(options,argv[2],&db);if(!opened.ok()){std::cerr<<opened.ToString();return 3;}
 std::ifstream input(argv[3]);std::string line;unsigned index=0;
 while(std::getline(input,line)){
  std::istringstream row(line);std::string operation,key,value;std::getline(row,operation,'\t');std::getline(row,key,'\t');std::getline(row,value);
  std::string context="";
  if(operation=="H"){std::string prime;auto status=db->Get(ReadOptions(),key,&prime);if(!status.ok())return 6;context="warm";operation="R";}
  else if(operation=="C"){table.block_cache->EraseUnRefEntries();context="cold";operation="R";}
  auto hit=options.statistics->getTickerCount(BLOCK_CACHE_DATA_HIT),miss=options.statistics->getTickerCount(BLOCK_CACHE_DATA_MISS);
  Status result;std::string observed;
  if(operation=="W") {WriteOptions write;write.sync=true;result=db->Put(write,key,unhex(value));}
  else if(operation=="R")result=db->Get(ReadOptions(),key,&observed);
  else {delete db;return 4;}
  std::cout<<"{\"index\":"<<index++<<",\"operation\":\""<<operation<<"\",\"key\":\""<<key<<"\",\"status_code\":"<<static_cast<unsigned>(result.code())
           <<",\"cache_context\":\""<<context<<"\",\"value_hex\":\""<<hex(observed)<<"\",\"data_cache_hit_delta\":"<<options.statistics->getTickerCount(BLOCK_CACHE_DATA_HIT)-hit
           <<",\"data_cache_miss_delta\":"<<options.statistics->getTickerCount(BLOCK_CACHE_DATA_MISS)-miss<<"}\n"<<std::flush;
 }
 if(mode=="crash"){::kill(::getpid(),SIGKILL);return 5;}
 delete db;return 0;
}
'''

JAVA = r'''
import site.ycsb.*;
import java.util.*;
import java.util.Base64;
public class RecordedYcsbDB extends DB {
 static synchronized void emit(String op,String key,Map<String,ByteIterator> values){
  String value="";
  if(values!=null){ArrayList<String> names=new ArrayList<>(values.keySet());Collections.sort(names);for(String name:names)value+=name+":"+Base64.getEncoder().encodeToString(values.get(name).toArray())+";";}
  System.out.println("GNN_TRACE\t"+op+"\t"+key+"\t"+Base64.getEncoder().encodeToString(value.getBytes(java.nio.charset.StandardCharsets.US_ASCII)));
 }
 public Status read(String table,String key,Set<String> fields,Map<String,ByteIterator> result){emit("R",key,null);return Status.OK;}
 public Status scan(String table,String start,int count,Set<String> fields,Vector<HashMap<String,ByteIterator>> result){return Status.NOT_IMPLEMENTED;}
 public Status update(String table,String key,Map<String,ByteIterator> values){emit("W",key,values);return Status.OK;}
 public Status insert(String table,String key,Map<String,ByteIterator> values){emit("W",key,values);return Status.OK;}
 public Status delete(String table,String key){return Status.NOT_IMPLEMENTED;}
}
'''


def parse_observations(text, expected):
    records = [json.loads(line) for line in text.splitlines()]
    if len(records) != expected or [row.get('index') for row in records] != list(range(expected)):
        raise ValueError('RocksDB operation identities missing or duplicated')
    for row in records:
        if row.get('operation') not in ('W', 'R') or type(row.get('status_code')) is not int:
            raise ValueError('unsupported RocksDB native operation/status')
        if any(type(row.get(field)) is not int or row[field] < 0 for field in ('data_cache_hit_delta', 'data_cache_miss_delta')):
            raise ValueError('native cache counter deltas must be exact nonnegative integers')
        bytes.fromhex(row['value_hex'])
    return records




def collect(path, run, *, seed, trials, workload=None, toolset=None):
    from active_computeference.native.probes import ProbeUnavailable

    if toolset is None:
        raise ProbeUnavailable('explicit admitted or development toolset required')
    include = Path(toolset['paths']['include'])
    library = Path('/usr/lib/aarch64-linux-gnu/librocksdb.so.8.9')
    cxx, javac, java = shutil.which('c++'), shutil.which('javac'), shutil.which('java')
    ycsb = Path(toolset['paths']['ycsb'])
    if not (include / 'rocksdb/db.h').is_file() or not library.is_file() or not cxx or not javac or not java or not ycsb.is_dir():
        raise ProbeUnavailable('pinned RocksDB8.9 headers/library, YCSB0.17 and native C++/JDK tools required')
    commands = []

    def execute(argv, *, accepted=(0,), timeout=20):
        row = run(argv, cwd=path, timeout=timeout)
        commands.append(row)
        (path / ('rocksdb-command-' + str(len(commands)) + '.json')).write_text(json.dumps(row, sort_keys=True))
        if row.get('returncode') not in accepted or row.get('termination_reason') is not None or row.get('output_truncated') is not False or row.get('executable_unchanged') is not True:
            raise RuntimeError('native RocksDB/YCSB subprocess incomplete')
        return row

    source, binary = path / 'rocksdb-fixture.cc', path / 'rocksdb-fixture'
    source.write_text(CPP)
    execute([cxx, '-std=c++17', '-O2', '-I' + str(include), str(source), str(library), '-o', str(binary)], timeout=45)
    rng = random.Random(seed)
    values = {str(index): bytes(rng.randrange(256) for _ in range(512)).hex() for index in range(256)}
    prepared = path / 'prepare.tsv'
    prepared.write_text(''.join(f'W\t{key}\t{value}\n' for key, value in values.items()))
    database = path / 'durable-db'
    crashed = execute([str(binary), 'crash', str(database), str(prepared)], accepted=(-9,))
    acknowledgements = parse_observations(crashed['stdout'], 256)
    queries = [{'operation': 'H' if context == 'warm' else 'C', 'key':str(rng.randrange(256)),
                'value_hex':'', 'model_context':context} for context in ('warm','cold') for _ in range(trials)]
    rng.shuffle(queries)
    schedule = path / 'observe.tsv'
    schedule.write_text(''.join(f'{row["operation"]}\t{row["key"]}\t\n' for row in queries))
    measured = parse_observations(execute([str(binary), 'observe', str(database), str(schedule)])['stdout'], 2*trials)
    recovery = path / 'recover.tsv'
    recovery.write_text(''.join(f'R\t{key}\t\n' for key in values))
    recovered = parse_observations(execute([str(binary), 'observe', str(database), str(recovery)])['stdout'], 256)
    java_source = path / 'RecordedYcsbDB.java'
    java_source.write_text(JAVA)
    jars = sorted((ycsb / 'lib').glob('*.jar'))
    classpath = ':'.join([str(path), *map(str, jars)])
    execute([javac, '-cp', classpath, str(java_source)])
    prefix = [java, '-cp', classpath, 'site.ycsb.Client', '-db', 'RecordedYcsbDB', '-threads', '1',
              '-p', 'workload=site.ycsb.workloads.CoreWorkload', '-p', 'recordcount=256', '-p', 'operationcount=' + str(trials),
              '-p', 'fieldcount=1', '-p', 'fieldlength=32', '-p', 'readproportion=0.5', '-p', 'updateproportion=0.5',
              '-p', 'requestdistribution=uniform', '-p', 'insertorder=ordered']
    loaded = execute([*prefix, '-load'], timeout=30)
    workload = execute([*prefix, '-t'], timeout=30)
    generated = parse_ycsb_trace(loaded['stdout']) + parse_ycsb_trace(workload['stdout'])
    trace = path / 'ycsb-trace.tsv'
    trace.write_text(''.join('\t'.join([row['operation'], row['key'], row['value_hex']]) + '\n' for row in generated))
    replayed = parse_observations(execute([str(binary), 'trace', str(path / 'ycsb-db'), str(trace)])['stdout'], len(generated))
    reference = reference_replay(generated)
    field_names = ('index', 'operation', 'key', 'status_code', 'value_hex')
    cache = []
    for row, stimulus in zip(measured,queries,strict=True):
        if row['cache_context'] != stimulus['model_context'] or row['key'] != stimulus['key']:
            raise ValueError('native cache context/key differs from submitted stimulus')
        cache.append(rocksdb_read_observation(row, values[row['key']], stimulus['model_context']))
    result = {'observations': cache, 'schedule': queries, 'native_reads': measured,
              'acknowledgements': acknowledgements, 'process_crash': crashed,
              'recovered': recovered, 'reference_values': values,
              'query_mismatch_count': sum(row['status_code'] != 0 or row['value_hex'] != values[row['key']] for row in measured),
              'recovery_mismatch_count': sum(row['status_code'] != 0 or row['value_hex'] != values[row['key']] for row in recovered),
              'ycsb_generated_trace': generated, 'ycsb_native_replay': replayed, 'ycsb_reference': reference,
              'ycsb_replay_mismatch_count': sum(any(actual[k] != expected[k] for k in field_names) for actual, expected in zip(replayed, reference, strict=True)),
              'commands': commands, 'native_measurement_complete': True,
              'library_sha256': hashlib.sha256(library.read_bytes()).hexdigest(),
              'headers': {str(p.relative_to(include)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((include / 'rocksdb').rglob('*.h'))},
              'ycsb_jars': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in jars},
              'oracle_role': 'independent Python exact-byte map and native trace replay reference; cache hit/miss are actual RocksDB data-block statistics',
              'limitations': ['Official YCSB CoreWorkload supplies stimuli; its BasicDB-style recording binding is not a database oracle.',
                              'RocksDB8.9 is executed directly; the bundled old x86 JNI binding is not substituted or executed on ARM.',
                              'YCSB internal RNG is uncontrolled; the actual complete generated trace is retained for deterministic replay.',
                              'Synchronized WAL process crash is not physical power-loss or filesystem crash certification.']}
    (path / 'rocksdb-result.json').write_text(json.dumps(result, sort_keys=True))
    return result
