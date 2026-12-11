## GNNSection
LayerQuery_H07_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
H07: dma permission fault rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../H07_dma_permission_fault.gnn.md (SHA-256 105d16de3dfe0addd82a88c1c09ca9c532dd85af30e876ba6ede60110ee35ca1). The original query remains unchanged and unfitted; historical observations do not gain this new prespecification. Normative layer models remain separate.

One trial is one actual device-to-RAM 64-byte EDU write under the named SMMUv3 mapping epoch. translated-write/read-only-write/revoked-write/remapped-write each has its own parameter. The initial RAM-to-device load is setup and supplies no trial. Per-request command,status,event-producer-before/after,SID,IOVA,epoch and destination bytes are retained.

A complete attributed event type 16 or 19 gives 1; no new event with complete matching DMA destination bytes gives 0. Missing/unattributed events remain excluded and fail trace completeness. 64 fresh SMMU executions per phase yield 64 actual writes per context. Epochs within an execution share state; they are not independent observations.

The native numerical fields are projected by an explicit predefined adapter; no equation text executes and no pass/conformance verdict supplies y. Per-context minima and unchanged thresholds are enforced separately. Independent Beta priors are a research assumption, not proof of workload independence. Native conformance, empirical calibration and composition obligations remain separate. Discrepancy adoption is an explicit review decision.

## StateSpaceBlock
alpha[4,type=float] # Uniform research prior shape, not fitted data.
beta[4,type=float] # Uniform research prior shape, not fitted data.
p[4,type=float] # Probability of the declared dma_permission_fault event within one admitted context.
y[4,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:conditional_binary_observation

## InitialParameterization
alpha={(1.0,1.0,1.0,1.0)}
beta={(1.0,1.0,1.0,1.0)}

## Equations
p_c \sim \mathrm{Beta}(alpha_c,beta_c)
y_t \mid c_t,p \sim \mathrm{Bernoulli}(p_{c_t})
# Documentation of the predefined contextual adapter; never equation evaluation.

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
