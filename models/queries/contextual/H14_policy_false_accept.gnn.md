## GNNSection
LayerQuery_H14

## GNNVersionAndFlags
GNN v1.1

## ModelName
H14: policy false accept rate query

## ModelAnnotation
Executable statistical query for H14: Kernel assurance and security boundary.

Intended query: estimate the workload-conditioned probability of policy false accept from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one attempted open of the prepared mode 000 resource by the named unprivileged UID, independently classified unauthorized.
Event y=1: the target grants the unauthorized request.
Event y=0: the target refuses the unauthorized request.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: policy revision, subject/object/authority state, trusted computing base, independent oracle and attempted operation.
Retained observable: negative authorization trial identity, oracle decision and actual grant/refusal.
Discarded native state: complete authority state, proof assumptions and unrelated principals.

Declared model contexts in fixed axis order: unauthorized_mode000_open. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected kernel security policy with explicit trusted computing base and proof assumptions.
Coverage gap: Even one false acceptance remains a security discrepancy; a low estimated rate never authorizes access or establishes policy correctness.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared policy_false_accept event within one admitted context.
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
Executable unfitted research query for H14. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
