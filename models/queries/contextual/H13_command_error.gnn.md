## GNNSection
LayerQuery_H13

## GNNVersionAndFlags
GNN v1.1

## ModelName
H13: command error rate query

## ModelAnnotation
Executable statistical query for H13: Block storage and NVMe.

Intended query: estimate the workload-conditioned probability of command error from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one NVMe ioctl completion in one separately named flush or invalid-admin-opcode context, with native device/opcode/namespace/ioctl identity.
Event y=1: the selected command completion reports a named error status.
Event y=0: the matching command completion reports success.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: command-set/transport/controller revisions, opcode, queue/command identity, load/preconditioning and injection context.
Retained observable: submission/completion identity and native error status.
Discarded native state: controller internals, physical media behavior, tail timing and unrelated commands.

Declared model contexts in fixed axis order: flush, invalid_admin_opcode. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected NVMe Base plus command-set and transport specifications; block-layer contract.
Coverage gap: A timeout without a classified completion remains censored unless the selected command contract explicitly defines it as this error event.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared command_error event within one admitted context.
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
Executable unfitted research query for H13. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
