## GNNSection
LayerQuery_H12

## GNNVersionAndFlags
GNN v1.1

## ModelName
H12: lost acknowledged write rate query

## ModelAnnotation
Executable statistical query for H12: Filesystem namespace and persistence.

Intended query: estimate the workload-conditioned probability of lost acknowledged write from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one completed crash/recovery experiment after the complete write/file-fsync/rename/directory-fsync acknowledgement chain; early-ACK fault controls remain separate.
Event y=1: recovery loses bytes that the selected acknowledgement/persistence contract requires to survive.
Event y=0: the independently recovered bytes satisfy that obligation.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: disposable volume, filesystem/mount/device profile, acknowledged write identity, flush/directory obligations and injected crash boundary.
Retained observable: acknowledgement, failure epoch, required byte digest and independently checked recovery outcome.
Discarded native state: unrelated namespace/cache state and guarantees outside the selected failure model.

Declared model contexts in fixed axis order: durably_acknowledged_crash_recovery. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: POSIX plus filesystem-specific persistence/recovery contract and mount options.
Coverage gap: No destructive experiment is authorized by this query. A fast fsync or normal reopen cannot label power-loss durability; missing recovery evidence stays explicit.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared lost_acknowledged_write event within one admitted context.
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
Executable unfitted research query for H12. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
