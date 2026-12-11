## GNNSection
LayerQuery_S13

## GNNVersionAndFlags
GNN v1.1

## ModelName
S13: leader failover failure rate query

## ModelAnnotation
Executable statistical query for S13: Consensus and distributed consistency.

Intended query: estimate the workload-conditioned probability of leader failover failure from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one controlled leader-loss experiment with independently checked quorum progress.
Event y=1: the cluster fails the prespecified leadership/progress contract within its declared recovery deadline.
Event y=0: the selected cluster regains verified leadership and quorum progress within that deadline.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: consensus implementation/config revision, membership/term/log identities, injected fault, client operation, clock/deadline and safety oracle.
Retained observable: failure epoch, leader transition and independently verified post-fault progress.
Discarded native state: all replicated state, arbitrary network partitions and complete consensus proof.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected Raft variant and implementation; explicit consistency model, not generic distributed correctness.
Coverage gap: Split-brain/safety violations remain separate discrepancies even if progress later resumes. A single-node service restart is not quorum failover evidence.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared leader_failover_failure event within one admitted context.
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
Executable unfitted research query for S13. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
