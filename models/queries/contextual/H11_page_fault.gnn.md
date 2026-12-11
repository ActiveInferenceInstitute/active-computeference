## GNNSection
LayerQuery_H11

## GNNVersionAndFlags
GNN v1.1

## ModelName
H11: page fault rate query

## ModelAnnotation
Executable statistical query for H11: Virtual memory and protection.

Intended query: estimate the workload-conditioned probability of page fault from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one owned child performing exactly one classified read or write in an observed read-only mapping; access kind, actual child PID/address-space and native VMA identity are retained.
Event y=1: the access incurs at least one independently attributed fault in the selected class.
Event y=0: the access completes without that fault.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: ISA translation mode, process/address-space identity, permissions, residency/COW state and selected fault class.
Retained observable: access identity, address-space/mapping identity and selected fault occurrence.
Discarded native state: full page tables/TLB state, NUMA/reclaim policy and unrelated process faults.

Declared model contexts in fixed axis order: permitted_read, write_to_readonly. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: ISA translation/protection rules plus Linux process-address and page-table implementation.
Coverage gap: Aggregate counters without causal attribution do not label individual accesses. Expected protection faults and unexpected faults remain separate contexts.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared page_fault event within one admitted context.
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
Executable unfitted research query for H11. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
