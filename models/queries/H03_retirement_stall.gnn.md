## GNNSection
LayerQuery_H03

## GNNVersionAndFlags
GNN v1.1

## ModelName
H03: retirement stall rate query

## ModelAnnotation
Executable statistical query for H03: Microarchitecture and performance.

Intended query: estimate the workload-conditioned probability of retirement stall from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one prespecified cycle observation window on a selected CPU or admitted timing simulator.
Event y=1: the selected retirement counter records zero retired instructions in that window.
Event y=0: at least one instruction retires in that window.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: CPU/configuration and counter definition, window length, run/idle/privilege classification, warmup and instrumentation-overhead policy.
Retained observable: window identity, retirement delta and verified counter availability.
Discarded native state: ROB/rename/predictor state, causal source of stalls and physical power/electrical behavior.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: ISA retirement contract plus explicitly chosen implementation timing model.
Coverage gap: QEMU instruction counting cannot supply physical cycle-accuracy evidence; idle and running contexts must remain separate.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared retirement_stall event within one admitted context.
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
Executable unfitted research query for H03. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
