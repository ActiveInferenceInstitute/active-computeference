## GNNSection
LayerQuery_H03_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
H03: retirement stall rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../H03_retirement_stall.gnn.md (SHA-256 bb56f9ca34bb4eb92a3fd95d95d6c3800e8e98b318487c960d162362acc179d7). The original query remains unchanged and unfitted; historical observations do not gain this new prespecification. Normative layer models remain separate.

One trial is one disjoint 16-simulator-cycle O3PipeView retirement window. A window begins at floor(first-retire/width)*width; observation ends at the first window boundary strictly after the last retire. Zero retired instructions is 1; a positive delta is 0. All instruction timestamps must be conserved.

Separate o3-classic and o3-ruby rates. Windows within each program trace remain dependent; neither sample IDs nor separate conditional priors establish IID trials. Simulator timing is not physical timing.

The native numerical fields are projected by an explicit predefined adapter; no equation text executes and no pass/conformance verdict supplies y. Per-context minima and unchanged thresholds are enforced separately. Independent Beta priors are a research assumption, not proof of workload independence. Native conformance, empirical calibration and composition obligations remain separate. Discrepancy adoption is an explicit review decision.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared retirement_stall event within one admitted context.
y[2,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:conditional_binary_observation

## InitialParameterization
alpha={(1.0,1.0)}
beta={(1.0,1.0)}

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
Executable unfitted research query for H03. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
