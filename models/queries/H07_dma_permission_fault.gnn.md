## GNNSection
LayerQuery_H07

## GNNVersionAndFlags
GNN v1.1

## ModelName
H07: dma permission fault rate query

## ModelAnnotation
Executable statistical query for H07: Interrupts DMA and IOMMU.

Intended query: estimate the workload-conditioned probability of dma permission fault from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one classified DMA attempt through a selected mapping/protection configuration.
Event y=1: an independently attributed DMA translation or permission fault occurs.
Event y=0: the permitted DMA completes without that fault.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: device/IOMMU/controller revisions, IOVA and physical address spaces, mapping permissions, ownership epoch and fault-injection policy.
Retained observable: DMA request identity, mapping identity and attributed permission-fault/completion outcome.
Discarded native state: physical bus timing, cache-coherency state, unrelated interrupts and unobserved translations.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: Architecture interrupt-controller specification; Linux DMA API; bus/device ordering.
Coverage gap: A virtual descriptor completion or readable interrupt counter cannot establish physical IOMMU permission behavior; unavailable fault instrumentation is missing.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared dma_permission_fault event within one admitted context.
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
Executable unfitted research query for H07. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
