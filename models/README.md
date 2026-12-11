# Native GNN models

The files here use the upstream Generalized Notation Notation Markdown language,
parsed by the pinned upstream `MarkdownGNNParser`. They are executable inputs to
this project's admitted inference families, or explicitly non-executable native
interface projections. They are not a separate look-alike YAML model language.

`examples/` contains four normative mathematical controls (`beta_bernoulli`,
`gaussian_mean`, `hmm`, `lgssm`) and separate synthetic empirical candidates.
The parameters are mathematical fixtures. No candidate is fitted to hardware
measurements and neither an example nor its empirical designation establishes
stack calibration. Observations are supplied separately to inference.

`resource_control.gnn.md` adds a synthetic two-action discrete POMDP for
planning. Its native B is `[next_state,previous_state,action]`, compiled to
`transition[action,previous_state,next_state]`. Native C supplies a strictly
positive normalized observation-preference distribution. Plans are proposals;
this model does not authorize real-system actuation.

`layers/` contains all 30 source-inventory layers, H01–H14 and S01–S16, as native
GNN semantic projection documents. Each declaration denotes a supplied event
field, not a finite-state replacement for a native machine, protocol or proof.
Their sidecars declare `family: semantic_projection`, `executable: false` and
`status: projection_only`. Inference must reject them as executable models.
Layer implementations and calibration receipts are separate evidence.

Each GNN document has a neighboring `.stack.yaml` sidecar with the single
`active_computeference` namespace. The sidecar binds the exact filename and
SHA-256, declares its family and normative/empirical role, and records layer
contracts and evidence status. Native numerical values remain in the GNN file;
sidecars cannot override them. Update the hash deliberately after editing a GNN
source. A changed hash does not certify the new semantics.

HMM native A is `P(observation | state)` with shape `[observation,state]`; native
B is `P(next_state | previous_state)` with shape `[next_state,previous_state]`.
Both are column-stochastic. The loader explicitly transposes them to the API's
row-stochastic `emission[state,observation]` and
`transition[previous_state,next_state]`. D is the initial state distribution.
Passive two-dimensional B is currently admitted; control-indexed B is rejected.

LGSSM native F/H/Q/R/prior_mean/prior_cov currently admit only a scalar latent
state and scalar observation. The loader compiles them into scalar transition,
observation and variance fields; the first observation measures the initial
state before any transition. A larger matrix is rejected, never flattened.

`load_model(path)` validates the nine upstream compliance sections, duplicates,
concrete dimensions, numeric shapes, references, finiteness and family-specific
admission. It does not run the full upstream formal-validator pipeline or
execute equations. Unknown native sections survive as extensions. The stable
semantic projection excludes upstream generated AST identifiers/timestamps;
provenance retains separate raw source and sidecar hashes.

## Executable queries for every layer

`queries/` adds a separate native GNN statistical query for each of the 30
layers. `index.json` maps each ID to its named observable and source-bound
model/sidecar. These queries accept independently supplied binary observations
for a declared trial denominator: trap frequency, descriptor errors, cache hits,
transaction aborts, missing known spans and the other layer-specific events.
Each document defines exactly what zero and one mean, the necessary workload
and fault context, retained observations, discarded native state and remaining
evidence gaps. Positive service events such as cache hits retain their own
meaning; a one is not universally an error.

All queries declare native `alpha=1`, `beta=1`: a uniform Beta research prior.
It is an explicit exchangeability/modeling assumption, not fitted measurements.
No observations or posterior values are supplied by these sources. Missing,
unknown and censored outcomes are not fabricated binary values. Target,
workload, fault and measurement contexts must remain bound to actual retained
trials; correlated trials require grouping or a separately reviewed model.

These models provide real numerical inference capability for native observable
rates while the original `layers/` documents continue to describe the broader
native contracts without executable dynamics. A posterior estimate does not
qualify a layer, establish calibration, prove causality or alter normative
contracts. Independent held-out validation and explicit discrepancy review
remain separate obligations. Queries neither execute fault injections nor
authorize physical/VM/controller actions.

## Explicit cross-domain joints

`compositions/` adds six separate, SHA-bound GNN mathematical controls and a finite shared-regime joint specification. The demonstration maps synthetic deadline/abort events to H10, S02 and S11 under explicitly authored assumptions. It does not replace `profiles/empirical_queries.json`, fit the sixty selected rates or make all thirty semantic projections executable. Every component/regime uses a real GNN source; the joint preserves source dimensions, units, observation semantics and declared horizons. See [the composition guide](../docs/research/generative-models.md) and [fixture source](compositions/README.md).

The runtime catalog derives selected-model and parameter mappings directly from actual source rather than the manuscript's frozen JSON/CSV. Its exact semantic validator rejects type-correct swapped edges and invented acceptance flags.
