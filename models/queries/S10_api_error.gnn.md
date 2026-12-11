## GNNSection
LayerQuery_S10

## GNNVersionAndFlags
GNN v1.1

## ModelName
S10: api error rate query

## ModelAnnotation
Executable statistical query for S10: HTTP and service APIs.

Intended query: estimate the workload-conditioned probability of api error from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one correlated request under a declared API operation/response contract.
Event y=1: the response has the selected error result or violates the independently checked response contract.
Event y=0: the request satisfies its specified successful response contract.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: API/schema/auth version, method/path, request ID and idempotency semantics, expected positive/negative class and fault context.
Retained observable: request/response correlation and selected error predicate.
Discarded native state: full service state, downstream causes and unmeasured latency.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: HTTP semantics RFC9110; HTTP2 RFC9113; HTTP3 RFC9114; chosen OpenAPI and gRPC contracts.
Coverage gap: Expected negative responses and application retries need separate contexts; a generic non-2xx count cannot by itself identify a service bug.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared api_error event within one admitted context.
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
Executable unfitted research query for S10. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
