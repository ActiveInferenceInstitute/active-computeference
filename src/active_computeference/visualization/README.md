# Retained evidence visualization

This package reads retained bytes and renders presentation artifacts. It imports no collector, inference worker, scheduler, control operation, VM manager or workload runner. Numerical/native experiments remain in the dedicated VM. Rendering an interval already present in a retained response does not fit a new model.

The public interfaces are `load_evidence(root, catalog)` and `render_evidence(root, catalog, destination)`. Existing `figures.write_figures` and `reporting.build_report` interfaces remain available independently. The modules separate admission (`data.py`, `profiling.py`), scientific plotting (`plots.py`, `profile_plots.py`), escaped HTML (`html.py`, `profile_html.py`) and export orchestration (`render.py`).

From a checkout that holds the retained inputs, with the optional reports dependency installed:

```sh
uv sync --locked --extra reports
uv run python -m active_computeference.visualization.render \
  --catalog profiles/visualization_inputs.json \
  --output output/reports/phase3/visualization
```

This public snapshot does not include the retained inputs named by that catalog, so the command stops with `FileNotFoundError` here. With an installed package, supply an explicit root/catalog containing the retained inputs; an installed wheel does not implicitly contain experimental results. Matplotlib is optional. Without it, HTML, data and CSV exports still complete and the manifest records static figures as unavailable.

## Input admission

The catalog has schema version `active-computeference.visual-inputs.v1`, a human-readable `cohort`, and `sources` keyed by role. Every source reference contains a relative `path` and exact lowercase SHA-256. Required roles are `readiness`, `release`, `capabilities`, `backend`, `h09_campaign`, `h09_figures` and `h09_groups`. A `profiling_inventory` role is optional. Files appearing elsewhere under `output/` are never discovered or admitted automatically.

The reader refuses path traversal, absolute paths, symlink components, non-regular/oversized/changed files, hash mismatches, duplicate JSON keys and non-finite values. It checks all thirty selected profiles, five composition scopes, explicit qualification decisions and consistent totals. Backend rows retain the actual executed identity, algorithm, diagnostic gate, declared tolerance and unassessed metrics. No unavailable backend is substituted. H09 transitive admission rechecks the original typed request/response hashes, native event counts, controlled workload probabilities, group totals and the bound derived CSV/figure manifest.

The optional profile inventory uses schema version `active-computeference.visual-profile-inventory.v1` and an explicit `receipts` list. Each entry has `label`, `path`, `sha256` and may carry curator annotations such as `memory_scope_note` and `memory_comparison_admissible`. The reader binds CPython3.15, source, VM, workload and probe identities. Baseline iteration accounting and summaries are checked against raw repetitions. Sampling-window iteration counts remain variable. Frame fractions and complete sample totals are checked against retained observed counts. Inconclusive receipts and failed/unavailable probes remain visible.

An inventory annotation does not alter an original receipt. Earlier Python allocation windows that also include receipt/runtime metadata must carry that limitation; they do not support workload-only memory comparisons. There is no automatic before/after comparison, speedup inference, confidence interval or claim of achieved sampler frequency. Synthetic `<native>` attribution does not unwind C stacks. Raw flamegraph/CAS references remain evidence references, not automatically executed or loaded files.

## Exports and interpretation

`manifest.json` binds every rendered output by SHA-256 and size, the input catalog and transitive profiling receipt references, the renderer source files and renderer runtime. Its Python/Matplotlib versions describe rendering, separately from experiment runtimes. `evidence.json` retains the admitted presentation data; CSVs preserve complete profile scope, metric rows and timing repetitions.

The static figures export PNG, PDF and text-preserving SVG. PDF/SVG metadata use a fixed `2000-01-01` sentinel and SVG IDs use a fixed salt so identical inputs and renderer dependencies produce identical bytes; this sentinel is not an observation or experiment date. Actual assessment/measurement dates stay in the retained data. Figure captions state axis quantities, units, reduction rules and exclusions. Exact zero is never replaced by an invented logarithmic floor. H09 predictive interval bars come from retained VM results and apply only to their admitted validation/held-out groups.

The standalone HTML embeds its scientific graphics and data, loads no remote assets, and requires no server. Native controls filter profiles and show selected capability IDs/assessment reasons. Essential outcomes remain readable without interaction. Text/shape supplement color; the HTML has semantic tables, labeled controls, keyboard focus and dynamic-status announcements. Static figure visual inspection and HTML structural tests remain different checks. The task browser policy blocked local `file://` preview, so no browser rendering/interaction verification is claimed for this delivery.

Capability bars count required selected scope, never percent complete. Historical software coverage and bounded probe outcomes do not validate the expanded current source. Neither integrity checks nor attractive graphics grant scientific qualification. The selected gate remains unsuccessful until the underlying assurance system has actual evidence satisfying all declared obligations.

## Current model explorer

`generative.render_model_explorer(catalog, destination, composition=None, root=None)` exports source-defined model structure independently of the historical retained-evidence atlas. It validates a live core model catalog, includes every selected profile and prior factor, and optionally renders a retained finite-regime composition. It performs no fitting or collection.

The fresh export contains an interactive offline HTML inspector, all-profile stack map, per-profile parameter SVG, exact model/parameter CSV, catalog JSON, optional composition JSON/SVG, bound source copies and an output manifest. Source links remain valid when the complete export moves. Domain labels, event observables, context axes, family counts, rate parameters and qualification status have distinct meanings. On small screens, diagrams scroll at a readable width rather than shrinking their labels.

The older atlas still requires its declared historical custody inputs; missing records remain unavailable. Its JSON and contained file reads use the shared strict admission path, and output creation preserves occupied directories.
