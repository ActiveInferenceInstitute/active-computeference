"""A local, self-contained evidence explorer with no remote assets or network calls."""

from __future__ import annotations

import base64
import json
from html import escape
from pathlib import Path

STYLE = """
:root{color-scheme:light;--ink:#172b3a;--muted:#536675;--line:#dbe3e8;--blue:#0072b2;--paper:#fff;--wash:#f3f7f9}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:17px/1.6 system-ui,-apple-system,sans-serif}
main,header,footer{max-width:1280px;margin:auto;padding:2.2rem 2rem}header{padding-bottom:1rem}h1{font-size:clamp(2rem,4vw,3.6rem);line-height:1.1;letter-spacing:-.035em;font-weight:650;max-width:1000px}h2{font-size:1.65rem;line-height:1.2;margin-top:2.5rem}h3{font-size:1.2rem;margin:1.4rem 0 .5rem}p{max-width:86ch}a{color:#005f95;text-underline-offset:.2em}a:focus-visible,button:focus-visible,input:focus-visible{outline:3px solid #d55e00;outline-offset:3px}.eyebrow{letter-spacing:.12em;text-transform:uppercase;font-size:.8rem;font-weight:650;color:var(--muted)}.lead{font-size:1.2rem;max-width:83ch}.scope{border-left:4px solid #d55e00;padding:1rem 1.2rem;background:#fff8f3}.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:2rem;border-block:1px solid var(--line);padding:1.4rem 0}.metric strong{font-size:2.1rem;line-height:1.2;display:block;font-weight:650}.metric span{display:block;color:var(--muted);font-size:.9rem}nav{display:flex;gap:1.3rem;flex-wrap:wrap;border-top:1px solid var(--line);padding-top:1rem}section{scroll-margin-top:1rem}.quiet,figcaption{color:var(--muted);font-size:.9rem}figure{margin:2rem 0}figure img{width:100%;height:auto;display:block}figcaption{max-width:100ch;margin:.8rem 0}.table-scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{text-align:left;padding:.65rem .7rem;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-size:.78rem;letter-spacing:.04em;text-transform:uppercase}th:first-child,td:first-child{padding-left:0}td.num{font-variant-numeric:tabular-nums;text-align:right}code{font-size:.85em;overflow-wrap:anywhere}button{font:inherit;color:var(--blue);background:transparent;border:0;text-decoration:underline;text-underline-offset:.2em;padding:.25rem;cursor:pointer}label{font-weight:600}input{font:inherit;max-width:100%;padding:.45rem .6rem;border:1px solid #8295a2;border-radius:3px;margin:.5rem 0 1rem}.detail{background:var(--wash);padding:1.2rem 1.5rem;margin:1.2rem 0}.detail ul{columns:2;column-gap:2rem;list-style:none;padding:0}.detail li{break-inside:avoid;overflow-wrap:anywhere;margin:.35rem 0}.detail h3{margin-top:0}.unavailable{border-left:3px solid #8295a2;padding-left:1rem}.provenance td{word-break:break-word}details{padding:.7rem 0;border-bottom:1px solid var(--line)}summary{cursor:pointer;font-weight:600}footer{border-top:1px solid var(--line);color:var(--muted);font-size:.9rem}@media(max-width:650px){main,header,footer{padding:1.2rem}.metrics{grid-template-columns:1fr;gap:.8rem}.metric strong{font-size:1.6rem;display:inline;margin-right:.5rem}.metric span{display:inline}.detail ul{columns:1}th,td{padding:.55rem}.lead{font-size:1.05rem}}@media print{nav,.filter{display:none}body{font-size:11pt}main,header,footer{max-width:none;padding:0}figure{break-inside:avoid}h2{break-after:avoid}.table-scroll{overflow:visible}}
"""

SCRIPT = """
const model=JSON.parse(document.getElementById('evidence-data').textContent);
const profileRows=[...document.querySelectorAll('#profiles tbody tr')];
const filter=document.getElementById('profile-filter');
filter.addEventListener('input',()=>{const q=filter.value.toLowerCase();let n=0;for(const row of profileRows){row.hidden=!row.textContent.toLowerCase().includes(q);if(!row.hidden)n++;}document.getElementById('filter-count').textContent=n+' of '+profileRows.length+' profiles shown';});
const detail=document.getElementById('profile-detail');
for(const button of document.querySelectorAll('[data-profile]')){button.addEventListener('click',()=>{
 const row=model.profiles.find(p=>p.profile_id===button.dataset.profile);detail.replaceChildren();
 const heading=document.createElement('h3');heading.textContent=row.profile_id+' · '+row.name;detail.append(heading);
 const status=document.createElement('p');status.textContent='Retained bounded probe: '+row.probe_outcome+'. Qualification: '+(row.qualified?'qualified':'unqualified')+'. Selected scope: '+row.required_capabilities.length+' obligations.';detail.append(status);
 const list=document.createElement('ul');for(const name of row.required_capabilities){const li=document.createElement('li');li.textContent=name;list.append(li);}detail.append(list);
 const reasons=document.createElement('p');reasons.textContent='Retained assessment: '+row.reasons.join('; ');detail.append(reasons);
});}
"""


def html_document(data: dict, figures: dict, directory: Path, source_links: dict[str, str]) -> str:
    """Escape all retained strings; JSON payloads cannot terminate their script element."""

    def e(value):
        return escape(str(value), quote=True)

    required = sum(len(row["required_capabilities"]) for row in data["profiles"])
    composition_count = sum(len(values) for values in data["compositions"].values())
    rows = "".join(
        f'<tr><td><button type="button" data-profile="{e(row["profile_id"])}">{e(row["profile_id"])}</button></td>'
        f'<td>{e(row["name"])}</td><td class="num">{len(row["required_capabilities"])}</td>'
        f"<td>{e(row['probe_outcome'])}</td><td>{'qualified' if row['qualified'] else 'unqualified'}</td></tr>"
        for row in data["profiles"]
    )
    graphics = (
        ""
        if figures["status"] == "completed"
        else f'<p class="unavailable">Static figures unavailable: {e(figures["reason"])}</p>'
    )
    for figure in figures["figures"]:
        svg = next(name for name in figure["files"] if name.endswith(".svg"))
        encoded = base64.b64encode((directory / svg).read_bytes()).decode("ascii")
        links = " · ".join(
            f'<a href="{e(name)}">{e(name.rsplit(".", 1)[1].upper())}</a>' for name in figure["files"]
        )
        graphics += f'<figure id="{e(figure["name"])}"><img src="data:image/svg+xml;base64,{encoded}" alt="{e(figure["caption"])}"><figcaption>{e(figure["caption"])} {links}<br>Scope: {e(figure["scope"])}</figcaption></figure>'
    compositions = "".join(
        f"<details><summary>{e(name)} · {len(values)} required obligations</summary><ul>"
        + "".join(f"<li><code>{e(value)}</code></li>" for value in values)
        + "</ul></details>"
        for name, values in data["compositions"].items()
    )
    provenance = "".join(
        f'<tr><td>{e(name)}</td><td><a href="{e(source_links[name])}">{e(ref["path"])}</a></td><td><code>{e(ref["sha256"])}</code></td></tr>'
        for name, ref in data["sources"].items()
    )
    unassessed = "".join(
        f"<li>{e(row['family'])} · {e(row['backend'])} · {e(row['metric'])}: {e(row['unassessed_metrics'])}</li>"
        for row in data["backend_rows"]
        if row["unassessed_metrics"]
    )
    validation = data["software_validation"]
    coverage = validation["python_package_coverage"]
    profiling = data["profiling"]
    if profiling.get("status") == "unavailable":
        profiling_body = f'<p class="unavailable">Unavailable: {e(profiling["reason"])}</p>'
    else:
        from .profile_html import profile_html

        profiling_body = profile_html(profiling, source_links)
    payload = (
        json.dumps(data, separators=(",", ":"), allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>{e(data["title"])}</title><style>{STYLE}</style></head>
<body><header><p class="eyebrow">Executable GNN research · retained evidence</p><h1>Active_Computeference<br>Evidence atlas</h1><p class="lead">Explore selected scope, historical VM computations and their remaining qualification obligations. Native semantics, statistical inference and scientific qualification retain separate meanings.</p>
<p class="scope"><strong>{data["qualified_profiles"]}/30 selected profiles qualified.</strong> The strict whole-stack gate is {"successful" if data["full_stack_qualified"] else "unsuccessful"}. Physical hardware behavior remains excluded. Bounded passing probes do not establish full selected conformance, calibration or composition.</p>
<p class="quiet">Cohort: {e(data["cohort"])}. Assessment retained at {e(data["assessment_at"])}.<br>Historical execution source: <code>{e(data["execution_source_sha256"])}</code>. Rendering creates no new measurements.</p>
<nav aria-label="Evidence sections"><a href="#profiles">Profiles</a><a href="#graphics">Figures</a><a href="#compositions">Compositions</a><a href="#validation">Software validation</a><a href="#profiling">Profiling</a><a href="#provenance">Provenance</a></nav></header>
<main><div class="metrics" aria-label="Selected required scope"><div class="metric"><strong>{len(data["profiles"])}</strong><span>selected profiles</span></div><div class="metric"><strong>{required}</strong><span>required layer capabilities</span></div><div class="metric"><strong>{composition_count}</strong><span>required composition obligations</span></div></div>
<section id="profiles"><h2>Thirty profiles, independent obligations</h2><p>The last retained bounded native probe is historical evidence. Qualification is the retained strict assessment. Select a profile to inspect its full required scope; capability counts express breadth, not percent complete.</p><div class="filter"><label for="profile-filter">Find a profile</label><br><input id="profile-filter" type="search" placeholder="Profile ID, name or outcome"><span id="filter-count" class="quiet" aria-live="polite">30 of30 profiles shown</span></div><div class="table-scroll"><table><caption class="quiet">Historical bounded outcomes and retained strict qualification</caption><thead><tr><th>Profile</th><th>Layer</th><th>Required</th><th>Bounded probe</th><th>Qualification</th></tr></thead><tbody>{rows}</tbody></table></div><div class="detail" id="profile-detail" aria-live="polite"><h3>Selected scope</h3><p>Choose a profile ID to inspect its requirements and retained assessment reasons.</p></div></section>
<section id="graphics"><h2>Scientific figures from retained results</h2>{graphics}<p>H09: {data["h09"]["native_calls"]:,} actual read calls across disjoint controlled groups; {data["h09"]["verified_typed_calls"]} typed request/response pairs verified. Training, validation, held-out and changed-context observations remain separate. Interval bars are retained predictive count intervals, scaled by group size.</p><details><summary>Unassessed backend metrics</summary><ul>{unassessed or "<li>No additional unassessed metric names were retained in these plotted comparison rows.</li>"}</ul></details></section>
<section id="compositions"><h2>Five required compositions</h2><p>The scope below is required in full. Native request/storage pilots provide bounded evidence; successful pilots do not discharge every selected obligation. CPU/DMA, firmware handoff and retry campaigns remain independent requirements.</p>{compositions}</section>
<section id="validation"><h2>Software validation is a separate evidence plane</h2><p>The historical phase2 source retained <strong>{validation["host_passed"]:,} passing tests</strong> and {validation["host_skipped"]} skipped tests. Its statement-plus-branch first-party Python gate was <strong>{coverage["percentage"]:.4f}%</strong> against {coverage["threshold"]}% required. Unrun modules remain in the denominator; vendored/resource copies are excluded. These numbers do not certify the current expanded source or native scientific accuracy.</p><p>Standalone installation: {e(validation["standalone_core_install"])}. Retained verification status: {e(validation["ruff"])}. <a href="evidence.json">Machine-readable presentation data</a> · <a href="manifest.json">Figure and input manifest</a> · <a href="profiles.csv">Profile inventory CSV</a> · <a href="backend-metrics.csv">Backend metric CSV</a></p></section>
<section id="profiling"><h2>Python3.15 runtime profiling</h2>{profiling_body}<p class="quiet">Only actual VM receipts can populate this panel. Timing repetitions, profiling overhead, source/runtime identities and unavailable samplers must remain explicit. A rendering time is not an experiment measurement.</p></section>
<section id="provenance"><h2>Hash-bound provenance</h2><p>Every input below was read as a bounded regular file and SHA-256 checked before rendering. H09 raw typed calls were checked transitively. Links target retained local files; this page loads no remote assets or services.</p><div class="table-scroll"><table class="provenance"><thead><tr><th>Role</th><th>Retained input</th><th>SHA-256</th></tr></thead><tbody>{provenance}</tbody></table></div></section>
</main><footer>Preserve unsuccessful outcomes and discrepancies. Regression adoption is a separate review decision. All numerical and native experiments underlying this atlas ran in the dedicated VM; this export only reads retained bytes.</footer><script id="evidence-data" type="application/json">{payload}</script><script>{SCRIPT}</script></body></html>"""
