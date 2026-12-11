## GNNSection
LayerQuery_S16

## GNNVersionAndFlags
GNN v1.1

## ModelName
S16: reconciliation failure rate query

## ModelAnnotation
Executable statistical query for S16: Containers and orchestration.

Intended query: estimate the workload-conditioned probability of reconciliation failure from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one admitted desired-state change with independent observed-state checking.
Event y=1: the controller fails to reach the prescribed state within its declared deadline/stability rule.
Event y=0: the controller reaches and maintains that prescribed state for the declared observation window.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: orchestrator/controller revisions, disposable cluster/node membership, workload/spec digest, namespace/quotas, fault and deadline.
Retained observable: desired/observed generation identities and independently checked reconciliation result.
Discarded native state: complete control-plane/scheduler state, arbitrary production deployments and physical resource isolation.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: OCI Runtime Specification and selected Kubernetes API/resource versions; Linux isolation mechanisms separately.
Coverage gap: Client version discovery or API acceptance is not reconciliation. Missing watch events and unknown readiness stay explicit; the query does not authorize cluster mutation.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared reconciliation_failure event within one admitted context.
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
Executable unfitted research query for S16. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
