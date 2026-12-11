## GNNSection
LayerQuery_H10

## GNNVersionAndFlags
GNN v1.1

## ModelName
H10: deadline exceedance rate query

## ModelAnnotation
Executable statistical query for H10: Scheduling synchronization and time.

Intended query: estimate the workload-conditioned probability of deadline exceedance from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one matched CLOCK_MONOTONIC bracket around a native sched_yield call in the tracing-enabled selected workload; this is call service duration, not wakeup/runqueue latency.
Event y=1: the validated interval exceeds that deadline.
Event y=0: the validated interval is at or below that deadline.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: scheduler policy and kernel build, workload/priorities/affinity, clock domain, deadline, tracing loss and overhead method.
Retained observable: matched event identity, measured interval, deadline and binary exceedance.
Discarded native state: full runqueue state, unmeasured fairness guarantees and physical timing outside the selected target.

Declared model contexts in fixed axis order: traced_sched_yield_call. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected scheduler policy and kernel configuration; explicit clock and synchronization model.
Coverage gap: Cross-domain uncertain timestamps require an admitted clock map; missing or dropped events are never zero-latency successes.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared deadline_exceedance event within one admitted context.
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
Executable unfitted research query for H10. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
