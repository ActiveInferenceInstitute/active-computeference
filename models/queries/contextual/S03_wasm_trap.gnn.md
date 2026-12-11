## GNNSection
LayerQuery_S03

## GNNVersionAndFlags
GNN v1.1

## ModelName
S03: wasm trap rate query

## ModelAnnotation
Executable statistical query for S03: Portable execution; WebAssembly.

Intended query: estimate the workload-conditioned probability of wasm trap from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one admitted valid Core i32 module call in one separately named operation/divisor context, with exact arguments/module identity and independently verified native value or defined trap.
Event y=1: the call traps in the selected native trap class.
Event y=0: the call completes successfully without that trap.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: Core/engine/host profile, module digest and validation, function/arguments, memory limits and host-call contract.
Retained observable: call identity and validated native trap/completion result.
Discarded native state: complete stack/store state, engine optimization and unrelated host behavior.

Declared model contexts in fixed axis order: i32_add, i32_mul, i32_xor, i32_div_u_nonzero, i32_div_u_zero. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: WebAssembly Core semantics plus separately chosen host/WASI contracts.
Coverage gap: Validation rejection is not an executed-call trap. Host I/O failures and missing execution evidence require separate classification.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[5,type=float] # Uniform research prior shape, not fitted data.
beta[5,type=float] # Uniform research prior shape, not fitted data.
p[5,type=float] # Probability of the declared wasm_trap event within one admitted context.
y[5,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:binary_observation

## InitialParameterization
alpha={(1.0,1.0,1.0,1.0,1.0)}
beta={(1.0,1.0,1.0,1.0,1.0)}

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
Executable unfitted research query for S03. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
