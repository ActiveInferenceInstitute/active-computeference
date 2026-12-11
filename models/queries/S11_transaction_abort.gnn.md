## GNNSection
LayerQuery_S11

## GNNVersionAndFlags
GNN v1.1

## ModelName
S11: transaction abort rate query

## ModelAnnotation
Executable statistical query for S11: Relational databases; query execution.

Intended query: estimate the workload-conditioned probability of transaction abort from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one native database transaction attempt under a named isolation and retry policy.
Event y=1: the engine reports a selected abort class for that attempt.
Event y=0: the engine reports a verified commit for that attempt.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: database/schema/isolation revision, transaction workload, concurrent schedule, abort taxonomy and retry grouping.
Retained observable: attempt identity, native commit/abort evidence and selected abort class.
Discarded native state: complete query/lock/log state, crash durability and later retry outcome.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected SQL dialect; PostgreSQL17 documented isolation as implementation-specific example.
Coverage gap: A serialization or constraint abort can be correct behavior. A disconnected or unknown commit is not silently a success or a classified abort.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared transaction_abort event within one admitted context.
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
Executable unfitted research query for S11. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
