## GNNSection
LayerQuery_H09

## GNNVersionAndFlags
GNN v1.1

## ModelName
H09: syscall errno rate query

## ModelAnnotation
Executable statistical query for H09: System calls and process interfaces.

Intended query: estimate the workload-conditioned probability of syscall errno from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one completed read invocation in one explicitly selected valid-pipe or invalid-descriptor context.
Event y=1: the invocation returns its documented failure indicator with a selected errno.
Event y=0: the invocation returns its declared success result.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: syscall ABI/libc/kernel/architecture, argument and resource state, credentials and normal versus negative-test context.
Retained observable: invocation identity, return value and errno only when the return contract says errno is meaningful.
Discarded native state: complete task/kernel state and latency.

Declared model contexts in fixed axis order: valid_pipe_read, invalid_descriptor_read. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: POSIX source-level interfaces plus Linux-specific syscall ABI and selected kernel behavior.
Coverage gap: Expected negative-test errno values are not automatically bugs. Stale errno after success must never be counted as an error.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared syscall_errno event within one admitted context.
y[2,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:binary_observation

## InitialParameterization
alpha={(1.0,1.0)}
beta={(1.0,1.0)}

## Equations
p_c \sim \mathrm{Beta}(alpha_c,beta_c)
y_t \mid c_t,p \sim \mathrm{Bernoulli}(p_{c_t})
# No equation replaces the native state transition or creates empirical evidence.

## Time
Dynamic
DiscreteTime
# One index per admitted observation; this is not native clock or timing fidelity.

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
Executable unfitted research query for H09. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
