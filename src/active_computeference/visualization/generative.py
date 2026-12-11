"""Offline, source-bound model views. Rendering never fits or executes a model."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
from html import escape
from pathlib import Path
from urllib.parse import quote

from ..files import read_project_regular, read_regular
from ..json_codec import canonical, loads

MAX_PRESENTATION_BYTES = 16 * 1024 * 1024


def _freeze(value):
    raw = canonical(value)
    if len(raw) > MAX_PRESENTATION_BYTES:
        raise ValueError("model presentation exceeds 16 MiB")
    return loads(raw)


def _destination(path):
    selected = Path(path).absolute()
    if any(p.is_symlink() for p in (selected, *selected.parents)):
        raise ValueError("model export refuses symlink output paths")
    if selected.exists():
        raise FileExistsError("preserving occupied output; select a new directory")
    return selected


def _svg(width, height, body):
    return ('<svg xmlns="http://www.w3.org/2000/svg" role="img" '
            f'viewBox="0 0 {width} {height}"><title>Source-defined model relationships</title>'
            '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" '
            'orient="auto"><path d="M0,0 L0,6 L7,3 z" fill="#536675"/></marker></defs>'
            '<style>text{font:14px system-ui,sans-serif;fill:#172b3a} .small{font-size:12px} '
            'rect,circle{fill:#f2f7fa;stroke:#0072b2;stroke-width:1.5} '
            'line{stroke:#536675;stroke-width:1.4;marker-end:url(#arrow)}</style>' + ''.join(body) + '</svg>')


def _text(x, y, text, cls=""):
    return f'<text x="{x}" y="{y}" class="{cls}">{escape(str(text))}</text>'


def parameter_svg(model):
    """Render admitted Beta factors; c is assigned/observed, never a learned prior."""
    if model["family"] not in {"beta_bernoulli", "contextual_beta_bernoulli"}:
        raise ValueError("selected parameter view requires a declared Beta-Bernoulli family")
    priors = model["priors"]
    if len(priors) != model["parameter_count"] or not 1 <= len(priors) <= 32:
        raise ValueError("parameter count differs from prior factors")
    body = [_text(24, 28, f'{model["profile_id"]} · {model["name"]}'),
            _text(24, 52, 'Local probability factors; no cross-profile conditional law is implied.', 'small')]
    for index, prior in enumerate(priors):
        y = 88 + index * 100
        context = prior["context_id"]
        label = "scalar rate" if context is None else f'context {index + 1}: {context}'
        body.extend([_text(24, y, label, 'small'),
                     f'<g data-factor="{index}" data-profile="{escape(model["profile_id"], quote=True)}">',
                     f'<rect x="24" y="{y+12}" width="180" height="42" rx="5"/>',
                     _text(34, y + 28, f'α={prior["alpha"]}'), _text(34, y + 47, f'β={prior["beta"]}'),
                     f'<line data-relation="prior-shape" x1="204" y1="{y+33}" x2="320" y2="{y+33}"/>',
                     f'<circle cx="352" cy="{y+33}" r="28"/>', _text(342, y + 38, 'θ'),
                     f'<line data-relation="conditional-observation" x1="380" y1="{y+33}" x2="530" y2="{y+33}"/>',
                     _text(405, y + 22, 'Bernoulli(θ)', 'small'),
                     f'<rect x="532" y="{y+12}" width="120" height="42"/>',
                     _text(545, y + 38, 'observed yₜ'), _text(674, y + 38, 'Beta prior → local rate → observation', 'small'), '</g>'])
    end = 88 + len(priors) * 100
    body.extend([_text(24, end, 'Context labels select a factor; they have no learned context prior here.', 'small'),
                 _text(24, end + 23, 'Independent rate priors do not establish independent native trials. Missing events are not fabricated.', 'small')])
    return _svg(1060, end + 44, body)


def stack_svg(catalog):
    """One source-declared mapping per profile; no arrows between profiles."""
    body = [_text(24, 30, 'Computing profiles → actual selected queries → probability families'),
            _text(24, 55, 'Arrows below are typed source mappings, not a global stack joint or qualification.', 'small')]
    for index, model in enumerate(catalog["models"]):
        y = 82 + index * 43
        identity = escape(model["profile_id"], quote=True)
        body.extend([f'<g data-profile="{identity}">',
                     f'<rect x="22" y="{y}" width="105" height="31" rx="4"/>',
                     _text(34, y + 21, model["profile_id"]),
                     f'<line data-relation="selects" x1="127" y1="{y+16}" x2="190" y2="{y+16}"/>',
                     f'<rect x="192" y="{y}" width="410" height="31" rx="4"/>',
                     _text(203, y + 21, model["observation"]["observable_id"]),
                     f'<line data-relation="instantiates" x1="603" y1="{y+16}" x2="660" y2="{y+16}"/>',
                     _text(672, y + 21, model["family"]), '</g>'])
    return _svg(1060, 95 + len(catalog["models"]) * 43, body)


def composition_svg(composition):
    body = [_text(24, 30, f'Authored finite-regime law · {composition["composition_id"]}'),
            _text(24, 55, 'z selects component laws. Components are conditionally independent given z under this authored model.', 'small'),
            '<rect x="24" y="85" width="165" height="46" rx="7"/>', _text(42, 113, 'shared regime z')]
    for index, component in enumerate(composition["components"]):
        y = 90 + index * 90
        body.extend([f'<line data-relation="regime-condition" x1="189" y1="108" x2="345" y2="{y+20}"/>',
                     f'<rect data-component="{escape(component["component_id"], quote=True)}" x="347" y="{y}" width="650" height="70" rx="5"/>',
                     _text(363, y + 21, component['component_id']),
                     _text(363, y + 41, f'{component.get("profile_id") or "explicit mathematical control"} · {component["family"]}', 'small'),
                     _text(363, y + 61, f'{component["observed_count"]} observed; {component["missing_count"]} missing; {component["observable_id"]}', 'small')])
    return _svg(1060, max(180, 120 + len(composition["components"]) * 90), body)


def _composition(composition, root):
    from ..generative.composition import validate_composition_result

    value = _freeze(composition)
    validate_composition_result(value, root=root)
    return value


STYLE = """body{font:16px/1.5 system-ui,sans-serif;color:#172b3a;margin:0;background:#fff}header,main,footer{max-width:1250px;margin:auto;padding:24px}h1{font-size:2.3rem}a{color:#b4232a;overflow-wrap:anywhere}input,select,button{font:inherit;padding:8px;border:1px solid #8295a2;border-radius:4px}button{color:#b4232a;background:#fff;cursor:pointer}a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #d55e00;outline-offset:3px}.scope{border-left:4px solid #d55e00;background:#fff7ed;padding:15px}.controls{display:flex;gap:14px;flex-wrap:wrap}label{display:grid;gap:4px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;border-bottom:1px solid #dbe3e8;padding:9px;vertical-align:top}th{background:#f2f7fa}code,pre{overflow-wrap:anywhere;white-space:pre-wrap;font-size:13px}img{max-width:100%;height:auto}.diagram{overflow-x:auto;max-width:100%;border:1px solid #dbe3e8;padding:8px;overscroll-behavior-x:contain}.diagram img{display:block;width:1060px;min-width:1060px;max-width:none;height:auto}.diagram:focus-visible{outline:3px solid #d55e00;outline-offset:3px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}.card{background:#f2f7fa;padding:14px}.card strong{font-size:1.8rem}details{margin:12px 0;border:1px solid #dbe3e8;padding:12px}#inspector{scroll-margin-top:15px}caption{text-align:left;font-weight:600;padding:10px}footer{border-top:1px solid #dbe3e8}@media(max-width:600px){header,main,footer{padding:16px}.controls{display:grid;grid-template-columns:1fr}.controls input,.controls select{box-sizing:border-box;width:100%;min-width:0}.cards{grid-template-columns:1fr}h1{font-size:1.8rem}}@media print{.controls,button{display:none}.diagram{overflow:visible;border:0;padding:0}.diagram img{width:100%;min-width:0;max-width:100%}details{display:block}header,main,footer{padding:0}img{break-inside:avoid}}"""

SCRIPT = """const data=JSON.parse(document.getElementById('model-data').textContent);const rows=[...document.querySelectorAll('[data-row-profile]')];const search=document.getElementById('search'),category=document.getElementById('category'),family=document.getElementById('family');function filter(){let n=0;for(const row of rows){const m=data.models.find(x=>x.profile_id===row.dataset.rowProfile);row.hidden=!((category.value==='all'||category.value===m.category)&&(family.value==='all'||family.value===m.family)&&row.textContent.toLowerCase().includes(search.value.toLowerCase()));if(!row.hidden)n++;}document.getElementById('count').textContent=n+' of '+rows.length+' profiles shown';}for(const control of [search,category,family])control.addEventListener('input',filter);function element(tag,text){const e=document.createElement(tag);e.textContent=text;return e;}function inspect(id){const m=data.models.find(x=>x.profile_id===id),target=document.getElementById('inspector');target.replaceChildren();target.append(element('h2',m.profile_id+' · '+m.name));target.append(element('p',m.family+' · '+m.parameter_count+' rate parameter(s). Native adequacy/calibration/qualification are not established by this source view.'));const img=document.createElement('img');img.src=data.parameter_images[id];img.alt='Local Beta factors and conditional observation arrows for '+id;const viewport=document.createElement('div');viewport.className='diagram';viewport.tabIndex=0;viewport.setAttribute('role','region');viewport.setAttribute('aria-label','Scrollable local factor diagram for '+id);viewport.append(img);target.append(viewport);const download=document.createElement('a');download.href='parameters-'+id+'.svg';download.textContent='Open full local-factor SVG';target.append(download);for(const [title,value] of [['Native trial and event meanings',m.observation],['Probability law and assumptions',m.law],['Native contract',m.native_contract],['Ordered priors and contexts',{context_ids:m.context_ids,priors:m.priors}],['Actual compiled variables, connections and equations',{variables:m.variables,connections:m.connections,equations:m.equations}]]){const d=document.createElement('details');d.append(element('summary',title),element('pre',JSON.stringify(value,null,2)));target.append(d);}for(const key of ['query','sidecar']){const p=document.createElement('p'),a=document.createElement('a');a.href=data.source_links[m[key].path];a.textContent=m[key].path;p.append(a,element('code',' SHA256 '+m[key].sha256));target.append(p);}target.focus();}for(const b of document.querySelectorAll('[data-select]'))b.addEventListener('click',()=>inspect(b.dataset.select));filter();"""


def _encoded_svg(svg):
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode()).decode('ascii')


def html_document(catalog, images, links, composition=None):
    """Text-only DOM updates and escaped JSON keep source labels inert."""
    data = {**catalog, 'parameter_images': images, 'source_links': links}
    payload = canonical(data).decode().replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    rows = []
    for model in catalog['models']:
        identity = escape(model['profile_id'], quote=True)
        rows.append(f'<tr data-row-profile="{identity}"><td><button data-select="{identity}" type="button">{identity}</button></td>'
                    f'<td>{escape(model["name"])}</td><td>{escape(model["observation"]["observable_id"])}</td><td>{escape(model["category"])}</td><td>{escape(model["family"])}</td>'
                    f'<td>{model["parameter_count"]}</td><td>{escape(", ".join(model["context_ids"]) or "scalar; no context axis")}</td><td>source-defined; native validation unassessed</td></tr>')
    families = ''.join(f'<option>{escape(family)}</option>' for family in sorted({m['family'] for m in catalog['models']}))
    composition_body = '<p>No explicit composition result supplied. No coupling is inferred from computing-stack links.</p>'
    if composition is not None:
        weights = ''.join(f'<tr><td>{escape(r["regime_id"])}</td><td>{escape(str(r["prior"]))}</td><td>{escape(str(r["log_evidence"]))}</td><td>{escape(str(r["posterior_probability"]))}</td></tr>' for r in composition.get('regimes', []))
        if not weights:
            weights = '<tr><td colspan="4">No posterior regime weights are available for this outcome.</td></tr>'
        composition_body = ('<p>Status: '+escape(str(composition['status']))+'. This is an explicitly authored finite-regime law, separate from the existing stack ontology.</p>'
            '<div class="diagram" tabindex="0" role="region" aria-label="Scrollable authored composition diagram"><img src="'+_encoded_svg(composition_svg(composition))+'" alt="Shared regime conditions each explicitly selected component"></div><p><a href="composition.svg">Open full composition SVG</a> · <a href="composition.json">Retained composition JSON</a></p>'
            '<div class="scroll"><table><caption>Retained regime weights; null means unavailable, never zero</caption><thead><tr><th>Regime</th><th>Prior</th><th>Log evidence</th><th>Posterior weight</th></tr></thead><tbody>'+weights+'</tbody></table></div>'
            '<details><summary>Joint law, assumptions and retained conditional results</summary><pre>'+escape(canonical({k: composition.get(k) for k in ('joint_law','scope','assumptions','posterior','error')}).decode())+'</pre></details>'
            '<p>A mixture is not collapsed into a single Beta posterior. Rendering supplied values neither creates nor authenticates native observations.</p>')
    counts = catalog['counts']
    summaries = [(counts['profiles'], 'selected profiles'), (counts['scalar'], 'scalar rate models'),
                 (counts['contextual'], 'contextual rate models'), (counts['rate_parameters'], 'rate parameters'),
                 (len({m['family'] for m in catalog['models']}), 'families used by selected queries'),
                 (len(catalog['family_definitions']), 'admitted inference families; planning is separate')]
    cards = '<div class="cards" aria-label="Actual selected model census">' + ''.join('<div class="card"><strong>'+escape(str(value))+'</strong><br>'+escape(label)+'</div>' for value,label in summaries) + '</div>'
    source_rows = ''.join('<tr><td><a href="'+escape(links[path],quote=True)+'">'+escape(path)+'</a></td><td><code>'+escape(binding['sha256'])+'</code></td></tr>' for path,binding in sorted(catalog['source_bindings'].items()))
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><title>Computing model explorer</title><style>'+STYLE+'</style></head><body><header><h1>Computing model explorer</h1><p>Actual selected models, local probability factors and source-defined stack mappings.</p><p class="scope">This view loads no collectors, performs no fitting and creates no observations. Model structure, mathematical confirmation, historical evidence and native qualification remain separate. Profile and capability links are not conditional probability edges.</p><nav><a href="#profiles">Profiles</a> · <a href="#stack">Stack map</a> · <a href="#composition">Explicit composition</a> · <a href="#sources">Sources</a></nav></header><main>'
            '<section id="profiles"><h2>Selected computing profiles</h2>'+cards+'<div class="controls"><label>Find profile or context<input id="search" type="search"></label><label>Category<select id="category"><option value="all">All categories</option><option value="hardware">Hardware / OS</option><option value="software">Software / distributed</option></select></label><label>Probability family<select id="family"><option value="all">All families</option>'+families+'</select></label></div><p id="count" aria-live="polite"></p><div class="scroll"><table><caption>Every selected profile; counts are scope, never completion</caption><thead><tr><th>Profile</th><th>Computing domain</th><th>Observable</th><th>Category</th><th>Family</th><th>Rates</th><th>Ordered contexts</th><th>Status</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></section><section id="inspector" tabindex="-1" aria-live="polite"><h2>Inspect a local model</h2><p>Select a profile to show its actual priors, factor arrows, event meanings and source identities. Full records remain in model-catalog.json.</p></section>'
            '<section id="stack"><h2>Complete compute-stack mapping</h2><div class="diagram" tabindex="0" role="region" aria-label="Scrollable complete stack mapping"><img src="'+_encoded_svg(stack_svg(catalog))+'" alt="All selected computing profiles map to their selected query and family"></div><p><a href="stack-map.svg">Open full stack-map SVG</a></p><p>Solid arrows record selects and instantiates. The typed source graph and obligations remain available in model-catalog.json. No cross-profile probabilistic edge is invented.</p></section><section id="composition"><h2>Explicit generative composition</h2>'+composition_body+'</section><section id="sources"><h2>Source identities</h2><p>Catalog SHA256 <code>'+escape(catalog['catalog_sha256'])+'</code>. Current source identity was checked before rendering; a digest alone is not scientific validation.</p><div class="scroll"><table><thead><tr><th>Project source</th><th>SHA256</th></tr></thead><tbody>'+source_rows+'</tbody></table></div></section><p><a href="model-catalog.json">Complete catalog JSON</a> · <a href="models.csv">Model CSV</a> · <a href="parameters.csv">Parameter CSV</a> · <a href="stack-map.svg">Vector stack map</a> · <a href="manifest.json">Export manifest</a></p></main><footer>Missing observations remain explicit. Context assignment does not have a learned prior. Independent rate priors do not establish independent native trials. Historical qualifications do not transfer to changed sources.</footer><script type="application/json" id="model-data">'+payload+'</script><script>'+SCRIPT+'</script></body></html>')


def _csv(rows, fields):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()



def _portable_sources(catalog, composition, root):
    """Copy only exact admitted sources, never discover native/history payloads."""
    package = Path(__file__).resolve().parents[1]
    selected = {}

    def admit(name, base, relative, binding):
        payload = read_project_regular(base, relative, 4 * 1024 * 1024)
        if len(payload) != binding["bytes"] or hashlib.sha256(payload).hexdigest() != binding["sha256"]:
            raise ValueError("portable source differs from its admitted identity: " + name)
        target = "sources/" + name
        if target in selected and selected[target] != payload:
            raise ValueError("conflicting portable source identities: " + name)
        selected[target] = payload
        if len(selected) > 1024 or sum(map(len, selected.values())) > 64 * 1024 * 1024:
            raise ValueError("portable sources exceed the file/64 MiB budget")

    for name, binding in sorted(catalog["source_bindings"].items()):
        admit(name, root, name, binding)
    prefix = "src/active_computeference/"
    for name, binding in sorted(catalog.get("implementation_sources", {}).items()):
        if not name.startswith(prefix):
            raise ValueError("unsupported catalog implementation source path")
        admit(name, package, name.removeprefix(prefix), binding)
    if composition is not None:
        for name, binding in sorted(composition["source_receipt"]["before"].items()):
            if name.startswith("@implementation/"):
                relative = name.removeprefix("@implementation/")
                admit(prefix + relative, package, relative, binding)
            else:
                admit(name, root, name, binding)
    return selected


def render_model_explorer(catalog, destination, composition=None, *, root=None):
    """Validate live source identities and export supplied data; never run inference."""
    from ..development import _destination as software_destination
    from ..generative.catalog import validate_catalog
    from ..paths import project_root

    renderer = read_regular(Path(__file__), 1024 * 1024)
    root = Path(root or project_root()).resolve()
    destination = _destination(destination)
    destination = software_destination(root, destination, create=False)
    catalog = _freeze(catalog)
    validate_catalog(catalog, root=root)
    composition = None if composition is None else _composition(composition, root)
    files = {'model-catalog.json': canonical(catalog) + b'\n', 'stack-map.svg': stack_svg(catalog).encode()}
    images = {}
    for model in catalog['models']:
        svg = parameter_svg(model)
        name = 'parameters-' + model['profile_id'] + '.svg'
        files[name] = svg.encode()
        images[model['profile_id']] = _encoded_svg(svg)
    if composition is not None:
        files['composition.json'] = canonical(composition) + b'\n'
        files['composition.svg'] = composition_svg(composition).encode()
    observation_fields = ('observable_id', 'units', 'trial', 'event_one', 'event_zero', 'required_context',
                          'retained_observable', 'discarded_native_state')
    models = [{'profile_id': m['profile_id'], 'category': m['category'], 'name': m['name'],
               **{key: m['observation'][key] for key in observation_fields}, 'family': m['family'],
               'parameter_count': m['parameter_count'], 'context_ids': ';'.join(m['context_ids']), 'query': m['query']['path'],
               'query_sha256': m['query']['sha256'], 'native_contract': m['native_contract'],
               'native_validation': 'unassessed by this source view'} for m in catalog['models']]
    parameters = [{'profile_id': m['profile_id'], 'context_id': p['context_id'], 'alpha': p['alpha'], 'beta': p['beta']}
                  for m in catalog['models'] for p in m['priors']]
    files['models.csv'] = _csv(models, list(models[0]))
    files['parameters.csv'] = _csv(parameters, ['profile_id', 'context_id', 'alpha', 'beta'])
    source_payloads = _portable_sources(catalog, composition, root)
    files.update(source_payloads)
    links = {name.removeprefix('sources/'): quote(name, safe='/') for name in source_payloads}
    files['index.html'] = html_document(catalog, images, links, composition).encode()
    if sum(map(len, files.values())) > 64 * 1024 * 1024:
        raise ValueError('model export exceeds aggregate presentation budget')
    # A second live check catches changed inputs before any export directory exists.
    validate_catalog(catalog, root=root)
    if composition is not None:
        _composition(composition, root)
    if read_regular(Path(__file__), 1024 * 1024) != renderer:
        raise ValueError("model renderer source changed during presentation")
    destination = software_destination(root, destination)
    for name, payload in files.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    manifest = {'schema_version': 'active-computeference.model-explorer.v1', 'status': 'completed',
                'renderer_sha256': hashlib.sha256(renderer).hexdigest(), 'renderer_source_stable': True,
                'catalog_sha256': catalog['catalog_sha256'], 'composition_result_sha256': None if composition is None else composition['result_sha256'],
                'inputs': catalog['source_bindings'], 'portable_source_files': len(source_payloads), 'model_count': len(catalog['models']), 'parameter_count': len(parameters),
                'native_qualification': False, 'inference_executed': False, 'observations_generated': False,
                'outputs': {name: {'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload)} for name, payload in sorted(files.items())},
                'limits': ['Live file identity is not scientific validation.', 'No global posterior is inferred from source/ontology links.',
                           'Supplied composition results retain their own source, data and mathematical scope.', 'HTML interaction requires separate real browser review.']}
    (destination / 'manifest.json').write_bytes(canonical(manifest) + b'\n')
    return manifest
