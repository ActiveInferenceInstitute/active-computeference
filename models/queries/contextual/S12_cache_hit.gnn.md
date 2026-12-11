## GNNSection
LayerQuery_S12_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S12: cache hit rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S12_cache_hit.gnn.md (SHA-256 776e783465dcb45eb81f493643d5ea0a2196023132787e4552e92332b3ca9696). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one native RocksDB 8.9 Get with successful status and the exact independently submitted version bytes, followed by one unambiguous data-block HIT/MISS counter delta.
Event y=1: the admitted Get increments BLOCK_CACHE_DATA_HIT by 1 and BLOCK_CACHE_DATA_MISS by0.
Event y=0: the admitted Get increments BLOCK_CACHE_DATA_HIT by 0 and BLOCK_CACHE_DATA_MISS by1.

Ordered contexts are warm (the same key is actually read immediately before the measured Get) and cold (unreferenced cache entries are explicitly evicted before the measured Get). Each context receives at least 128 actual measured Gets, in a randomized interleaved schedule. Priming/eviction occurs before the counter baseline. Status failure, wrong/stale bytes and ambiguous counters are missing. Only this selected RocksDB data-block cache tier is modeled; native value errors remain conformance discrepancies, not cache hits. YCSB and crash durability are separate.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared cache_hit event within one admitted context.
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
Executable unfitted research query for S12. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
