"""Pinned, independently reproducible network-tool builds inside the lab VM.

Builds own an immutable recipe cache and fresh attempt directory. Existing
manual tool slots and root-installed helpers are preserved. A successful build
is not native conformance or empirical qualification of its produced binaries.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import platform
import re
import shutil
import tarfile
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from active_computeference.lab import is_guest
from active_computeference.paths import project_root
from active_computeference.store import digest, now

from .bootstrap import _command, _extract, _sha256

PYTHON_VERSION = '3.13.16'
PYTHON_SHA256 = 'bb222653f1de5912c7677d39f5be0fda06131aa3a2c4f7101c8886db3a10ea5d'


def build_contract(jobs=2):
    if type(jobs) is not int or not 1 <= jobs <= 4:
        raise ValueError('network native build concurrency must be1..4')
    pin = json.loads((project_root()/'profiles/network-native-tool-lock.json').read_text())
    protobuf = project_root()/'lab/native-locks/service-protobuf.lock'
    return {'schema_version':'active-computeference.network-build.v1','jobs':jobs,'pins':pin,
            'protobuf_lock':{'path':'lab/native-locks/service-protobuf.lock','sha256':_sha256(protobuf)},
            'builder_sha256':_sha256(Path(__file__)),'python_tool_runtime':{'version':PYTHON_VERSION,'executable_sha256':PYTHON_SHA256},
            'commands':{'packetdrill':['./configure','make -jN CFLAGS=-I<private>/usr/include LDFLAGS=-L<private>/usr/lib/aarch64-linux-gnu'],
                        'tool_environment':['uv venv --python '+PYTHON_VERSION,'uv pip sync --require-hashes --python <private>/bin/python <locked requirements>'],
                        'oci':'deterministic OCI1.0 ARM64 tar from admitted BusyBox bytes; gzip compresslevel9,mtime0,RFC1952 OS3(Unix)'},
            'limits':{'download_bytes':134217728,'command_seconds':300,'command_log_bytes':67108864},
            'root_deployment':'separate reviewed immutable fixed helper installation; builder performs no privileged actions',
            'qualification':'not implied by build, artifact existence or binary identity'}


def _download_pinned(pin, target):
    url, expected = pin['url'], pin['sha256']
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != 'https' or parsed.hostname not in {'github.com','codeload.github.com','ports.ubuntu.com'} or parsed.username or parsed.password or parsed.query or not re.fullmatch('[0-9a-f]{64}',expected):
        raise ValueError('fixed credential-free source URL and exact hash required')
    if target.exists() or target.is_symlink():
        raise ValueError('preserving occupied download path')
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Active-Computeference-pinned-network-bootstrap'}),timeout=60) as response,target.open('xb') as stream:
        count = 0
        while chunk := response.read(1048576):
            count += len(chunk)
            if count > 134217728:
                raise ValueError('network source exceeds128MiB download limit')
            stream.write(chunk)
    if _sha256(target) != expected or target.stat().st_size != pin['bytes']:
        raise ValueError('native source content or size differs from immutable pin')
    return {'url':url,'path':str(target),'sha256':expected,'bytes':target.stat().st_size}


def _oci(binary, target):
    """Pure deterministic recipe; caller guards all native file access in VM."""
    layer_stream = io.BytesIO()
    with tarfile.open(fileobj=layer_stream,mode='w') as tar:
        entry = tarfile.TarInfo('bin')
        entry.type,entry.mode = tarfile.DIRTYPE,0o755
        tar.addfile(entry)
        entry = tarfile.TarInfo('bin/busybox')
        entry.size,entry.mode = len(binary),0o755
        tar.addfile(entry,io.BytesIO(binary))
        entry = tarfile.TarInfo('bin/sh')
        entry.type,entry.linkname,entry.mode = tarfile.SYMTYPE,'busybox',0o755
        tar.addfile(entry)
    layer = layer_stream.getvalue()
    compressed = gzip.compress(layer,compresslevel=9,mtime=0)
    # Freeze the original Linux-produced RFC1952 OS byte as well. CPython3.13
    # changed that byte to255, and3.15 changed the default level from9 to6.
    # Neither runtime default is permitted to change this admitted OCI input.
    compressed = compressed[:9] + bytes([3]) + compressed[10:]
    def canonical(value):
        return json.dumps(value,sort_keys=True,separators=(',',':')).encode()
    def sha(value):
        return hashlib.sha256(value).hexdigest()
    config = canonical({'architecture':'arm64','os':'linux','config':{'Entrypoint':['/bin/busybox','sh','-c',"trap 'exit 0' TERM INT; while true; do /bin/busybox sleep 3600; done"]},'rootfs':{'type':'layers','diff_ids':['sha256:'+sha(layer)]}})
    manifest = canonical({'schemaVersion':2,'mediaType':'application/vnd.oci.image.manifest.v1+json',
        'config':{'mediaType':'application/vnd.oci.image.config.v1+json','digest':'sha256:'+sha(config),'size':len(config)},
        'layers':[{'mediaType':'application/vnd.oci.image.layer.v1.tar+gzip','digest':'sha256:'+sha(compressed),'size':len(compressed)}]})
    index = canonical({'schemaVersion':2,'manifests':[{'mediaType':'application/vnd.oci.image.manifest.v1+json','digest':'sha256:'+sha(manifest),'size':len(manifest),'platform':{'architecture':'arm64','os':'linux'},'annotations':{'org.opencontainers.image.ref.name':'gnn.local/computeference-busybox:v1'}}]})
    if target.exists() or target.is_symlink():
        raise ValueError('preserving occupied OCI output')
    with tarfile.open(target,'w') as tar:
        for name,body in [('oci-layout',canonical({'imageLayoutVersion':'1.0.0'})),('index.json',index),
                          ('blobs/sha256/'+sha(config),config),('blobs/sha256/'+sha(compressed),compressed),('blobs/sha256/'+sha(manifest),manifest)]:
            entry=tarfile.TarInfo(name)
            entry.size,entry.mode=len(body),0o644
            tar.addfile(entry,io.BytesIO(body))
    return {'path':str(target),'sha256':_sha256(target),'manifest_sha256':sha(manifest),'configuration_sha256':sha(config),'layer_uncompressed_sha256':sha(layer),'busybox_sha256':sha(binary)}


def _validate_cached(receipt, recipe, cache):
    if receipt.get('outcome') != 'passed' or receipt.get('recipe') != recipe:
        raise ValueError('preserving mismatched or failed cached network build')
    for key in ('outputs','build_tools','source_archives'):
        files=receipt.get(key,{})
        if not files or any(Path(path).is_symlink() or not Path(path).is_file() or _sha256(Path(path)) != expected for path,expected in files.items()):
            raise ValueError('cached network source/tool/output identity is stale')
    if not Path(receipt['tools_directory']).resolve().is_relative_to(cache.resolve()):
        raise ValueError('network tool outputs escape their owned recipe cache')


def provision_network_tools(*, jobs=2):
    """Build fixed sources only; preserve all failed logs and existing tool slots."""
    if not is_guest() or platform.system() != 'Linux' or platform.machine() not in ('aarch64','arm64'):
        raise RuntimeError('network native provisioning requires the admitted ARM64 Linux VM')
    recipe = build_contract(jobs)
    storage = Path.home()/'.local/share/computeference/network-v4-builds'
    storage.mkdir(mode=0o700,parents=True,exist_ok=True)
    cache = storage/digest(recipe)
    cache.mkdir(mode=0o700,exist_ok=True)
    manifest_file = cache/'manifest.json'
    if manifest_file.is_file():
        cached = json.loads(manifest_file.read_text())
        _validate_cached(cached,recipe,cache)
        return cached
    attempt = cache/('attempt-'+uuid.uuid4().hex)
    attempt.mkdir(mode=0o700)
    tools = attempt/'tools'
    tools.mkdir(mode=0o700)
    receipt = {'recipe':recipe,'started_at':now(),'outcome':'failed','commands':[],'downloads':[],
               'tools_directory':str(tools),'manifest_path':str(manifest_file),'legacy_slot_modified':False,'qualified':False}
    try:
        names=('make','gcc','g++','dpkg-deb')
        required={name:shutil.which(name) for name in names}
        uv=Path.home()/'.local/bin/uv'
        if any(value is None for value in required.values()) or not uv.is_file():
            raise FileNotFoundError('fixed network build prerequisites make/gcc/g++/dpkg-deb/uv absent')
        required['uv']=str(uv)
        receipt['build_tools']={str(Path(value).resolve()):_sha256(Path(value).resolve()) for value in required.values()}
        archives = attempt/'archives'
        archives.mkdir()
        pin = recipe['pins']
        for name,item in pin['downloads'].items():
            receipt['downloads'].append(_download_pinned(item,archives/name))
        prefix=tools/'ubuntu-root'
        prefix.mkdir()
        def command(argv,cwd=tools,env=None):
            result=_command(argv,cwd,attempt/f'command-{len(receipt["commands"])}.log',timeout=300,env=env)
            receipt['commands'].append(result)
            if result['outcome'] != 'passed':
                raise RuntimeError('fixed network bootstrap command failed; raw log retained')
        for item in pin['ubuntu_dependencies']:
            archive=archives/Path(urllib.parse.urlparse(item['url']).path).name
            receipt['downloads'].append(_download_pinned(item,archive))
            command([required['dpkg-deb'],'-x',str(archive),str(prefix)])
        packet=_extract(archives/'packetdrill-2a8b4d80459e157d5bb7a99fe620c83e5ce036bb.tar.gz',tools/'packetdrill-source')/'gtests/net/packetdrill'
        environment={'PATH':str(prefix/'usr/bin')+':/usr/local/bin:/usr/bin:/bin','BISON_PKGDATADIR':str(prefix/'usr/share/bison')}
        command([str(packet/'configure')],packet,environment)
        command([required['make'],'-j'+str(jobs),'CFLAGS=-I'+str(prefix/'usr/include'),'LDFLAGS=-L'+str(prefix/'usr/lib/aarch64-linux-gnu')],packet,environment)
        k6=_extract(archives/'k6-v1.8.2-linux-arm64.tar.gz',tools/'k6')/'k6'
        ycsb=_extract(archives/'ycsb-rocksdb-binding-0.17.0.tar.gz',tools/'ycsb')
        requirements=project_root()/pin['python_tool_environment']['requirements_lock']
        if _sha256(requirements) != pin['python_tool_environment']['requirements_lock_sha256']:
            raise ValueError('hashed separate Python dependency lock differs from admission')
        shutil.copyfile(requirements,tools/'requirements.lock')
        command([str(uv),'venv','--python',PYTHON_VERSION,str(tools/'venv')])
        python=tools/'venv/bin/python'
        if _sha256(python.resolve()) != PYTHON_SHA256:
            raise ValueError('Python tool worker executable differs from admitted exact runtime')
        command([str(uv),'pip','sync','--python',str(python),'--require-hashes',str(tools/'requirements.lock')],env={'UV_DEFAULT_INDEX':'https://pypi.org/simple','UV_INDEX_URL':'https://pypi.org/simple','UV_NO_CONFIG':'1'})
        protobuf=project_root()/recipe['protobuf_lock']['path']
        if _sha256(protobuf) != recipe['protobuf_lock']['sha256']:
            raise ValueError('protobuf dependency lock changed during bootstrap')
        shutil.copyfile(protobuf,tools/'service-protobuf.lock')
        command([str(uv),'pip','install','--python',str(python),'--require-hashes','--no-deps','-r',str(tools/'service-protobuf.lock')],env={'UV_DEFAULT_INDEX':'https://pypi.org/simple','UV_INDEX_URL':'https://pypi.org/simple','UV_NO_CONFIG':'1'})
        busybox=Path('/usr/bin/busybox').read_bytes()
        if hashlib.sha256(busybox).hexdigest() != pin['oci']['busybox_sha256']:
            raise ValueError('guest BusyBox binary differs from immutable OCI recipe input')
        receipt['oci']=_oci(busybox,tools/'computeference-busybox-v1.oci.tar')
        if receipt['oci']['sha256'] != pin['oci']['oci_tar_sha256']:
            raise ValueError('deterministic OCI rebuild differs from admitted image content')
        outputs=[packet/'packetdrill',k6,tools/'requirements.lock',tools/'service-protobuf.lock',tools/'computeference-busybox-v1.oci.tar',prefix/'usr/sbin/dnsmasq']
        outputs += sorted((ycsb/'lib').glob('*.jar'))
        outputs += sorted((prefix/'usr/include/rocksdb').rglob('*.h'))
        outputs += [tools/'venv/pyvenv.cfg'] + sorted((tools/'venv/lib').glob('python*/site-packages/*.dist-info/RECORD'))
        outputs += [python.resolve()] + [path for site in (tools/'venv/lib').glob('python*/site-packages')
                                        for path in sorted(site.rglob('*')) if path.is_file() and not path.is_symlink() and path.suffix != '.pyc']
        receipt['outputs']={str(path):_sha256(path) for path in outputs}
        receipt['source_archives']={row['path']:row['sha256'] for row in receipt['downloads']}
        receipt['packetdrill_produced_sha256']=_sha256(packet/'packetdrill')
        receipt['packetdrill_matches_legacy_root_install']=receipt['packetdrill_produced_sha256']==pin['packetdrill']['binary_sha256']
        receipt['paths']={'packetdrill':str(packet/'packetdrill'),'k6':str(k6),'ycsb':str(ycsb),
                          'python':str(python),'schemathesis':str(tools/'venv/bin/schemathesis'),
                          'dnsmasq':str(prefix/'usr/sbin/dnsmasq'),'include':str(prefix/'usr/include'),
                          'oci':str(tools/'computeference-busybox-v1.oci.tar')}
        if receipt['build_tools'] != {path:_sha256(Path(path)) for path in receipt['build_tools']}:
            raise ValueError('native build tool identity changed during recipe execution')
        receipt.update(outcome='passed',completed_at=now())
        _validate_cached(receipt,recipe,cache)
        with manifest_file.open('x') as stream:
            json.dump(receipt,stream,indent=2,sort_keys=True)
        legacy=Path.home()/'.local/share/computeference/network-v4-tools'
        if not legacy.exists() and not legacy.is_symlink():
            legacy.symlink_to(tools)
            receipt['legacy_slot_modified']=True
        else:
            receipt['legacy_slot_disposition']='existing slot preserved; adopting a different built tool identity requires explicit new target admission'
    except Exception as error:
        receipt.update(outcome='failed',error={'type':type(error).__name__,'message':str(error)},completed_at=now())
    (attempt/'receipt.json').write_text(json.dumps(receipt,indent=2,sort_keys=True)+'\n')
    return receipt


def resolve_network_tools(*, development_legacy=False):
    """Select an explicit admitted immutable build; never fall back in science."""
    from active_computeference.native.probes import ProbeUnavailable

    if not is_guest():
        raise ProbeUnavailable('native tool resolution requires the admitted VM')
    admission_file=project_root()/'profiles/network-native-build-admission.json'
    if admission_file.is_file():
        admission=json.loads(admission_file.read_text())
        recipe=build_contract(admission['jobs'])
        if digest(recipe) != admission['recipe_sha256']:
            raise ProbeUnavailable('native network build recipe differs from explicit source admission')
        cache=Path.home()/'.local/share/computeference/network-v4-builds'/admission['recipe_sha256']
        manifest_file=cache/'manifest.json'
        if not manifest_file.is_file() or manifest_file.is_symlink() or _sha256(manifest_file) != admission['manifest_sha256']:
            raise ProbeUnavailable('admitted immutable network build manifest is absent or stale')
        manifest=json.loads(manifest_file.read_text())
        _validate_cached(manifest,recipe,cache)
        return {'mode':'admitted-immutable-build','admission':admission,'manifest_sha256':_sha256(manifest_file),
                'recipe_sha256':digest(recipe),'paths':manifest['paths'],'manifest':manifest}
    if not development_legacy:
        raise ProbeUnavailable('scientific collection requires explicit profiles/network-native-build-admission.json')
    root=Path.home()/'.local/share/computeference/network-v4-tools'
    return {'mode':'explicit-development-legacy','scientific_admission':False,
            'paths':{'packetdrill':str(root/'packetdrill-source/packetdrill-2a8b4d80459e157d5bb7a99fe620c83e5ce036bb/gtests/net/packetdrill/packetdrill'),
                     'k6':str(root/'k6/k6-v1.8.2-linux-arm64/k6'),'ycsb':str(root/'ycsb/ycsb-rocksdb-binding-0.17.0'),
                     'python':str(root/'venv/bin/python'),'schemathesis':str(root/'venv/bin/schemathesis'),
                     'dnsmasq':str(root/'ubuntu-root/usr/sbin/dnsmasq'),'include':str(root/'ubuntu-root/usr/include'),
                     'oci':str(root/'computeference-busybox-v1.oci.tar')}}
