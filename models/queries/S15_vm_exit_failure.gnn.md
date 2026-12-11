## GNNSection
LayerQuery_S15

## GNNVersionAndFlags
GNN v1.1

## ModelName
S15: vm exit failure rate query

## ModelAnnotation
Executable statistical query for S15: Virtual machines and hypervisors.

Intended query: estimate the workload-conditioned probability of vm exit failure from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one selected inner-guest operation with an independently declared VMM exit/handling contract.
Event y=1: the operation produces a classified unexpected exit, failed handling or guest/VMM failure.
Event y=0: the operation yields the expected handled outcome and verified guest result.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: hypervisor/KVM/kernel/firmware revisions, machine/CPU features, guest workload, selected exit class and expected result.
Retained observable: guest operation identity, exit/result evidence and classified handling failure.
Discarded native state: full hypervisor state, migration behavior, isolation proofs and physical timing.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Linux KVM API with capability negotiation plus selected architecture/device standards.
Coverage gap: Opening /dev/kvm or querying its API is insufficient; an actual admitted guest operation must execute. Unavailable nested virtualization remains missing.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared vm_exit_failure event within one admitted context.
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
Executable unfitted research query for S15. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
