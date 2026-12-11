## GNNSection
LayerQuery_S08_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S08: dns cache hit rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S08_dns_cache_hit.gnn.md (SHA-256 fe7152eea35d69aa0a53b3c152384f91319d781fde921bd0377d70d5b588c1b1). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one completed independently counted native resolver A/IN query with the exact controlled answer, positive native answer TTL, and origin monotonic age strictly below its retained TTL.
Event y=1: the admitted fresh resolver answer causes zero upstream queries.
Event y=0: the admitted fresh resolver answer causes exactly one upstream query.

Ordered contexts are warm (same unique name primed immediately beforehand) and cold (fresh unique name), each with at least 128 actual measured queries per group. Priming is excluded. Native dig TTL and independently retained origin response bytes, TTL and send timestamps determine freshness. Ambiguous retry counts, missing TTL or expired freshness are missing. Explicit expiry/retry/NTP experiments remain separate.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared dns_cache_hit event within one admitted context.
y[2,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:conditional_binary_observation

## InitialParameterization
alpha={(1.0,1.0)}
beta={(1.0,1.0)}

## Equations
p_c \sim \mathrm{Beta}(alpha_c,beta_c)
y_t \mid c_t,p \sim \mathrm{Bernoulli}(p_{c_t})
# Documentation of the predefined contextual adapter; never equation evaluation.

## Time
Dynamic
DiscreteTime
# One index per admitted observation; this is not native clock or timing fidelity.

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
Executable unfitted research query for S08. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
