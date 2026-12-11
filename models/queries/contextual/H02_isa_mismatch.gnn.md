## GNNSection
LayerQuery_H02_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
H02: isa mismatch rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../H02_isa_mismatch.gnn.md (SHA-256 6f9702fa152b219fde894524bd1b72ecaa2884af9366edee9b4a9f53cefbc868). The original query remains unchanged and unfitted; historical observations do not gain this new prespecification. Normative layer models remain separate.

One trial is one completed same-architecture native program with exactly six uint64 checkpoints. Word 0 is the least significant 64 bits of a lossless uint384 comparison tuple; addition/XOR/shift/signed-branch/RAM/sign-extension are retained individually in raw evidence. 24 actual programs per architecture per phase are required, independently of the number of words.

Separate aarch64 and x86_64 rates. No cross-ISA pooling or equivalence. Fixed fresh 24-pair phase catalogues are defined by qualification_operands v2; a fresh process on the same program is not a new unseen workload.

The native numerical fields are projected by an explicit predefined adapter; no equation text executes and no pass/conformance verdict supplies y. Per-context minima and unchanged thresholds are enforced separately. Independent Beta priors are a research assumption, not proof of workload independence. Native conformance, empirical calibration and composition obligations remain separate. Discrepancy adoption is an explicit review decision.

## StateSpaceBlock
alpha[2,type=float] # Uniform research prior shape, not fitted data.
beta[2,type=float] # Uniform research prior shape, not fitted data.
p[2,type=float] # Probability of the declared isa_mismatch event within one admitted context.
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
Executable unfitted research query for H02. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
