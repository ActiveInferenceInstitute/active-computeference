## GNNSection
LayerQuery_S14_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S14: known span missing rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S14_known_span_missing.gnn.md (SHA-256 58da1494141644429b82485a7033216ae46447cb3c73e3032c0dac583425c131). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one independently known-created ALWAYS_ON native span in its declared client or server role, inspected after the synchronous exporter is drained.
Event y=1: the known span identity is absent from the complete drained export set.
Event y=0: the known span identity appears exactly once in the complete drained export set.

Ordered contexts are client and server, each with at least 128 actual spans from 128 correlated HTTP requests. Role, request dependence identity, trace/span/parent IDs and configured drop IDs remain retained. The two roles never share a fitted rate. Duplicate or unknown exports are errors. ALWAYS_OFF sampling negatives and paired SDK overhead workloads remain separate; one in-process exporter does not qualify distributed telemetry pipelines.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared known_span_missing event within one admitted context.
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
Executable unfitted research query for S14. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
