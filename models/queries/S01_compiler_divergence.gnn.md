## GNNSection
LayerQuery_S01

## GNNVersionAndFlags
GNN v1.1

## ModelName
S01: compiler divergence rate query

## ModelAnnotation
Executable statistical query for S01: Compiler and language semantics.

Intended query: estimate the workload-conditioned probability of compiler divergence from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one completed comparison for a defined-behavior source program and pinned compiler/ABI.
Event y=1: the selected program observables disagree with the independent reference.
Event y=0: the declared observables agree.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: language edition, definedness analysis, compiler/options/target triple, reference semantics and observable comparison map.
Retained observable: program/build identities and exact output or exception comparison.
Discarded native state: uncompared program state, full compiler proof and arbitrary loops.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected language edition and target ABI; LLVM LangRef is an LLVM contract, not the C language standard.
Coverage gap: Undefined/poison behavior and unavailable or bounded-unknown references stay explicitly outside admitted trials; agreement is not a compiler proof.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared compiler_divergence event within one admitted context.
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
Executable unfitted research query for S01. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
