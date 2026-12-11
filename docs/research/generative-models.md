# Executable models and explicit cross-domain composition

A computing-stack diagram is a domain map. A generative graph is a probability law. The software now exposes both and checks their correspondence without treating one as proof of the other.

## Inspect the actual selected models

`build_model_catalog()` derives the catalog from the active selector, the native GNN parser/compiler, source-bound sidecars and profile contracts. It does not use the manuscript's frozen model census as runtime truth. Every selected model retains its profile, family, numerical priors, ordered context axis, observable definition, trial denominator, discarded native state and source hashes. The thirty semantic layer projections remain separately identified as non-executable.

`validate_catalog()` reconstructs the expected catalog from the selected source. It checks actual semantic edges and attributes: changing a layer-to-query assignment, a query-to-family edge, a capability owner or an acceptance flag cannot pass merely because both endpoints have compatible types. An artifact with a recomputed digest still fails if it does not match the source.

The current selector contains fifteen scalar and fifteen contextual Beta–Bernoulli models with sixty declared rates. Their generative law is

\[
p(\theta,y_{\mathcal O}\mid c)=\prod_k\operatorname{Beta}(\theta_k;a_k,b_k)
\prod_{i\in\mathcal O}\operatorname{Bernoulli}(y_i;\theta_{c_i}).
\]

A scalar query has one parameter and no statistical context axis. A context directory name does not supply an axis. The sidecar's declared ordering and compiled numerical values determine contextual membership. Null observations remain missing, not zero; event one can mean success, a cache hit, an allowed weak outcome or an error according to the selected contract.

## Connect models with a declared joint law

The finite shared-regime composition is a new, explicitly authored model. It introduces a categorical variable \(z\) with declared prior \(\pi_z\). For each regime, every component selects a real, admitted GNN model:

\[
p(z,x_1,D_1,\ldots,x_m,D_m)
=\pi_z\prod_{i=1}^{m}p_i(x_i,D_i\mid z).
\]

Conditional independence of the component datasets given \(z\) is an assumption of this authored composition. Shared experimental units, duplicated observations or a common measurement failure can violate it. The software does not infer independence from different profile IDs or eliminate pseudoreplication automatically.

Each existing analytic family evaluates its component likelihood. Exact finite hypothesis recombination then gives

\[
\log w_z=\log\pi_z+\sum_i\log p_i(D_i\mid z),\qquad
p(z\mid D)=\exp(\log w_z-\operatorname{logsumexp}_{z'}\log w_{z'}).
\]

Conditioning on evidence from one component can therefore change the shared regime weights and another component's mixture prediction. This is a functioning probabilistic connection. It is neither a descriptive ontology edge nor a claim of exact inference for every physical layer.

The result retains each regime's original-family conditional posterior. A mixture of Beta distributions is not reported as one fitted Beta distribution; the same rule applies to Gaussian, HMM and state-space results. The categorical regime probabilities and component conditionals together describe the mixture. Identical regime models or uninformative data can leave the regime unidentified; an unchanged prior is a valid outcome.

## Admission and numerical limits

Composition requires real project-relative GNN references, explicit component/profile or mathematical-control identities, observable names, units, assumptions and a normalized strictly positive finite regime prior. Alternative models for a component must agree on the admitted family and observation contract, including context order and native array conventions. A Bernoulli mass cannot be compared with a continuous density as alternative explanations of one observation.

The v1 admission limits are explicit:

| Dimension | Limit |
| --- | ---: |
| Shared regimes | 8 |
| Components | 32, permitting all 30 selected profiles when other budgets fit |
| Total supplied observation positions | 4,096 |
| Retained scalar/context factor slots across alternatives | 512 |
| Family work units | 2,000,000 |
| Selected model and implementation bytes | 32 MiB |
| Canonical request bytes | 2 MiB |

Regime priors are strictly positive and normalized; omit a regime with zero prior. A structurally impossible component likelihood can still produce a true zero posterior regime weight. Positive weights below the representable output range remain an explicit limitation.

The implementation rejects non-finite inputs, invalid axes, duplicate identities, unsafe or changed source files, unsupported semantic projections and requests exceeding its finite work/source budgets. It preserves impossible evidence and representational limitations rather than silently assigning a prior, fabricating a likelihood or falling back to a different backend. Missing emissions in temporal models retain their time positions.

Evidence recombination is performed in the log domain. A positive probability too small to represent must retain an explicit numerical limitation. Source identities are checked before and after computation. These checks establish computational custody and a bounded mathematical result, not observation authenticity.

## Relate the joint model to the computing stack

The shared-regime demonstration maps three separate observables to H10 scheduling/deadlines, S02 JVM garbage-collection deadlines and S11 database transaction aborts. Its alternative priors and supplied observations are mathematical fixtures. The regime is an authored common condition, not a discovered causal variable, and the fixture is not a measured operating-system, JVM or database experiment.

All thirty selected profile models can participate in a composition within the declared work budget. No automatic all-stack coupling is installed: a caller must choose the regime interpretation, each component's source model, observation contract and independence assumptions. Existing native composition obligations for request, storage, DMA, boot and retry retain their separate evidence requirements.

## Interfaces and execution boundary

The shared operation registry exposes `model-catalog`, `validate-model-catalog`, `compose-models` and `model-explorer` through Python, CLI and loopback HTTP. The catalog and explorer inspect or render source/retained results. `compose-models`, like the existing public inference operations, dispatches applied inference through the dedicated VM. Pure mathematical tests call the same core composition function directly with explicit fixtures on the host.

Use `computeference call model-catalog --request catalog-request.json` with an empty `{}` request. The full request schemas are generated in [operations.json](../../schemas/operations.json); unknown fields are refused. The [joint frontend example](gnn-joints.md) shows how to compile, validate and compose a bundled joint model.

The explorer is self-contained and works offline. It shows profile-to-query and parameter-to-observation links separately from a declared shared-regime graph. It exports exact JSON/CSV, standalone SVG and a manifest of source/output identities. Rendering neither fits a new model nor collects observations. A report's source hashes, schema, plotted numbers and posterior recombination can be checked; that does not independently authenticate its experimental inputs.

For a catalog-only report, use a fresh destination from the checkout root:

```sh
(
  set -e
  request=$(mktemp)
  trap 'rm -f "$request"' EXIT
  printf '%s\n' '{"destination":"output/reports/current-model-explorer"}' > "$request"
  computeference call model-explorer --request "$request"
)
```

Open `output/reports/current-model-explorer/index.html`. The dated browser review and its generated directory remain with the
verification records for the historical run.

## What validation establishes

Real parser/loader checks establish admitted dimensions, numerical source values and topology. Independent mathematical references test local evidence and the composed joint law. Exact catalog comparison tests the domain mapping and declared relationships. Export tests check that the displayed graph and weights match the admitted records and preserve occupied outputs. Native calibration, backend agreement, independent oracles, complete first-party coverage and qualification remain separate gates.

See [model validation](model-validation.md) and the
[execution and evidence architecture](../architecture.md). The domain
glossary and earlier ontology edition remain with the research sources.
