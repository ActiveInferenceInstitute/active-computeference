## GNNSection
LayerQuery_S14

## GNNVersionAndFlags
GNN v1.1

## ModelName
S14: known span missing rate query

## ModelAnnotation
Executable statistical query for S14: Observability and measurement.

Intended query: estimate the workload-conditioned probability of known span missing from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one known created span with independent expected ID and a drained bounded export window.
Event y=1: the expected span is absent from the independently observed export after the declared drain/deadline.
Event y=0: the expected span is exported exactly once with its declared identity.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: SDK/exporter/collector revisions, sampling/export policy, known span IDs, bounded drain and instrumentation overhead.
Retained observable: expected/exported IDs and missing-span classification.
Discarded native state: unknown production spans, full collector state and complete distributed causality.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: W3C Trace Context; OpenTelemetry signal and semantic-convention contracts.
Coverage gap: Duplicate exports and broken parent links remain separate errors. Unknown spans cannot establish a denominator; in-memory export does not qualify distributed pipelines.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared known_span_missing event within one admitted context.
y[1,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:binary_observation

## InitialParameterization
alpha={(1.0)}
beta={(1.0)}

## Equations
p \sim \mathrm{Beta}(alpha,beta)
y_t \mid p \sim \mathrm{Bernoulli}(p)
# No equation replaces the native state transition or creates empirical evidence.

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
