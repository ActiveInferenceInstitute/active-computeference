## GNNSection
LayerQuery_S15_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S15: vm exit failure rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S15_vm_exit_failure.gnn.md (SHA-256 a9563190966f9a558cfa89f1b7ff844bab2641cdc0ee86a94966cb2f7d4e9916). The original query remains unchanged and unfitted; historical observations do not gain this new prespecification. Normative layer models remain separate.

One trial is one actually admitted KVM guest operation, not an admission probe or TCG migration. A lossless uint96 tuple retains actual guest uint32 recurrence state,actual QEMU exitcode (32-bit two's-complement representation),and actual handled-completion UART marker count.

The independently computed state recurrence, exit code 0, and exactly one completion marker define the reference tuple. Complete mismatches give 1, exact equality gives 0. Missing state/transport/admission or censored UART remains missing. TCG results never replace KVM. 16 fresh actual KVM operations per phase are required.

The native numerical fields are projected by an explicit predefined adapter; no equation text executes and no pass/conformance verdict supplies y. Per-context minima and unchanged thresholds are enforced separately. Independent Beta priors are a research assumption, not proof of workload independence. Native conformance, empirical calibration and composition obligations remain separate. Discrepancy adoption is an explicit review decision.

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
