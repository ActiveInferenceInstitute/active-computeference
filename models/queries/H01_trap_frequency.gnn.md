## GNNSection
LayerQuery_H01

## GNNVersionAndFlags
GNN v1.1

## ModelName
H01: trap frequency rate query

## ModelAnnotation
Executable statistical query for H01: ISA and assembly.

Intended query: estimate the workload-conditioned probability of trap frequency from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one attempted instruction in a pinned ISA/profile and initial architectural state.
Event y=1: the native architectural attempt reports a precise trap in the declared class.
Event y=0: the attempt retires without that trap.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: ISA revision/extensions, privilege, exact instruction bytes, initial state and permitted fault injection.
Retained observable: instruction identity, trap class and completed-attempt outcome.
Discarded native state: register/memory detail beyond the independently retained native trace; timing, microarchitecture and multicore ordering.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected ISA base and exact extension set; bit-vector semantics; defined/unspecified behavior.
Coverage gap: Unsupported decoding, absent traces and interrupted attempts are missing; trap presence alone is not a defect.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared trap_frequency event within one admitted context.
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
Executable unfitted research query for H01. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
