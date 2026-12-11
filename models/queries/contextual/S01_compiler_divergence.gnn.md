## GNNSection
LayerQuery_S01

## GNNVersionAndFlags
GNN v1.1

## ModelName
S01: compiler divergence rate query

## ModelAnnotation
Executable statistical query for S01: Compiler and language semantics.

Intended query: estimate the workload-conditioned probability of compiler divergence from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one completed separately identified aggregate-return function invocation in a pinned caller/callee/optimization build context, with a distinct uint64 seed and exact returned uint64/uint32 pair.
Event y=1: either returned aggregate component disagrees with the independently evaluated exact uint64/uint32 reference; the lossless uint96 encoding (uint64 << 32) | uint32 is compared.
Event y=0: the declared observables agree.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: language edition, definedness analysis, compiler/options/target triple, reference semantics and observable comparison map.
Retained observable: function-invocation/seed identity, exact source/object/executable/compiler/ABI build identities, both native aggregate components and independent reference components.
Discarded native state: uncompared program state, full compiler proof and arbitrary loops.

Declared model contexts in fixed axis order: gcc_gcc_O0, gcc_gcc_O2, clang_clang_O0, clang_clang_O2, gcc_clang_O0, gcc_clang_O2, clang_gcc_O0, clang_gcc_O2. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Selected language edition and target ABI; LLVM LangRef is an LLVM contract, not the C language standard.
Coverage gap: Undefined/poison behavior and unavailable or bounded-unknown references stay explicitly outside admitted trials; agreement is not a compiler proof.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[8,type=float] # Uniform research prior shape, not fitted data.
beta[8,type=float] # Uniform research prior shape, not fitted data.
p[8,type=float] # Probability of the declared compiler_divergence event within one admitted context.
y[8,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:binary_observation

## InitialParameterization
alpha={(1.0,1.0,1.0,1.0,1.0,1.0,1.0,1.0)}
beta={(1.0,1.0,1.0,1.0,1.0,1.0,1.0,1.0)}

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
Executable unfitted research query for S01. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
