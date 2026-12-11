## GNNSection
LayerQuery_H06

## GNNVersionAndFlags
GNN v1.1

## ModelName
H06: descriptor error rate query

## ModelAnnotation
Executable statistical query for H06: Devices buses and virtual I/O.

Intended query: estimate the workload-conditioned probability of descriptor error from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one submitted descriptor operation with a classified completion under a pinned queue contract.
Event y=1: completion reports the selected device error or violates its declared descriptor identity/length mapping.
Event y=0: completion has the expected identity/length and success status.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: device/transport revision, negotiated features, descriptor ownership, queue limits and normal versus injected-malformation context.
Retained observable: descriptor/completion correlation, length and selected error predicate.
Discarded native state: full device internal state, electrical/link fidelity and unrelated queues.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected device datasheet plus bus transport; Virtio feature negotiation and queue rules.
Coverage gap: Normal and deliberately malformed requests require separate contexts. A missing completion is censored unless a timeout failure rule was prespecified.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared descriptor_error event within one admitted context.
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
Executable unfitted research query for H06. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
