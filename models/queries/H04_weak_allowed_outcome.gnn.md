## GNNSection
LayerQuery_H04

## GNNVersionAndFlags
GNN v1.1

## ModelName
H04: weak allowed outcome rate query

## ModelAnnotation
Executable statistical query for H04: Caches coherence and shared-memory ordering.

Intended query: estimate the workload-conditioned probability of weak allowed outcome from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one completed instance of a named memory-model litmus on a declared target.
Event y=1: the prespecified weak but model-allowed outcome predicate is observed.
Event y=0: another classified model-allowed outcome is observed.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: exact litmus bytes, .cat/native memory-model revision, ordering assumptions, topology and reset/initialization.
Retained observable: the completed litmus outcome and independently classified allowed-outcome label.
Discarded native state: complete coherence histories, speculation and all unobserved outcomes.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: ISA memory model distinct from cache-coherence protocol and language/kernel memory model.
Coverage gap: Forbidden outcomes remain separate normative discrepancies, never silently normal observations. Failure to observe an allowed outcome cannot prove impossibility.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared weak_allowed_outcome event within one admitted context.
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
Executable unfitted research query for H04. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
