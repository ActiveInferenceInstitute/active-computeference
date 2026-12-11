## GNNSection
LayerQuery_S02

## GNNVersionAndFlags
GNN v1.1

## ModelName
S02: gc deadline exceedance rate query

## ModelAnnotation
Executable statistical query for S02: Managed runtime; GC; JIT.

Intended query: estimate the workload-conditioned probability of gc deadline exceedance from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one independently identified GCPhasePause wholly contained in one measurement window of one named collector/heap recording; G1/32m and Serial/64m are separate contexts.
Event y=1: the measured pause exceeds its prespecified deadline.
Event y=0: the measured pause is at or below that deadline.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: runtime build, collector/heap flags, pause definition, workload/warmup regime, clocks and observation overhead.
Retained observable: pause identity, duration and deadline classification.
Discarded native state: heap graph, collector internals, application semantics and JIT state outside the context.

Declared model contexts in fixed axis order: G1_32m, Serial_64m. Each context retains its own posterior; observations from different contexts are not pooled. Shared runtime/boot dependencies remain explicit.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: JVM SE25 bytecode contract; implementation-specific collector/JIT behavior separately.
Coverage gap: GC and JIT behavior are implementation-specific. Prespecify startup versus steady-state grouping and retain missing log events explicitly.
This v5 query is a new prespecified document; earlier observations and fitted results do not rebind to it.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared gc_deadline_exceedance event within one admitted context.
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
Executable unfitted research query for S02. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
